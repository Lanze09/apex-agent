#!/usr/bin/env python3
"""Quick DB connection test — reads local .env, opens one connection, runs SELECT DUAL."""
import os
import sys
import time

# Load .env from the project root (one level up from scripts/)
_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_env_file = os.path.join(_root, ".env")
if os.path.exists(_env_file):
    with open(_env_file) as _f:
        for _line in _f:
            _line = _line.strip()
            if _line and not _line.startswith("#") and "=" in _line:
                _k, _, _v = _line.partition("=")
                os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))

try:
    import oracledb
except ImportError:
    sys.exit("oracledb not installed — activate the venv first: source .venv/bin/activate")

user = os.environ.get("DB_APEX_USER")
password = os.environ.get("DB_APEX_PASS")
dsn = os.environ.get("DB_APEX_DSN")
wallet_loc = os.environ.get("DB_APEX_WALLET_LOC")
wallet_pass = os.environ.get("DB_APEX_WALLET_PASS")

if not all([user, password, dsn]):
    sys.exit("Missing DB_APEX_USER / DB_APEX_PASS / DB_APEX_DSN in .env")

print(f"Connecting as {user} ...")
t0 = time.time()
try:
    conn = oracledb.connect(
        user=user,
        password=password,
        dsn=dsn,
        wallet_location=wallet_loc or None,
        wallet_password=wallet_pass or None,
    )
    elapsed = time.time() - t0
    cur = conn.cursor()
    cur.execute("SELECT USER, SYSDATE FROM DUAL")
    db_user, db_date = cur.fetchone()
    cur.close()
    conn.close()
    print(f"OK — connected in {elapsed:.2f}s")
    print(f"  DB user : {db_user}")
    print(f"  DB date : {db_date}")
except oracledb.Error as e:
    elapsed = time.time() - t0
    print(f"FAILED after {elapsed:.2f}s: {e}")
    sys.exit(1)
