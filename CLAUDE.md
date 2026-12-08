# Development Rules

- **Plan-Ask-Execute Approach**: For non-trivial changes, always: (1) Plan the implementation approach and steps needed, (2) Ask for user confirmation before proceeding, (3) Execute the work after approval. Present the plan clearly so the user can validate the approach before code changes are made.
- Patch Edits: Use `apply_patch` to modify files; keep edits minimal and focused.
- Planning: For multi-step work, create and update a `manage_todo_list` plan before coding.
- Root-Cause Fixes: Prefer fixing the underlying bug instead of adding superficial patches.
- Scope Discipline: Don’t change unrelated files, public APIs, or rewrite style unless asked.
- Style/Indentation: Preserve the repository's existing indentation and formatting.
- Testing: Run quick import/build checks (e.g. `python -m py_compile` / module import) and any project tests after edits.
- Workers & Async: Run async HTTP work inside `QRunnable` workers using `asyncio.run`; avoid sharing AsyncClient across threads.
- Logging & Diagnostics: Use `api_calls.log` and `connection_errors.log` for API diagnostics; never write secrets to logs (use `credential_logger` for credential events).
- Validation: Prefer local schema validation (`local_validate_user`) when available; avoid unnecessary server dry-runs unless explicitly required.
- Docs & Config: Update `README`/config or per-profile settings when adding persistent behavior.
- Release docs (MANDATORY): Every version-number change **and** every push to git must include updates to `CHANGELOG.md` and `DEVELOPMENT_SPEC.md`.
  - `CHANGELOG.md`: add entries under `[Unreleased]` (or a new version heading when releasing) using the appropriate `Added` / `Changed` / `Fixed` / `Security` / `Documentation` sections.
  - `DEVELOPMENT_SPEC.md`: bump the `**Version:**` and `**Last Updated:**` header fields, and update any section the change affects — architecture tree, technology stack, component tables (workers/dialogs), dependencies, security considerations, and Version History.
  - Both files must be verified against the actual code, not from memory. Component tables and version numbers drift silently; confirm with a quick `grep`/`wc` before claiming they are current.
  - Do not record brittle facts such as per-file line counts in `DEVELOPMENT_SPEC.md`; they go stale immediately.
- Dependencies: When introducing new libraries (e.g. SQLAlchemy, database drivers), add them to `requirements.txt` with appropriate comments and update installation documentation.
- Database policy: JDBC-only for database integrations. Do not implement or reintroduce ODBC-based paths/drivers.
- Safety: Ask before destructive actions (truncating logs, deleting files); confirm via UI dialogs.
- Help Docs (NEW): Always update the application help (UI help dialogs, `show_*_help` text, and `README`) to reflect any functional or UI changes you make.
- Performance:
  - Disable table sorting before bulk updates; re-enable after
  - Use `setRowCount(n)` instead of iterative `insertRow()` calls
  - Create copies of config lists to avoid shared references (`list()`, `.copy()`)
  - Respect saved user preferences; avoid automatic modifications

- Python etiquette: always respect Python formatting rules (PEP 8 style, consistent indentation, etc.). avoid formatting with `apply_patch` that breaks syntax.
- Code review policy: do NOT use background agents or background tasks. Do NOT split work between multiple agents; process files one at a time, sequentially, and update the user regularly on each step.
- Cross-platform logging: when making a change that would also need to be applied to Windows, Linux or other platform variations, record it in `Docs/APP_CHANGES_FOR_MIGRATION.md`.
  Include the date, files changed, applicable platforms, specific modifications (old → new with snippets), and any notes about platform-specific adaptations done or still required.
- Prompt logging: every session, after reading these instructions, log each user prompt to `PROMPT_LOG.md` with a timestamp.
- Issue tracking (NEW): When errors are reported or issues are discovered, document them in `pastissues.md` with date, description, root cause, solution, affected files, and prevention notes. Before making code updates, always check `pastissues.md` to ensure the same issues will not recur. This file must be committed and pushed to GitHub.

---

## Pre-Change Checklist

Before submitting any code change, verify the following items (drawn from `pastissues.md` lessons):

### Qt / UI

- [ ] **Widget-before-signal order**: All `self.*_btn` and other widgets are created before `_populate()` or any method that unblocks signals.
- [ ] **Bulk repopulate with blockSignals**: Any `clear()`/repopulate of a `QListWidget` or `QTableWidget` is wrapped in `blockSignals(True/False)`, followed by a manual state-update call.
- [ ] **Timer shutdown guard**: All active `QTimer`s are stopped in `closeEvent()`; timer callbacks check a `_closing` guard and for required widget existence before accessing UI.
- [ ] **Column layout persistence**: Visual column order is captured via `header.logicalIndex(visual_idx)` (not inverted) just before any table rebuild that could reset it.
- [ ] **View filter correctness**: Filters/toggles check both column metadata (name) and rendered cell values, not just one or the other.

### Data Import / Export

- [ ] **Upsert on conflict**: Bulk-create workers handle duplicate/conflict errors by retrying as updates (not treating them as terminal failures).
- [ ] **Scalar string coercion**: Before writing a value to `flat[target]`, ensure non-bool/non-dict/non-list values are `str`. LDAP/DB sources may return `int` for fields like `employeeNumber` or `address.postalCode` that PingOne requires as strings.
- [ ] **Structured JSON parse only**: During unflatten/import transforms, only `json.loads` values that look like objects/arrays (`{...}` / `[...]`). Do not parse scalar strings like `"75038"`, or they will be recast to numbers.
- [ ] **Post-import column merge**: After a successful import, newly discovered attribute keys are merged into `selected_columns` and the grid is refreshed.
- [ ] **Context-update symmetry**: Any new import or export handler calls `_set_last_data_source()` (and equivalent status-bar updates) in all success branches.
- [ ] **Phone type preservation**: Phone columns are mapped to `phoneNumbers.mobile/work/home` (not bare `phoneNumbers`). Source keys use `col::type` encoding; `get_mapping()` reads back `UserRole` data not display text.
- [ ] **Input stripping**: All user-entered and DB-sourced identifiers (table names, column names) are `.strip()`ped before use in SQL queries.

### Database Connections

- [ ] **Required field validation**: `_make_url()`, `test_connection()`, and `get_table_names()` explicitly reject empty `database` (and `host`) values with a clear error message.
- [ ] **JDBC-only enforcement**: DB connection code and docs support JDBC paths only (MSSQL/MySQL/Oracle); no ODBC driver names, setup steps, or fallback logic.
- [ ] **Query-keyed mappings**: Reusable DB connection profiles store `saved_custom_queries`, `last_custom_query`, `db_import_mapping`, and `db_export_mapping` so users aren't re-prompted.
- [ ] **Persistence on close**: DB connections are written to config whenever the manager dialog closes, not only on `Accepted` result.

### URLs and Config

- [ ] **Full URL preservation**: User-entered URLs (e.g., PingOne Console URL) are stored verbatim; normalization must not strip path, query string, or fragment.
- [ ] **No duplicate params**: Before appending query parameters to a URL, check whether those parameters already exist in the stored URL.

### General

- [ ] **`py_compile` passes**: Run `python3 -m py_compile` on all edited files before committing.
- [ ] **`pastissues.md` reviewed**: Confirm no recurrence of any previously documented root causes.
- [ ] **Help text / README updated**: Any functional or UI change is reflected in relevant `show_*_help` strings and `README.md`.
- [ ] **`CHANGELOG.md` updated**: Required on every version-number change and every push to git.
- [ ] **`DEVELOPMENT_SPEC.md` updated**: Required on every version-number change and every push to git. Bump the `Version:` / `Last Updated:` header and refresh any affected section (architecture tree, technology stack, worker/dialog tables, dependencies, security, Version History).
- [ ] **Docs verified against code**: Component tables and version numbers were confirmed with `grep`/`wc` rather than recalled from memory.

## Session-Specific Rules (from recent certificate & LDAP work)

- **Ask one question at a time**: When seeking clarification, ask a single focused question, not multiple questions bundled together.
- **Ask permission before external connections**: Always ask before connecting to profiles, instances, or external systems (e.g., mattp PingOne instance, LDAP servers).
- **Test with real connections**: Verify fixes with actual LDAP servers (pollicove.net, mattp) where permission is granted; avoid mock testing for critical paths.
- **Close all running instances**: Always kill app processes after testing; prevent orphaned instances that consume resources and interfere with subsequent tests.
- **Surgical, complete fixes**: Make changes that fully address the root cause, not minimal patches. If a fix uncovers related bugs, fix those too (e.g., Keychain hex encoding was related to certificate storage).
- **Commit after each logical fix**: Don't batch unrelated fixes; create separate commits for each distinct issue.
- **Investigate directly when clear**: If the requirement is explicit and unambiguous, investigate and fix without asking unnecessary clarifying questions.
- **End-to-end verification**: Test the complete workflow end-to-end before declaring a fix complete (e.g., certificate retrieval → parsing → storage → retrieval).
- **Update dependencies immediately**: When a new package is required (e.g., cryptography), add it to requirements.txt and install it before proceeding with tests.
