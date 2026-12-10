# Application Changes for Migration

This document captures modifications to the application that also need to be
mirrored on other platforms (Windows, Linux, mobile clients, etc.) whenever
such changes are made. Each entry should include:

- **Date**: YYYY-MM-DD
- **Files changed**: list of paths
- **Platforms affected**: Windows, Linux, both, or others
- **Description**: what was changed (old -> new, include code snippets if helpful)
- **Notes**: any platform-specific considerations or remaining work

---

- **Date**: 2026-04-14
- **Files changed**: app.py
- **Platforms affected**: macOS, Windows, Linux
- **Description**: Set explicit Qt application naming at startup so native app/menu labels use the product name instead of the Python interpreter name.
  - Old:
    - `app = QtWidgets.QApplication([])`
  - New:
    - `app = QtWidgets.QApplication([])`
    - `app.setApplicationName("PingOne User Manager")`
    - `app.setApplicationDisplayName("PingOne User Manager")`
- **Notes**: On macOS this updates the menu-bar app title for script runs. Packaged app bundles should still define bundle metadata (`CFBundleName` / `CFBundleDisplayName`) for full consistency.

- **Date**: 2026-04-14
- **Files changed**: ui/main_window.py
- **Platforms affected**: macOS, Windows, Linux
- **Description**: Restored a dedicated Preferences entry that opens a Settings window, and kept Configuration Help only in the Help menu.
  - Old:
    - Configuration Help had been assigned the application-preferences shortcut/path.
    - Preference actions were exposed directly in a Preferences menu.
  - New:
    - `Preferences...` opens the dedicated settings dialog.
    - `Configuration Help` remains in the Help menu only.
    - Runtime preference controls live in the settings dialog instead of a separate Preferences menu.
- **Notes**: On macOS, `Preferences...` should use the application menu role. Other platforms will show the same dialog from the File menu unless later moved into a platform-specific menu layout.

- **Date**: 2026-06-11
- **Files changed**: INSTALL.md, README.md
- **Platforms affected**: macOS, Windows, Linux
- **Description**: Documented JDBC driver filesystem layout, vendor jar filenames, vendor download URLs, and local runtime setup details for JDBC database connectivity.
  - Old:
    - JDBC support was documented at a high level with vendor URLs only.
  - New:
    - Recommended repo layout:
      - `drivers/mssql/mssql-jdbc-13.4.0.jre11.jar`
      - `drivers/mysql/mysql-connector-j-9.0.0.jar`
      - `drivers/oracle/ojdbc11.jar`
    - Added macOS `JAVA_HOME` shell configuration example.
    - Added local verification commands for Java, JPype, and JDBC jar loading.
- **Notes**: The `JAVA_HOME` example is macOS/Homebrew-specific. Windows and Linux packaging or setup guides may need platform-native equivalents if local JVM discovery differs there.

- **Date**: 2026-12-10
- **Files changed**: `api/ldap_groups.py`, `tests/test_group_transfer.py`, `ui/main_window.py`, `README.md`, `Docs/pastissues.md`
- **Platforms affected**: macOS, Windows, Linux
- **Description**: Corrected Active Directory referral handling during LDAP group searches.
  - Old:
    - `if result["result"] != 0 or any(item["type"] == "searchResRef" for item in conn.response):`
    - Successful domain-root searches failed when AD also returned DNS or configuration referrals.
  - New:
    - `if result["result"] != 0:`
    - Successful referrals are excluded from returned entries without treating the requested naming context as incomplete.
    - Nonzero LDAP results and repeated paging cookies remain errors.
    - Help and README explain that OU-specific base DNs narrow results and are not required to avoid referrals.
- **Notes**: The search logic is platform-independent and should remain identical on all desktop targets. Verified against the authorized AD test server through the application export path; all 64 domain groups returned without writes.

- **Date**: 2026-12-10
- **Files changed**: `ui/group_transfer.py`, `ui/ldap_browser.py`, `ui/main_window.py`, `tests/test_ldap_browser.py`, `README.md`, `Docs/DN_BROWSER_SUBTREE_SCOPE.md`, `Docs/pastissues.md`
- **Platforms affected**: macOS, Windows, Linux
- **Description**: Restored incremental graphical LDAP DN selection.
  - Old:
    - Group mapping used `search_scope=SUBTREE` synchronously, flattening all descendants below one node.
    - Both browsers auto-expanded the domain root before connecting `itemExpanded`, leaving its `Loading...` placeholder stranded.
    - `ui/ldap_browser.py` imported nonexistent ldap3 `ONELEVEL` and suppressed expansion errors in the UI.
  - New:
    - Both browsers use ldap3 `LEVEL` to load immediate children when a node expands.
    - Root auto-expansion is connected after the loader signals are registered.
    - Failures appear below the tree and leave a collapse/re-expand retry node.
- **Notes**: No platform-specific APIs changed. Mirror the ldap3 constant, Qt signal order, and one-level query behavior on other desktop targets.

- **Date**: 2026-12-10
- **Files changed**: `ui/group_transfer.py`, `ui/main_window.py`, `tests/test_group_transfer.py`, `README.md`
- **Platforms affected**: macOS, Windows, Linux
- **Description**: Added in-dialog guidance for group CSV multi-value cells and unscoped group imports.
  - Both CSV import paths explain that member cells use JSON lists in application exports, so the delimiter should normally be blank; third-party delimited cells use a non-comma delimiter and backslash escaping.
  - The fallback PingOne population selector preselects `Environment-wide (no population)` for the current PingOne environment and identifies population assignment—not access permissions—as the purpose. It explains membership, nesting compatibility, scope preservation, and the ability to change population later in PingOne.
- **Notes**: Keep input controls, option order/default index, and guidance consistent across desktop platforms. The scope flow and semantic validation are unchanged.

- **Date**: 2026-12-10
- **Files changed**: `api/group_transfer.py`, `ui/group_transfer.py`, `ui/main_window.py`, `tests/test_group_transfer.py`, `tests/test_group_hierarchy.py`, `README.md`, `Docs/DEVELOPMENT_SPEC.md`, `Docs/CHANGELOG.md`, `Docs/pastissues.md`
- **Platforms affected**: macOS, Windows, Linux
- **Description**: Added source-independent hierarchy planning and explicit population-to-review progress for group imports.
  - `normalized_hierarchy()` produces parent-first ordering and depths for CSV keys, LDAP DNs, PingOne IDs, or typed references. `ImportPlan` stores resolved groups/nesting and depth metadata and provides hierarchy/population review lines.
  - Preflight reports inventory, population, hierarchy, and membership phases. Execution creates all shells parent-first, links hierarchy, then writes direct members, with stage feedback and read-back verification.
  - Validation/API failures use a read-only Import Review and write a trace to `connection_errors.log`; invalid plans expose no creation action.
- **Notes**: Preserve Python/Qt worker threading, source-key → PingOne-ID mapping, the `(child, parent)` tuple direction, the existing `/memberOfGroups` API direction, and population compatibility checks. Population selection, review decisions, cancellation points, and sanitized group API method/path/status calls are logged without credentials, authorization headers, or bodies. Preserve `source_groups` separately from the `QListWidget` named `groups`; calling widget `.items()` previously raised an uncaught `TypeError` immediately after population selection. Mocked writes and a read-only mattp review were verified; no live writes were permitted or executed.
