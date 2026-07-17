# Apex Agent — API Gateway migration (target architecture)

> **Status:** NOT active yet. The chat currently runs on the **DB-queue polling** design
> (see "Current design" below) because it needs no OCI Console access. Switch to this
> API-Gateway design once you have OCI Console / API Gateway management rights — it gives
> instant (non-polled) responses and a cleaner request/response flow.

---

## Why this is the preferred design

APEX (App 500) runs a chat UI. The AI logic lives in a Python (Quart) backend on the
bastion VM at **`10.100.1.186:8766`**. The natural design is: browser → APEX → the backend
makes the request → returns the reply. That requires APEX/ADB to call **out** to the backend,
which on Autonomous Database is blocked by two platform rules we **cannot** change:

| Attempt | Result |
|---|---|
| APEX → `http://10.100.1.186:8766` | `ORA-20987` — `REQUIRE_OUT_HTTPS=Y` is **locked** on ADB (not settable via `APEX_INSTANCE_ADMIN`) |
| APEX → `https://10.100.1.186:8766` (self-signed) | `ORA-29273 / ORA-01031` — ADB won't trust a self-signed cert (confirmed for `ADMIN` too); no supported way to add a private CA on serverless ADB |

The fix is to reach the backend through an endpoint whose TLS cert ADB **already trusts**.
Your tenancy already has an **OCI API Gateway** with a DigiCert cert (a public CA ADB trusts):

```
host:  mrvnhaijhf6nddsths3sosgaoq.apigateway.us-ashburn-1.oci.customer-oci.com
cert:  CN=*.apigateway.us-ashburn-1.oci.customer-oci.com, issuer=DigiCert Global G2  (ADB-trusted)
note:  APEX_240200 already holds an HTTP network ACL to this host
```

---

## Step 1 — Add the route (OCI Console → API Gateway → your gateway → a deployment)

Create (or add to an existing deployment) a route that forwards to the private backend:

- **Path:** `/apex-agent/api/{path*}`
- **Methods:** `GET`, `POST`  (or `ANY`)
- **Backend type:** HTTP
- **Backend URL:** `http://10.100.1.186:8766/api/${request.path[path]}`
- (Optional) enable CORS on the deployment if you also want to call it directly from the browser.

After saving, the Console shows the deployment's **invoke URL**, e.g.:

```
https://mrvnhaijhf6nddsths3sosgaoq.apigateway.us-ashburn-1.oci.customer-oci.com/<deployment-prefix>
```

So the full chat endpoint becomes:

```
https://<gateway-host>/<deployment-prefix>/apex-agent/api/chat/sync
```

Verify from the VM:

```bash
curl -s -X POST \
  https://<gateway-host>/<deployment-prefix>/apex-agent/api/chat/sync \
  -H 'Content-Type: application/json' \
  -d '{"message":"ping"}'
```

---

## Step 2 — Grant CC_CONVERSION a network ACL to the gateway host

The page-1 AJAX process runs as the parsing schema **CC_CONVERSION**, so it needs its own ACE
(APEX_240200's existing ACE does not cover it). Run as **ADMIN**:

```sql
BEGIN
  DBMS_NETWORK_ACL_ADMIN.APPEND_HOST_ACE(
    host => 'mrvnhaijhf6nddsths3sosgaoq.apigateway.us-ashburn-1.oci.customer-oci.com',
    ace  => xs$ace_type(
      privilege_list => xs$name_list('connect','resolve'),
      principal_name => 'CC_CONVERSION',
      principal_type => xs_acl.ptype_db
    )
  );
  COMMIT;
END;
/
```

(Host-level, no port — `resolve` cannot be combined with a port range, that raises `ORA-24244`.)

---

## Step 3 — Point the APEX chat process at the gateway (App 500, Page 1)

Replace the DB-queue `APEX_CHAT_SUBMIT`/`APEX_CHAT_POLL` processes with a single synchronous
`APEX_CHAT_CALL` (ON_DEMAND / "Ajax Callback") that does the outbound call. Because we now use
HTTPS to a trusted host, this call succeeds (no `ORA-20987`, no cert error):

```plsql
DECLARE
  l_body     CLOB;
  l_response CLOB;
BEGIN
  apex_json.initialize_clob_output;
  apex_json.open_object;
  apex_json.write('message', apex_application.g_x01);
  IF apex_application.g_x02 IS NOT NULL AND LENGTH(TRIM(apex_application.g_x02)) > 0 THEN
    apex_json.write('session_id', apex_application.g_x02);
  END IF;
  apex_json.close_object;
  l_body := apex_json.get_clob_output;
  apex_json.free_output;

  apex_web_service.g_request_headers(1).name  := 'Content-Type';
  apex_web_service.g_request_headers(1).value := 'application/json';
  l_response := apex_web_service.make_rest_request(
    p_url         => 'https://<gateway-host>/<deployment-prefix>/apex-agent/api/chat/sync',
    p_http_method => 'POST',
    p_body        => l_body
  );
  apex_web_service.g_request_headers.delete;
  htp.prn(l_response);
END;
```

## Step 4 — Simplify page JS back to request/response

Replace the submit-then-poll logic in `send()` with a single `apex.server.process('APEX_CHAT_CALL', {x01:text, x02:sId})` call that shows the reply from the response (the `dataType:'json'` handler). Remove the polling loop and `APEX_CHAT_POLL`/`APEX_CHAT_SUBMIT`.

## Step 5 — Retire the queue

Once verified: stop `worker.py`, and (optionally) drop `APAG_CHAT_QUEUE`
(`work-area/.../\.ddl-dml_rollback/rollback_ddl_*_queue.sql`). The backend can go back to being
a plain HTTP service (the gateway forwards to `http://10.100.1.186:8766`).

### Browser-direct alternative (no ADB involved at all)
If you enable CORS on the gateway deployment, you can skip APEX entirely for the call: have the
page JS `fetch('https://<gateway-host>/<deployment-prefix>/apex-agent/api/chat/sync', …)`
directly. Simpler, but you must handle CORS/preflight on the gateway.

---

## Current design (interim, active now): DB-queue polling

No outbound call from ADB. Flow:

```
Browser → APEX_CHAT_SUBMIT  → INSERT APAG_CHAT_QUEUE (status=PENDING)
worker.py (on the VM)       → polls queue via its existing DB connection, runs agent.py,
                              writes assistant turn + queue.response (status=DONE)
Browser → APEX_CHAT_POLL    → reads queue row until DONE, shows reply
```

Files: `worker.py` (VM), table `APAG_CHAT_QUEUE`, processes `APEX_CHAT_SUBMIT` / `APEX_CHAT_POLL`
on App 500 page 1. This works with only DB + VM access — no OCI Console.
