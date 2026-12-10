# DN Browser Incremental Search Scope

## Change Made

The group-mapping DN browser now uses ldap3 `LEVEL` search scope instead of `SUBTREE`. The shared DN browser uses the same behavior and the correct ldap3 constant (`LEVEL`, not the nonexistent `ONELEVEL`).

This replaces the earlier full-subtree design: synchronous subtree searches could block the UI on large directories, and all descendants were inserted below one node rather than assembled into a navigable hierarchy.

## Behavior

- The domain partition expands automatically after the `itemExpanded` handlers are connected.
- Each expansion queries and displays only the selected DN's immediate children.
- Expansion never queries the LDAP directory for a plain `Loading...` placeholder; placeholders have no DN data.
- `Show only Organizational Units` restricts each level to OUs; unchecking it displays all object types.
- Errors are shown below the tree, and the failed entry can be collapsed and expanded to retry.
- Searches retain the existing 1,000-entry limit per level.

## Implementation

Both `ui/group_transfer.py` and `ui/ldap_browser.py`:

1. Discover naming contexts with a root-DSE `BASE` query.
2. Create root entries with placeholder children.
3. Connect `itemExpanded` to the lazy loader before programmatic root expansion.
4. Replace the selected node's placeholder with entries returned by a `LEVEL` query.

The shared implementation is also imported by the LDAP connection configuration dialogs. Both source-file variants must preserve this behavior.

## Verification

`tests/test_ldap_browser.py` verifies for both browsers that initial domain expansion loads children with `LEVEL`, not a full-subtree query. It also verifies visible and retryable expansion failures for the group-mapping browser.
