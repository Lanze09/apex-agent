# Coding Standards

Project conventions for everything Claude (or a human) writes into this APEX workspace — naming, style, ID reservation, file layout. Read this before starting work.

---

## 1. ID reservation — prevent merge conflicts <a id="id-reservation"></a>

**The rule.** Before creating any new page, region with `static_id`, item, button, process, dynamic action, validation, branch, computation, application item, application process, LOV, or authorization scheme — call:

```python
mcp__apex__list_reserved_ids(application_id=<your_wc_app_id>)
```

The tool resolves the main app from any working-copy id, walks every WC descended from it, and returns:

- `reserved.pages.page_id_set` — every page id in use across the family
- `reserved.regions.static_id_set`, `regions.region_name_set`
- `reserved.items.item_name_set`, `items.item_id_set`
- (and the same for buttons, processes, DAs, app items, app processes, LOVs, auth schemes)
- `next_safe.page_id` — smallest free page id ≥ 100

**Pick an id outside the reserved set.** When the WC merges back to main, the chosen id won't collide with another developer's parallel WC.

**Why this matters.** Several developers cut working copies from the same main app at the same time. Each WC works on its own slice of the app. When they merge back, two WCs that both invented page 200 (or static_id `EMP_TABLE`) will conflict. The query is cheap; merge cleanup is not.

**Exception:** none. Run the query every time a new component id is needed — even on "small" changes.

---

## 2. Naming conventions

### 2.1 Pages

- **Page ID:** integer ≥ 100 (admin/utility pages may use 9000+ block; verify against `list_reserved_ids`).
- **Page Name:** title-case English, no abbreviations (`Customer Onboarding`, not `Cust Onboard`).
- **Page Alias:** uppercase snake — `CUSTOMER_ONBOARDING`. Used in URLs.
- **Authorization scheme:** required for every non-public page; defaults to the app's auth scheme.

### 2.2 Items

- **Page item names:** `P{page_id}_{noun}_{noun}` — uppercase, underscores. Example: `P210_CUSTOMER_NAME`, `P210_DOB`.
- **Application items:** `G_{noun}` (global), `F_{noun}` (function-scoped). Example: `G_USER_TIMEZONE`.
- Avoid hyphens, spaces, lowercase letters, and special characters in item names.

### 2.3 Regions

- **Region Name:** human-readable title (`Customer Details`).
- **Static ID:** required when region is referenced by JS, CSS, dynamic actions, or other regions. Format: `{purpose}_{type}` lowercase, hyphens — `customer-details-form`, `orders-ig`. Static IDs become DOM IDs.
- **Display Sequence:** multiples of 10 (10, 20, 30…) so future inserts have room.

### 2.4 Buttons

- **Button Name:** uppercase snake — `SAVE`, `CANCEL`, `RUN_REPORT`.
- **Button Static ID:** lowercase hyphens — `btn-save`, `btn-run-report`. Required for JS/DA targets.

### 2.5 Processes / DAs / Validations / Branches

- **Process Name:** verb-led, sentence case — `Save Customer`, `Send Confirmation Email`.
- **Dynamic Action Name:** event-led, sentence case — `On Save click — refresh report`.
- **Validation Name:** noun-led — `DOB must be in the past`.
- **Branch Name:** target-led — `Go to Page 211 on success`.

### 2.6 Database objects

- **Tables:** uppercase snake — `CUSTOMERS`, `ORDERS`. Plural form.
- **Columns:** uppercase snake — `CUSTOMER_ID`, `EMAIL_ADDRESS`. Singular.
- **Sequences:** `<TABLE>_SEQ` — `CUSTOMERS_SEQ`.
- **Triggers:** `<TABLE>_<event>_TRG` — `CUSTOMERS_BIU_TRG` (before-insert-update).
- **Indexes:** `<TABLE>_<purpose>_IX` — `CUSTOMERS_EMAIL_IX`.
- **Foreign keys:** `<CHILD>_<PARENT>_FK` — `ORDERS_CUSTOMERS_FK`.
- **Packages:** `PKG_<noun>` — `PKG_CUSTOMER_API`. Procedures inside use lowercase names.

---

## 3. PL/SQL style

### 3.1 Formatting

```pl
PROCEDURE save_customer (
    p_customer_id  IN OUT NUMBER,
    p_name         IN     VARCHAR2,
    p_email        IN     VARCHAR2
) IS
    l_now  DATE := SYSDATE;
BEGIN
    IF p_customer_id IS NULL THEN
        INSERT INTO customers (customer_id, name, email, created_on)
        VALUES (customers_seq.NEXTVAL, p_name, p_email, l_now)
        RETURNING customer_id INTO p_customer_id;
    ELSE
        UPDATE customers
           SET name  = p_name,
               email = p_email
         WHERE customer_id = p_customer_id;
    END IF;
EXCEPTION
    WHEN OTHERS THEN
        apex_debug.error('save_customer failed: %s', SQLERRM);
        RAISE;
END save_customer;
```

- **Keywords uppercase** (`PROCEDURE`, `BEGIN`, `IF`, `END`).
- **Identifiers lowercase** (`p_customer_id`, `customers_seq`).
- **Parameter prefixes:** `p_` (in/out), `l_` (local), `g_` (global package state — avoid).
- **One statement per line.** Align continuation by the keyword.
- **Always name the END:** `END save_customer;` not bare `END;`.

### 3.2 Errors

- Always re-`RAISE` after logging unless you have a deliberate reason to swallow.
- Use `apex_debug.error` / `apex_debug.warn` / `apex_debug.info` for runtime logs — surfaces in `APEX_DEBUG_MESSAGES`.
- Don't catch `WHEN OTHERS` and silently return; that hides bugs.

### 3.3 SQL inside PL/SQL

- Use bind variables, never concatenation: `WHERE customer_id = p_id` (good) vs `WHERE customer_id = ' || p_id` (forbidden — SQL injection).
- For dynamic SQL, use `DBMS_ASSERT` to whitelist identifier-form input.

---

## 4. APEX-specific rules

### 4.1 Native primitive before custom code

Before writing custom HTML / CSS / JavaScript in any APEX mutation, check for a native APEX primitive first:

- `create_page_button`, `create_page_item`, `create_page_plug` with a `NATIVE_*` source type
- Dynamic actions
- Shared components (LOVs, auth schemes, lists)

Custom code is the **fallback**, not the default. See [L012](../claude-config/lessons-learned/L012-check-apex-native-before-custom-code.md).

### 4.2 No direct DML on `WWV_FLOW_*`

Internal APEX base tables. Use supported APIs:

- `apex_export` — read source
- `apex_application_install` — install/upgrade
- `wwv_flow_imp_*` — component-level metadata writes (used inside `install_page`)
- `wwv_flow_page_dev`, `wwv_flow_copy`, `wwv_flow_working_copy_dev` — page lifecycle

### 4.3 Working Copy gate

UI-level changes — pages, regions, items, buttons, DAs, processes, validations, branches, LOVs, auth schemes, layouts, CSS, templates — **only** target a Working Copy. Never the main / source / production app. See [WORKSPACE_CHANGE_PROTOCOL.md §3](../claude-config/WORKSPACE_CHANGE_PROTOCOL.md) and the `apex-mutation` skill.

### 4.4 Functionality first, design later

Deliver one region at a time. Verify it renders. Then move on. Skip styling until the feature works end-to-end.

### 4.5 Static IDs on anything addressed externally

If a region, button, or item is referenced by JS, CSS, a dynamic action, or another region, give it a static ID. Don't rely on auto-generated APEX numeric IDs — they change between exports.

---

## 5. JavaScript & CSS

### 5.1 Where to put code

- **Page-scoped** (specific to one page): page-level JS / CSS attributes.
- **App-scoped** (used on many pages): application-level JS / CSS (Shared Components → User Interface Attributes).
- **Reusable across apps**: a static file under `Static Application Files` and reference in app properties.

Don't paste large blobs into individual region properties — they become unfindable.

### 5.2 JavaScript style

- Use `apex.item('P210_NAME').setValue('x')`, never DOM hacks like `$('#P210_NAME').val('x')` — APEX item APIs handle session state correctly.
- Wire UI events through dynamic actions when possible. Custom JS goes in **page JS** with `apex.jQuery(function() { … });` for ready-state.
- Namespace any global helpers: `window.MyApp = window.MyApp || {}; MyApp.doThing = function() { … };`.

### 5.3 CSS style

- Prefer the theme's existing CSS classes (Universal Theme 42) over custom CSS.
- Custom selectors should be specific to a static ID: `#customer-details-form .t-Form-itemRequired { … }`.
- Never `!important` unless overriding a theme rule that has no other path.

---

## 6. Git workflow (for the team)

> The repo migration to VBS and the branch protections are configured by the engagement lead. Once VBS is in place, developers follow this:

1. **`main`** — protected. No direct pushes. Holds the canonical template / instructions / component map.
2. **Feature branches** — one per developer or per feature. Each developer creates a working copy of the main APEX app from this branch.
3. **Before creating any new component**, run `mcp__apex__list_reserved_ids` (covers every active WC).
4. **Sync from main:**
   ```
   git checkout my-feature
   git pull --ff-only origin main      # bring in latest instruction/template updates
   git push
   ```
5. **Merge to main:** PR only. Reviewer checks (a) APEX changes match the WC, (b) the component map is regenerated, (c) instructions/templates updates are documented.

Updates to coding standards / instructions / templates themselves go through the same PR flow.

---

## 7. File layout in this repo

| Where | What goes there |
|---|---|
| [apex-mcp/apex_mcp/](../apex-mcp/apex_mcp/) | MCP server source. New tools: `tools_*.py` + register in `server.py`. |
| [claude-config/apex-patterns/](../claude-config/apex-patterns/) | Component recipes (`*.md`) — one per component class. |
| [claude-config/lessons-learned/](../claude-config/lessons-learned/) | `L###-*.md` — every error-and-fix cycle becomes a new entry. |
| [claude-config/strategies/](../claude-config/strategies/) | `S###-*.md` — proven non-obvious techniques. Dedup before adding. |
| [.claude/skills/](../.claude/skills/) | Auto-loading skills (`apex-mutation`, `apex-testing`, `apex-knowledge`). |
| [docs/](../docs/) | User-facing documentation. |
| [templates/prompts/](../templates/prompts/) | Copy-paste prompt starters. |
| [templates/workflows/](../templates/workflows/) | Multi-step procedures. |

When adding a new file, place it where the **reader** would expect to find it. Don't bury patterns under docs/ or vice versa.

---

## 8. Documentation

- **Comments in code** — write only the *why*, never the *what*. Code already says what.
- **README per directory** — only if a directory's contents need framing (`apex-patterns/`, `lessons-learned/` have INDEXes for that reason).
- **One source of truth.** When two docs disagree, fix one and link the other to it. Don't fork.
- **Live data wins.** Reference docs (component map, IDM-ref pack) may be stale; the database is not. When in doubt, query.
