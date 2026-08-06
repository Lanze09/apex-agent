"""Release v1.3.2 — fix Extreme Thinking scroll + JS syntax error."""
import os, sys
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

# 1. Badge version
patch("badge: v1.3.1 → v1.3.2",
    "Apex Agent v1.3.1",
    "Apex Agent v1.3.2")

# 2. Prepend v1.3.2 release notes entry before v1.3.1 entry
V132_ENTRY = (
    "'<div class=\"apag-rn-meta\"><span class=\"fa fa-tag\" style=\"margin-right:5px\"></span>"
    "Apex Agent &nbsp;v1.3.2 &nbsp;&mdash;&nbsp; August 5, 2026</div>'"
    "+'<div class=\"apag-rn-section\">'"
    "+'<h3 class=\"fixed\"><span class=\"fa fa-bug\"></span>Fixed</h3>'"
    "+'<ul>'"
    "+'<li><strong>Auto-scroll for tool chips and Extreme Thinking</strong> &mdash; "
    "tool chips and the Extreme Thinking badge now snap the view to the bottom when they appear, "
    "matching the same scroll-follow behaviour as streaming text; "
    "scrolling up still pauses auto-scroll as before</li>'"
    "+'<li><strong>Extreme Thinking indicator JS syntax error</strong> &mdash; "
    "missing <code>+</code> operators between CSS string literals caused the entire chat.js to "
    "fail parsing, breaking recent-chats loading and all UI features introduced in v1.3.1</li>'"
    "+'</ul>'"
    "+'</div>'"
    "+"
)

patch("release notes: insert v1.3.2 before v1.3.1",
    "'<div class=\"apag-rn-meta\"><span class=\"fa fa-tag\" style=\"margin-right:5px\"></span>"
    "Apex Agent &nbsp;v1.3.1",
    V132_ENTRY
    + "'<div class=\"apag-rn-meta\"><span class=\"fa fa-tag\" style=\"margin-right:5px\"></span>"
    "Apex Agent &nbsp;v1.3.1"
)

# Validate
try:
    import esprima
    esprima.parseScript(content)
    print("JS syntax OK — esprima passed")
except Exception as e:
    sys.exit(f"Still broken: {e}")

print("Writing to DB...")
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
    print(f"Done — chat.js v1.3.2 ({len(content_bytes):,} bytes)")
finally:
    db_apex.pool.release(conn)
