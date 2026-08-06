"""Patch chat.js (app 134) to add the Extreme Thinking visual indicator.

Changes:
1. CSS: replace plain .apag-working padding with styled indicator + animation
2. _showWork(): render the new indicator HTML instead of bare dots
"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from apex_mcp.db import db_apex
import oracledb

FILE_ID = 900000000000000134

print("Reading chat.js from DB...")
rows = db_apex.execute_query(
    "SELECT file_content FROM apex_application_static_files "
    "WHERE application_id=134 AND file_name='chat.js'", {})
if not rows:
    sys.exit("ERROR: chat.js not found in app 134")
raw = rows[0]["file_content"]
content = raw.read() if hasattr(raw, "read") else raw
if isinstance(content, bytes):
    content = content.decode("utf-8")
print(f"Read {len(content):,} chars")
orig_len = len(content)

def patch(label, old, new):
    global content
    if old not in content:
        sys.exit(f"ERROR: anchor not found for {label!r}")
    content = content.replace(old, new, 1)
    print(f"  OK: {label}")

# ── 1. Replace .apag-working CSS and add indicator styles + animation ──────────
patch(
    "CSS: apag-working → indicator styles",
    '".apag-working{padding:2px 2px 10px;}"',
    (
        '".apag-working{padding:4px 0 12px;}"'
        '+"@keyframes apag-think-glow{0%,100%{box-shadow:0 0 0 rgba(124,58,237,0);border-color:rgba(124,58,237,.3);}50%{box-shadow:0 0 10px rgba(124,58,237,.35);border-color:rgba(124,58,237,.75);}}"'
        '+"@keyframes apag-think-flash{0%,100%{opacity:.7;}50%{opacity:1;transform:scale(1.15);}}"'
        '+"@keyframes apag-think-dot{0%,80%,100%{transform:scale(0);opacity:.3;}40%{transform:scale(1);opacity:1;}}"'
        '".apag-xt-badge{display:inline-flex;align-items:center;gap:7px;padding:5px 13px 5px 10px;'
        'background:linear-gradient(135deg,rgba(124,58,237,.13),rgba(79,70,229,.13));'
        'border:1px solid rgba(124,58,237,.35);border-radius:20px;color:#a78bfa;font-size:12px;'
        'font-weight:500;letter-spacing:.01em;'
        'animation:apag-think-glow 2s ease-in-out infinite;}"'
        '".apag-xt-icon{animation:apag-think-flash 1.4s ease-in-out infinite;display:inline-block;font-size:13px;}"'
        '".apag-xt-dots span{display:inline-block;width:4px;height:4px;border-radius:50%;'
        'background:#a78bfa;margin:0 1px;animation:apag-think-dot 1.2s ease-in-out infinite;}"'
        '".apag-xt-dots span:nth-child(2){animation-delay:.2s;}"'
        '".apag-xt-dots span:nth-child(3){animation-delay:.4s;}"'
    ),
)

# ── 2. Replace _showWork innerHTML — use the new indicator badge ────────────────
patch(
    "_showWork: render Extreme Thinking badge",
    "_workEl.innerHTML='<span class=\"apag-thinking-dots\"><span></span><span></span><span></span></span>';",
    "_workEl.innerHTML='<div class=\"apag-xt-badge\">"
    "<span class=\"apag-xt-icon\">&#x26A1;</span>"
    "<span>Extreme Thinking</span>"
    "<span class=\"apag-xt-dots\"><span></span><span></span><span></span></span>"
    "</div>';",
)

print(f"Patches applied  {len(content):,} chars (was {orig_len:,})")

assert "apag-xt-badge" in content, "badge class not found after patch"
assert "apag-think-glow" in content, "glow animation not found after patch"
print("Verification OK")

print("Writing back to DB...")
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
