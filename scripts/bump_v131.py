"""Bump Apex Agent chat.js badge v1.3.0 → v1.3.1 and add changelog entry.
Run: cd /home/idmbe/apex-agent && PYTHONPATH=$PWD .venv/bin/python scripts/bump_v131.py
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

# 1 — live badge in the DOM
patch(
    "live badge v1.3.0 → v1.3.1",
    "v.textContent='Apex Agent v1.3.0'",
    "v.textContent='Apex Agent v1.3.1'",
)

# 2 — prepend new changelog entry before the v1.3.0 block
NEW_ENTRY = (
    "'<div class=\"apag-rn-meta\"><span class=\"fa fa-tag\" style=\"margin-right:5px\"></span>"
    "Apex Agent &nbsp;v1.3.1 &nbsp;&mdash;&nbsp; August 5, 2026</div>'+"
    "'<div class=\"apag-rn-section\">'+"
    "'<h3 class=\"fixed\"><span class=\"fa fa-bug\"></span>Fixed</h3>'+"
    "'<ul>'+"
    "'<li><strong>Schema accuracy</strong> &mdash; query results now correctly reflect the "
    "workspace schema; previously some table lookups resolved against the wrong internal account, "
    "causing incorrect row counts and missing results</li>'+"
    "'<li><strong>Cross-schema lookup</strong> &mdash; the assistant no longer reports "
    "&ldquo;not found&rdquo; for objects that exist outside the default schema; it now searches "
    "all accessible schemas before concluding an object is absent</li>'+"
    "'</ul>'+"
    "'<h3 class=\"enhanced\"><span class=\"fa fa-arrow-circle-up\"></span>Enhanced</h3>'+"
    "'<ul>'+"
    "'<li><strong>Adaptive extended thinking</strong> &mdash; complex multi-step analysis "
    "automatically gets a deeper reasoning pass; simple questions remain fast with no extra delay</li>'+"
    "'</ul>'+"
    "'</div>'+"
)
patch(
    "insert v1.3.1 changelog before v1.3.0",
    "'<div class=\"apag-rn-meta\"><span class=\"fa fa-tag\" style=\"margin-right:5px\"></span>Apex Agent &nbsp;v1.3.0 &nbsp;&mdash;",
    NEW_ENTRY + "'<div class=\"apag-rn-meta\"><span class=\"fa fa-tag\" style=\"margin-right:5px\"></span>Apex Agent &nbsp;v1.3.0 &nbsp;&mdash;",
)

print(f"Patches applied  {len(content):,} chars (was {orig_len:,})")

# Verify
assert "v1.3.1" in content, "v1.3.1 not found after patch"
assert content.count("v1.3.1") >= 2, "Expected badge + changelog"
assert "v1.3.0" in content, "v1.3.0 entry should still exist (history)"
print("Verification OK")

# Write back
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
    print(f"Done — chat.js updated to v1.3.1 ({len(content_bytes):,} bytes)")
finally:
    db_apex.pool.release(conn)
