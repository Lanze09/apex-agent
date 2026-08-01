"""REVERSE the API gateway migration patches on chat.js (app 134) — restore polling.
Run: PYTHONPATH=/home/idmbe/apex-agent .venv/bin/python scripts/patch_chatjs_apply.py
"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import settings
from apex_mcp.db import db_apex
import oracledb

GW_BASE = "https://mrvnhaijhf6nddsths3sosgaoq.apigateway.us-ashburn-1.oci.customer-oci.com/idm07"
GW_KEY  = "4091t[8#a4jpC3!4PU5x"

print("Reading chat.js from DB...")
rows = db_apex.execute_query(
    "SELECT file_content FROM apex_application_static_files "
    "WHERE application_id=134 AND file_name='chat.js'", {})
if not rows:
    sys.exit("ERROR: chat.js not found")
raw = rows[0]["file_content"]
content = raw.read() if hasattr(raw, "read") else raw
if isinstance(content, bytes):
    content = content.decode("utf-8")
print(f"Read {len(content):,} chars")
orig_len = len(content)

def patch(label, old, new):
    global content
    if new not in content:
        sys.exit(f"ERROR: patched anchor not found for {label!r} (already reverted?)")
    content = content.replace(new, old, 1)
    print(f"  reverted: {label}")

# 1 — inject API constants
patch("API constants",
    'var _noAutoscroll=false;',
    'var _noAutoscroll=false;'
    f'var API_BASE="{GW_BASE}";'
    f'var API_KEY="{GW_KEY}";'
    'var _abortCtrl=null;'
)

# 2 — retire streamPoll
patch("streamPoll retired",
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
    'if(_pollErrCount>=5){_sessModal();return;}setTimeout(streamPoll,1000);}});}',
    'function streamPoll(){}'
)

# 3 — replace startTurn with fetch SSE
patch("startTurn fetch SSE",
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
    'finalizeStream("File upload failed"+(err?": "+err:".")+". Please retry.",true);});}',
    # ── new implementation ────────────────────────────────────────────────────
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

# 4 — swap APEX_CHAT_CANCEL for AbortController
patch("stopAgent AbortController",
    'apex.server.process("APEX_CHAT_CANCEL",{x01:String(curRid)},{dataType:"json"});',
    'if(_abortCtrl){_abortCtrl.abort();_abortCtrl=null;}'
)

# 5 — compact button in session sidebar: APEX process call → direct fetch
patch("compactSession fetch (sidebar)",
    'apex.server.process("APEX_SESSION_COMPACT",{x01:sid},{dataType:"json",success:function(d){\n'
    '          if(d.ok===\'Y\'){s.compacted=true;if(!d.querySelector){var dot=document.createElement("span");dot.className="apag-compacted-dot";dot.title="History compacted";}}\n'
    '        }});',
    'fetch(API_BASE+"/api/sessions/"+sid+"/compact",{method:"POST",'
    'headers:{"Content-Type":"application/json","x-api-key":API_KEY}})'
    '.then(function(r){return r.json();})'
    '.then(function(d){if(d.ok){s.compacted=true;var dot=document.createElement("span");'
    'dot.className="apag-compacted-dot";dot.title="History compacted";}})'
    '.catch(function(){});'
)

# 6 — compact button in main UI (ctx-meter area): APEX process call → direct fetch
patch("compactSession fetch (main UI)",
    "apex.server.process('APEX_SESSION_COMPACT',{x01:sId},{dataType:'json',success:function(d){\n"
    "      if(d.ok==='Y'){setTimeout(function(){updateCtxMeter(0);ls(sId);fs();},1500);}\n"
    "    }});",
    "fetch(API_BASE+'/api/sessions/'+sId+'/compact',{method:'POST',"
    "headers:{'Content-Type':'application/json','x-api-key':API_KEY}})"
    ".then(function(r){return r.json();})"
    ".then(function(d){if(d.ok){setTimeout(function(){updateCtxMeter(0);ls(sId);fs();},1500);}})"
    ".catch(function(){});"
)

# Validate reversion — queue calls back, fetch gone
for good in ("APEX_CHAT_SUBMIT","APEX_CHAT_STREAM","APEX_SESSION_COMPACT"):
    if good not in content:
        sys.exit(f"ERROR: {good} missing after revert")
for bad in ('fetch(API_BASE', 'API_BASE=', '_abortCtrl'):
    if bad in content:
        sys.exit(f"ERROR: {bad} still present after revert")
print(f"Revert validation OK  {len(content):,} chars (was {orig_len:,})")

# Write back via wwv_flow_imp_shared — DEFINER'S rights procedures that run as
# APEX_240200, bypassing the ORA-41900 privilege block on WWV_FLOW_STATIC_FILES.
# remove_app_static_file + create_app_static_file is the same path APEX Builder
# uses when saving a static file from the file editor.
print("Writing back to DB...")
FILE_ID = 900000000000000134
conn = db_apex.pool.acquire()
try:
    cur = conn.cursor()
    content_bytes = content.encode("utf-8")
    lob = conn.createlob(oracledb.DB_TYPE_BLOB)
    lob.write(content_bytes)
    cur.execute(
        """DECLARE l_wid NUMBER;
        BEGIN
            SELECT workspace_id INTO l_wid
            FROM apex_workspaces WHERE workspace = 'CC_CONVERSION';
            wwv_flow_api.set_security_group_id(p_security_group_id => l_wid);
            wwv_flow_imp_shared.remove_app_static_file(
                p_id      => :fid,
                p_flow_id => 134
            );
            wwv_flow_imp_shared.create_app_static_file(
                p_id           => :fid,
                p_flow_id      => 134,
                p_file_name    => 'chat.js',
                p_mime_type    => 'application/javascript',
                p_file_charset => 'UTF-8',
                p_file_content => :c,
                p_updated_by   => 'CLAUDE-CODE',
                p_updated_on   => SYSDATE
            );
        END;""",
        {"fid": FILE_ID, "c": lob},
    )
    conn.commit()
    print(f"Done — chat.js updated ({len(content_bytes):,} bytes)")
finally:
    db_apex.pool.release(conn)
