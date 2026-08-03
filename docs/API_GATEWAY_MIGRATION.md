# Apex Agent — API Gateway relay (active architecture)

**Version:** 1.1.1  
**Last Updated:** August 3, 2026  

> **Status: ACTIVE / DEPLOYED.** As of v1.1.1 the OCI API Gateway relay **is** the live
> connectivity path for Apex Agent — no longer a proposal or a "next step". The browser reaches
> the Python backend indirectly: browser → same-origin APEX ON-DEMAND Ajax process →
> server-side `apex_web_service.make_rest_request` → **OCI API Gateway** → Python
> **Quart/Hypercorn** async API server (`server.py`, port `5007`). Two platform rules force this
> shape: (1) a global browser CSP (`default-src 'self'`) forbids the page from calling the
> gateway directly, so every call is relayed through same-origin APEX; and (2) the ADB is locked
> to HTTPS-only with cert-trust constraints (`REQUIRE_OUT_HTTPS=Y` and no private-CA trust on
> serverless ADB), so APEX/ADB can only call **out** through the gateway's DigiCert-trusted cert.
> The standalone `worker.py` polling daemon is **retired** — the API server now processes turns
> in-process. `APAG_CHAT_QUEUE` is **retained**, no longer a work queue but the internal
> streaming buffer the API server writes deltas to and the browser polls (via `APEX_CHAT_STREAM`).

---

## Why the API Gateway — the constraints that shaped it

APEX (App 500) runs a chat UI. The AI logic lives in a Python **Quart/Hypercorn** backend on the
bastion VM at **`10.100.1.186:5007`** (`server.py`). The natural design is: browser → APEX → the
backend makes the request → returns the reply. That requires APEX/ADB to call **out** to the
backend, which on Autonomous Database is blocked by two platform rules that cannot be changed:

| Attempt | Result |
|---|---|
| APEX → `http://10.100.1.186:5007` | `ORA-20987` — `REQUIRE_OUT_HTTPS=Y` is **locked** on ADB (not settable via `APEX_INSTANCE_ADMIN`) |
| APEX → `https://10.100.1.186:5007` (self-signed) | `ORA-29273 / ORA-01031` — ADB won't trust a self-signed cert (confirmed for `ADMIN` too); no supported way to add a private CA on serverless ADB |

A third constraint applies on the browser side: a global Content-Security-Policy
(`default-src 'self'`) forbids the page from issuing a cross-origin `fetch` to the gateway, so
the browser cannot skip APEX either — every call is relayed **server-side** from a same-origin
APEX ON-DEMAND process via `apex_web_service.make_rest_request`.

The fix is to reach the backend through an endpoint whose TLS cert ADB **already trusts**.
Your tenancy already has an **OCI API Gateway** with a DigiCert cert (a public CA ADB trusts):

```
host:  mrvnhaijhf6nddsths3sosgaoq.apigateway.us-ashburn-1.oci.customer-oci.com
cert:  CN=*.apigateway.us-ashburn-1.oci.customer-oci.com, issuer=DigiCert Global G2  (ADB-trusted)
note:  APEX_240200 already holds an HTTP network ACL to this host
```

---

## Step 1 — The route (OCI Console → API Gateway → the gateway → the deployment)

The deployed route is a **dynamic catch-all** that forwards any `/api/*` path to the private
backend — one route serves chat, file operations, and downloads:

- **Path:** `/apex-agent/api/{path*}`
- **Methods:** `ANY` (`GET`, `POST`, `PUT`, `DELETE`)
- **Backend type:** HTTP
- **Backend URL:** `http://10.100.1.186:5007/api/${request.path[path]}`
- CORS is **not** enabled — the browser never calls the gateway directly (blocked by the page
  CSP `default-src 'self'`); all calls are relayed server-side from APEX.

Because it is a catch-all, the same route carries every live endpoint, e.g.:

```
/apex-agent/api/chat/submit              → POST, triggers an in-process turn
/apex-agent/api/fs/<sid>/{list,mkdir,…}  → per-chat file-system operations
/apex-agent/api/files/<sid>/<path>       → GET, file download (base64 relay)
```

The Console shows the deployment's **invoke URL**, e.g.:

```
https://mrvnhaijhf6nddsths3sosgaoq.apigateway.us-ashburn-1.oci.customer-oci.com/<deployment-prefix>
```

So the full chat-submit endpoint is:

```
https://<gateway-host>/<deployment-prefix>/apex-agent/api/chat/submit
```

Verify from the VM:

```bash
curl -s -X POST \
  https://<gateway-host>/<deployment-prefix>/apex-agent/api/chat/submit \
  -H 'Content-Type: application/json' \
  -d '{"message":"ping"}'
```

---

## Step 2 — CC_CONVERSION network ACL to the gateway host (applied)

The page-1 AJAX process runs as the parsing schema **CC_CONVERSION**, so it needs its own ACE
(APEX_240200's existing ACE does not cover it). This grant is **in place**; it was run as
**ADMIN**:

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

## Step 3 — The deployed APEX chat + file relay processes (App 500, Page 1)

The active `APEX_CHAT_SUBMIT` ON-DEMAND process does two things in one call: it **inserts a
`PENDING` row into `APAG_CHAT_QUEUE`** (which yields the `request_id` the browser polls) and
then **relays a trigger** to the API server. Because we now use HTTPS to a trusted host, the
outbound call succeeds (no `ORA-20987`, no cert error). The API server picks the turn up
in-process and streams tokens back onto that same queue row:

```plsql
DECLARE
  l_body     CLOB;
  l_response CLOB;
BEGIN
  -- (elsewhere in the process: INSERT INTO apag_chat_queue (...) RETURNING id INTO l_req_id;)
  apex_json.initialize_clob_output;
  apex_json.open_object;
  apex_json.write('message',    apex_application.g_x01);
  apex_json.write('request_id', l_req_id);
  IF apex_application.g_x02 IS NOT NULL AND LENGTH(TRIM(apex_application.g_x02)) > 0 THEN
    apex_json.write('session_id', apex_application.g_x02);
  END IF;
  apex_json.close_object;
  l_body := apex_json.get_clob_output;
  apex_json.free_output;

  apex_web_service.g_request_headers(1).name  := 'Content-Type';
  apex_web_service.g_request_headers(1).value := 'application/json';
  l_response := apex_web_service.make_rest_request(
    p_url         => 'https://<gateway-host>/<deployment-prefix>/apex-agent/api/chat/submit',
    p_http_method => 'POST',
    p_body        => l_body
  );
  apex_web_service.g_request_headers.delete;
  htp.prn(l_response);   -- returns request_id to the browser; streaming follows via APEX_CHAT_STREAM
END;
```

The **file-workspace** relay processes — `APEX_FS` (dispatcher), `APEX_FS_DOWNLOAD` (base64
relay), and `APEX_FS_UPLOAD` — use the identical `make_rest_request` pattern against the same
catch-all route, pointing at `/api/fs/<sid>/…` and `/api/files/<sid>/<path>` respectively.

## Step 4 — Page JS: submit then poll for the stream

The page JS keeps the **submit-then-poll** shape (this is what gives the live-typing effect):
`send()` calls `apex.server.process('APEX_CHAT_SUBMIT', {x01:text, x02:sId})` to enqueue and
trigger the turn, stores the returned `request_id`, then polls `APEX_CHAT_STREAM` every ~500 ms
for new deltas until `STATUS='DONE'`. The browser never queries the DB directly and never calls
the gateway directly — both the trigger and the poll go through same-origin APEX processes.

## Step 5 — Retire the standalone worker (done) — but keep the queue

The standalone `worker.py` polling **daemon is retired**: the API server (`server.py`) reuses
its processing function (`worker._process`) and runs the turn **in-process** when
`/api/chat/submit` fires. `APAG_CHAT_QUEUE` is **not** dropped — it is repurposed as the
**streaming buffer**: the API server writes stream deltas to the row and `APEX_CHAT_STREAM`
reads them back for the browser. The gateway forwards to `http://10.100.1.186:5007/api/*`.

### Why not browser-direct?
A browser-direct `fetch` to the gateway (with CORS on the deployment) would skip APEX entirely,
but the global page CSP (`default-src 'self'`) blocks it. The same-origin APEX relay is therefore
**mandatory**, not optional — which is why CORS is left disabled on the deployment.

---

## Superseded design (historical, v1.0.x): standalone worker.py DB-queue polling

> **Historical — no longer active.** This was the pre-v1.1.1 design, before OCI Console access
> was available. It is retained here for reference. The queue table survives (as the streaming
> buffer, see Step 5); the standalone poller does not.

There was no outbound call from ADB. Flow:

```
Browser → APEX_CHAT_SUBMIT  → INSERT APAG_CHAT_QUEUE (status=PENDING)
worker.py (on the VM)       → polled queue via its own DB connection, ran agent.py,
                              wrote stream_text/stream_seq incrementally (status=DONE)
Browser → APEX_CHAT_STREAM  → polled queue row, read stream_text until DONE, rendered reply
```

Key files were: `src/worker.py` (VM), table `CC_CONVERSION.APAG_CHAT_QUEUE`, processes
`APEX_CHAT_SUBMIT` / `APEX_CHAT_STREAM` on App 500 Page 1. It worked with only DB + VM access —
no OCI Console. The difference under v1.1.1: `APEX_CHAT_SUBMIT` now also relays a trigger through
the gateway, and the turn is processed **in-process by `server.py`** rather than by a separate
polling daemon.

## Migration status: complete

All three prerequisites for the switch are now met, and the migration is **done**:
1. ✅ OCI Console access was available; the catch-all route is added to the gateway deployment
2. ✅ The `CC_CONVERSION` network ACL grant (Step 2) has been applied by ADMIN
3. ✅ The Quart/Hypercorn server (`server.py`) runs and is reachable at `http://10.100.1.186:5007`

The Gateway path carries `/api/chat/submit` (fire-and-return; the turn is processed in-process
and streamed onto the queue row) plus the file-workspace routes `/api/fs/*` and `/api/files/*`,
all from APEX PL/SQL via `make_rest_request`. The standalone `worker.py` daemon is retired;
`APAG_CHAT_QUEUE` is retained as the streaming buffer (not dropped).
