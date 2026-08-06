"""Fix auto-scroll for tool chips and Extreme Thinking badge.

Problem: sb() uses a post-append distance check (<80px). When a chip/badge
adds ~40-60px of height in one shot, scrollHeight grows by more than 80px
and the check fails — the view doesn't follow.
Also, _showWork() appends its element AFTER sb() runs in the poll loop,
so it never gets a scroll call at all.

Fix: pass sb(!_noAutoscroll) — force=true when the user hasn't scrolled up,
meaning "follow the bottom unconditionally if the user is pinned there."
"""
import os, sys, re
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from apex_mcp.db import db_apex
import oracledb

FILE_ID = 900000000000000134

rows = db_apex.execute_query(
    "SELECT file_content FROM apex_application_static_files "
    "WHERE application_id=134 AND file_name='chat.js'", {})
raw = rows[0]["file_content"]
content = raw.read() if hasattr(raw, "read") else raw
if isinstance(content, bytes):
    content = content.decode("utf-8")
print(f"Read {len(content):,} chars")

def patch(label, old, new):
    global content
    if old not in content:
        sys.exit(f"ERROR: anchor not found for {label!r}")
    content = content.replace(old, new, 1)
    print(f"  OK: {label}")

# 1. addToolChip — sb() → sb(!_noAutoscroll)
#    The chip is already appended; just swap the trailing sb() call.
patch(
    "addToolChip: force-scroll when user is pinned to bottom",
    "M.appendChild(c);sb();return c;}",
    "M.appendChild(c);sb(!_noAutoscroll);return c;}"
)

# 2. _showWork — append element then scroll
#    Current: ...M.appendChild(_workEl);}_workEl.style.display="";}
#    Add sb(!_noAutoscroll) after display is set.
patch(
    "_showWork: scroll after appending indicator",
    "_workEl.style.display=\"\";}",
    "_workEl.style.display=\"\";sb(!_noAutoscroll);}"
)

# Validate
try:
    import esprima
    esprima.parseScript(content)
    print("JS syntax OK — esprima passed")
except Exception as e:
    sys.exit(f"Still broken: {e}")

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
            wwv_flow_imp_shared.remove_app_static_file(p_id => :fid, p_flow_id => 134);
            wwv_flow_imp_shared.create_app_static_file(
                p_id => :fid, p_flow_id => 134,
                p_file_name => 'chat.js', p_mime_type => 'application/javascript',
                p_file_charset => 'UTF-8', p_file_content => :c,
                p_updated_by => 'CLAUDE-CODE', p_updated_on => SYSDATE);
        END;""",
        {"fid": FILE_ID, "c": lob},
    )
    conn.commit()
    print(f"Done — chat.js updated ({len(content_bytes):,} bytes)")
finally:
    db_apex.pool.release(conn)
