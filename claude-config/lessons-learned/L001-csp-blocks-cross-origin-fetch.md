# L001 — A page's global CSP blocks browser→external-API fetch; relay through same-origin APEX

## Symptom

Browser chat showed **"Connection error. Please retry."** after migrating `chat.js` to call an
external API with `fetch()` (OCI API Gateway). Server-side the API worked perfectly (curl through
the gateway returned a full response), but the browser call failed.

Console (the smoking gun):
```
Refused to connect to 'https://…apigateway…/idm07/api/chat' because it violates the
document's Content Security Policy directive: "default-src 'self'". Note that 'connect-src'
was not explicitly set, so 'default-src' is used as a fallback. The action has been blocked.
```

## Root cause

The APEX domain (`dev.idm.oracle.accenture.com`) emits a global
`Content-Security-Policy: default-src 'self'; …` with **no `connect-src`**. With no `connect-src`,
`default-src 'self'` blocks **every** cross-origin browser transport — `fetch`, `EventSource`, **and**
WebSocket — to any origin other than the page's own.

Crucially, this CSP is injected by the **web tier / load balancer**, NOT the APEX app:
- App 500 (which has *no* custom HTTP Response Headers) returns the **identical** CSP.
- `apex_admin` returns the identical CSP; bare `/ords/` returns none.
- Setting App → Shared Components → Security → HTTP Response Headers saves to
  `apex_applications.http_response_headers` but the served header **never changes** (web tier wins).

So you cannot fix this from inside APEX, and a `<meta>` CSP can only *tighten*, never *loosen*.

## Fix (works with zero infra/web-tier access)

Keep every browser call **same-origin** (`apex.server.process` Ajax → APEX), and let the **server side**
reach the external API (no CSP applies server-to-server):

1. Browser → same-origin APEX Ajax process → inserts a queue row, then calls the gateway via
   `apex_web_service.make_rest_request` (+ `x-api-key`) to trigger processing.
2. The API service does the work and streams chunks back onto the queue row (a DB table).
3. Browser polls a same-origin APEX Ajax process for the chunks → live streaming preserved.

This preserves token-by-token streaming through polling and needs no CSP/LB change. If you *do* control
the web tier, the alternative is adding `connect-src <api-origin>` (or a same-origin reverse-proxy path).

## Tells / how to diagnose fast

- Prove the API works out-of-browser first (`curl` through the gateway). If that's green but the browser
  fails, suspect CSP/CORS.
- Confirm in-browser without app login: run a `fetch()` to the target in the login page's console and read
  `browser_console_messages` — a CSP violation names the exact directive.
- Locate the CSP's source: compare the header on a second app that has no custom headers. Same header ⇒
  it's the web tier, not the app.

## See also
- Strategy [S014](../strategies/S014-playwright-apex-builder-fallback.md) (Playwright→Builder for privilege walls)
- Memory: `apex-agent-134-api-relay`
