"""Patch chat.js in Oracle APEX app 134 for API gateway migration.

Usage:
    APEX_GW_BASE=<gateway-base-url> APEX_GW_KEY=<key> \
    PYTHONPATH=/home/idmbe/apex-agent python scripts/patch_chatjs_api.py
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

import settings  # loads .env — must be first
from apex_mcp.db import db_apex
import oracledb

GW_BASE = os.environ.get(
    "APEX_GW_BASE",
    "https://mrvnhaijhf6nddsths3sosgaoq.apigateway.us-ashburn-1.oci.customer-oci.com/idm07",
)

# Read the gateway API key from api-tester.sql (already committed to repo)
_tester_sql = os.path.join(os.path.dirname(__file__), "api-tester.sql")
GW_KEY = os.environ.get("APEX_GW_KEY", "")
if not GW_KEY:
    try:
        import re as _re
        _src = open(_tester_sql).read()
        # Match: g_request_headers(N).value := '<key>';
        _m = _re.search(r"\.value\s*:=\s*'([^']+)'", _src)
        if _m:
            GW_KEY = _m.group(1)
    except Exception:
        pass
if not GW_KEY:
    sys.exit("ERROR: Could not read gateway key from api-tester.sql or APEX_GW_KEY env var")

# ── Read CLOB ─────────────────────────────────────────────────────────────────
print("Reading chat.js from DB...")
rows = db_apex.execute_query(
    "SELECT file_content FROM apex_application_static_files "
    "WHERE application_id=134 AND file_name='chat.js'",
    {}
)
if not rows:
    sys.exit("ERROR: chat.js not found for app 134")

raw = rows[0]["file_content"]
if hasattr(raw, "read"):
    content = raw.read()
else:
    content = raw
if isinstance(content, bytes):
    content = content.decode("utf-8")

print(f"Read {len(content):,} chars")
original_len = len(content)

# ── Patch helpers ─────────────────────────────────────────────────────────────
def apply(label, old, new):
    if old not in content:
        sys.exit(f"ERROR: anchor for {label!r} not found in file")
    return content.replace(old, new, 1)

# ── Patch 1: inject API constants after _noAutoscroll declaration ─────────────
content = apply(
    "API constants",
    "var _noAutoscroll=false;",
    (
        "var _noAutoscroll=false;"
        f'var API_BASE="{GW_BASE}";'
        f'var API_KEY="{GW_KEY}";'
        "var _abortCtrl=null;"
    ),
)
print("Patch 1 OK: API_BASE / API_KEY / _abortCtrl added")

# ── Patch 2: retire streamPoll() (DB-polling approach) ───────────────────────
OLD_POLL = (
    'function streamPoll(){if(!curRid)return;apex.server.process("APEX_CHAT_STREAM",'
    '{x01:String(curRid),x02:String(lastSeq)},{dataType:"json",success:function(d){'
    'd=d||{};_pollErrCount=0;if(d.session_id){sId=d.session_id;localStorage.setItem("apag_session",sId);}'
    'if(d.ctx){updateBar(d.ctx);}if(d.status==="DONE"||d.status==="ERROR"){'
    'if(d.ctx_tokens)updateCtxMeter(d.ctx_tokens);updateDailyUsage();'
    'finalizeStream(d.final||"(no response)",d.status==="ERROR");return;}'
    'if(d.stream_seq>lastSeq){lastSeq=d.stream_seq;var full=(d.stream_text!=null)?d.stream_text:committedText;'
    'var tools=d.stream_tools||null;if(tools&&tools!==curTool){if(streamDiv){'
    'var segT=full.substring(segStart);if(segT.replace(/\\s/g,"").length>0){'
    'streamDiv.innerHTML=md(segT);streamDiv.classList.remove("apag-streaming");}else if(streamDiv.parentNode){'
    'streamDiv.parentNode.removeChild(streamDiv);}streamDiv=null;}addToolChip(tools);'
    'segStart=full.length;committedText=full;curTool=tools;}if(d.stream_text!=null){'
    'var seg=full.substring(segStart);if(seg.length>0){if(!streamDiv){streamDiv=newAB();}_tySet(seg);}}'
    'sb();}setTimeout(streamPoll,400);},error:function(){_pollErrCount++;'
    'if(_pollErrCount>=5){_sessModal();return;}setTimeout(streamPoll,1000);}});}'
)
content = apply("streamPoll", OLD_POLL, "function streamPoll(){}")
print("Patch 2 OK: streamPoll() retired")

# ── Patch 3: replace startTurn() with fetch-based SSE ────────────────────────
OLD_TURN = (
    'function startTurn(msg,pendFiles){_tyReset();segStart=0;committedText="";curTool=null;'
    'if(streamDiv&&streamDiv.parentNode){streamDiv.parentNode.removeChild(streamDiv);}'
    'if(toolDiv&&toolDiv.parentNode){toolDiv.parentNode.removeChild(toolDiv);}toolDiv=null;'
    'streamDiv=newAB();streamDiv.innerHTML=\'<span class="apag-thinking-dots"><span></span>'
    '<span></span><span></span></span>\';toolDiv=null;busy=true;lastSeq=-1;'
    'if(stopBtn){stopBtn.style.display="inline-flex";}pinned=true;sb(true);'
    'var selA=selApp?selApp.value:"";var selP=selPage?selPage.value:"";var selS=selSchema?selSchema.value:"";'
    'var uploads=(pendFiles||[]).map(function(p){return new Promise(function(resolve,reject){'
    'apex.server.process("APEX_CHAT_UPLOAD",{x01:p.mime,x02:p.name,x03:sId||"",p_clob_01:p.b64},'
    '{dataType:"json",success:function(d){d=d||{};if(d.error){reject(d.error);}else{resolve(d.file_id);}}'
    ',error:function(){reject("network error");}});});});'
    'Promise.all(uploads).then(function(fileIds){'
    'var params={x01:msg,x02:sId||"",x05:selA,x06:selP,x07:selS};'
    'if(fileIds.length>0){params.f01=fileIds.map(String);}'
    'apex.server.process("APEX_CHAT_SUBMIT",params,{dataType:"json",success:function(d){'
    'd=d||{};if(d.error){finalizeStream(d.error,true);return;}curRid=d.request_id;streamPoll();},'
    'error:function(){_sessModal();}});}).catch(function(err){'
    'finalizeStream("File upload failed"+(err?": "+err:".")+". Please retry.",true);});}'
)
NEW_TURN = (
    'function startTurn(msg,pendFiles){'
    '_tyReset();segStart=0;committedText="";curTool=null;'
    'if(streamDiv&&streamDiv.parentNode){streamDiv.parentNode.removeChild(streamDiv);}'
    'if(toolDiv&&toolDiv.parentNode){toolDiv.parentNode.removeChild(toolDiv);}toolDiv=null;'
    'streamDiv=newAB();streamDiv.innerHTML=\'<span class="apag-thinking-dots"><span></span>'
    '<span></span><span></span></span>\';toolDiv=null;busy=true;lastSeq=-1;'
    'if(stopBtn){stopBtn.style.display="inline-flex";}pinned=true;sb(true);'
    'var selA=selApp?selApp.value:"";var selP=selPage?selPage.value:"";var selS=selSchema?selSchema.value:"";'
    'var files=(pendFiles||[]).map(function(p){return{name:p.name,mime:p.mime,data:p.b64};});'
    'var body={message:msg,session_id:sId||"",user:(apex.env&&apex.env.APP_USER)||"",files:files};'
    'if(selA){var ai=parseInt(selA,10);if(!isNaN(ai)){body.ctx_app_id=ai;}}'
    'if(selP){var pi=parseInt(selP,10);if(!isNaN(pi)){body.ctx_page_id=pi;}}'
    'if(selS){body.ctx_schema=selS;}'
    '_abortCtrl=new AbortController();curRid="pending";'
    'fetch(API_BASE+"/api/chat",{method:"POST",'
    'headers:{"Content-Type":"application/json","x-api-key":API_KEY},'
    'body:JSON.stringify(body),signal:_abortCtrl.signal})'
    '.then(function(resp){'
    'if(!resp.ok){return resp.json().then(function(e){throw new Error(e.error||resp.status);});}'
    'var reader=resp.body.getReader();var dec=new TextDecoder();var buf="";'
    'function pump(){return reader.read().then(function(r){'
    'if(r.done){finalizeStream(committedText||"(no response)",false);return;}'
    'buf+=dec.decode(r.value,{stream:true});'
    'var lines=buf.split("\\n");buf=lines.pop();'
    'lines.forEach(function(line){'
    'if(!line.startsWith("data: "))return;'
    'var ev;try{ev=JSON.parse(line.slice(6));}catch(e){return;}'
    'var t=ev.type;'
    'if(t==="session"){sId=ev.session_id;localStorage.setItem("apag_session",sId);}'
    'else if(t==="text_delta"&&ev.text){'
    'committedText=(committedText||"")+ev.text;'
    'var disp=committedText.substring(segStart);'
    'if(disp.length>0){if(!streamDiv){streamDiv=newAB();}_tySet(disp);}sb();}'
    'else if(t==="tool_start"){'
    'var label=ev.name?ev.name.replace(/_/g," ")'
    '.replace(/\\b\\w/g,function(c){return c.toUpperCase();})+"\\u2026":"Tool\\u2026";'
    'if(streamDiv){var segT=committedText.substring(segStart);'
    'if(segT.replace(/\\s/g,"").length>0){'
    'streamDiv.innerHTML=md(segT);streamDiv.classList.remove("apag-streaming");}'
    'else if(streamDiv.parentNode){streamDiv.parentNode.removeChild(streamDiv);}streamDiv=null;}'
    'addToolChip(label);segStart=committedText.length;curTool=label;}'
    'else if(t==="cancelled"){finalizeStream(committedText||"(interrupted)",false);}});'
    'return pump();});}return pump();})'
    '.catch(function(err){if(err&&err.name==="AbortError"){return;}'
    'finalizeStream("Connection error. Please retry.",true);});}'
)
content = apply("startTurn", OLD_TURN, NEW_TURN)
print("Patch 3 OK: startTurn() uses fetch SSE")

# ── Patch 4: stopAgent — swap APEX_CHAT_CANCEL for AbortController ───────────
OLD_CANCEL = 'apex.server.process("APEX_CHAT_CANCEL",{x01:String(curRid)},{dataType:"json"});'
NEW_CANCEL = 'if(_abortCtrl){_abortCtrl.abort();_abortCtrl=null;}'
content = apply("stopAgent CANCEL", OLD_CANCEL, NEW_CANCEL)
print("Patch 4 OK: stopAgent() uses AbortController")

# ── Validate no old queue calls remain ────────────────────────────────────────
for name in ("APEX_CHAT_SUBMIT", "APEX_CHAT_STREAM", "APEX_CHAT_CANCEL", "APEX_CHAT_UPLOAD"):
    if name in content:
        sys.exit(f"ERROR: {name} still present after patching")
print(f"Validation OK — {len(content):,} chars (was {original_len:,})")

# ── Write back via native CLOB ────────────────────────────────────────────────
print("Writing patched file back to DB...")
conn = db_apex.pool.acquire()
try:
    clob_obj = conn.createlob(oracledb.DB_TYPE_CLOB)
    clob_obj.write(content)
    cur = conn.cursor()
    cur.execute(
        "UPDATE apex_application_static_files "
        "SET file_content=:c, updated_on=SYSDATE "
        "WHERE application_id=134 AND file_name='chat.js'",
        {"c": clob_obj},
    )
    conn.commit()
    print(f"Done — {cur.rowcount} row(s) updated")
finally:
    db_apex.pool.release(conn)
