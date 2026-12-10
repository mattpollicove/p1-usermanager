"""Dialogs and background tasks for the separate group migration workflow."""

import asyncio
import csv
import logging
import traceback

import httpx
from PySide6 import QtCore, QtGui, QtWidgets

from api.client import PingOneClient, write_connection_log
from api.group_transfer import (
    apply_import,
    export_pingone,
    export_pingone_members,
    preflight,
    read_csv,
    write_csv,
    write_members_csv,
)
from api.pingone_groups import PingOneGroups
from ui.background import background
from ui.dialogs import GroupCsvMappingDialog

logger = logging.getLogger(__name__)


def review(window, title, heading, lines, action=None):
    dialog = QtWidgets.QDialog(window)
    dialog.setWindowTitle(title)
    dialog.resize(780, 480)
    layout = QtWidgets.QVBoxLayout(dialog)
    label = QtWidgets.QLabel(heading)
    label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    layout.addWidget(label)
    text = QtWidgets.QPlainTextEdit("\n".join(lines))
    text.setReadOnly(True)
    layout.addWidget(text)
    buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Close)
    buttons.rejected.connect(dialog.reject)
    if action:
        button = buttons.addButton(action, QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
        button.setAutoDefault(False)
        buttons.button(QtWidgets.QDialogButtonBox.StandardButton.Close).setDefault(True)
        buttons.accepted.connect(dialog.accept)
    layout.addWidget(buttons)
    write_connection_log(f"{title}: showing review; action={action or 'read-only/close'}")
    accepted = dialog.exec() == QtWidgets.QDialog.DialogCode.Accepted
    write_connection_log(f"{title}: review {'confirmed' if accepted else 'cancelled'}; action={action or 'none'}")
    return accepted


def _select_multi_value_delimiter(window, title):
    """Ask how multiple usernames are represented in a mapped members column."""
    return QtWidgets.QInputDialog.getText(
        window,
        title,
        "How are multiple usernames stored in each 'members' cell?\n"
        "Blank (recommended): JSON lists used by application exports, "
        "such as [\"alice\",\"bob\"].\n"
        "Enter ; for cells such as alice;bob. Do not use a comma—the "
        "CSV column separator.\n"
        "Use a backslash to escape a literal delimiter, such as alice\\;smith;bob.",
    )


def _select_group_scope(window, title, populations):
    """Choose the fallback scope for groups without an explicit source scope."""
    choices = {"Choose population assignment...": "", "Environment-wide (no population)": "environment"}
    choices.update({f"{name} [{key}]": key for key, name in sorted(populations.items())})
    choice, ok = QtWidgets.QInputDialog.getItem(
        window,
        title,
        "Default PingOne population assignment for source groups without one:\n"
        "Environment-wide (no population) is preselected for the current PingOne environment; "
        "this is recommended for LDAP imports.\n"
        "Choose a named PingOne population only for population-specific groups.\n"
        "Users must belong to that population and nested groups must have compatible populations.\n"
        "This is population assignment, not access permissions. Population can be changed later "
        "in PingOne if needed.\n"
        "Explicit source scopes are preserved; conflicting existing groups are not modified.",
        list(choices),
        current=1,
        editable=False,
    )
    write_connection_log(f"Population selector returned ok={ok}; choice={choice or '<empty>'}")
    if not ok:
        return None
    scope = choices[choice]
    if not scope:
        raise ValueError("Choose an explicit environment or population scope.")
    return scope


def replacement_selection(window, data, available_groups=None):
    source_groups = data.groups if available_groups is None else available_groups
    if not source_groups:
        return frozenset()
    write_connection_log(f"Replacement selection: creating dialog for {len(source_groups)} source groups")
    dialog = QtWidgets.QDialog(window)
    write_connection_log("Replacement selection: dialog constructed")
    dialog.setWindowTitle("Optional: Replace Direct Memberships")
    layout = QtWidgets.QVBoxLayout(dialog)
    hint = QtWidgets.QLabel(
        "Leave all groups unchecked for an additive import. For checked existing groups, "
        "the source is the complete list of direct users. A checked group with no source "
        "members removes all its direct users. Nesting and inherited memberships are not replaced."
    )
    hint.setWordWrap(True)
    layout.addWidget(hint)
    groups = QtWidgets.QListWidget()
    for key, group in sorted(source_groups.items()):
        if isinstance(group, dict):
            name = group.get("name", key)
            scope = (group.get("population") or {}).get("id") or "environment"
        else:
            name = group.name
            scope = group.scope or "selected scope"
        item = QtWidgets.QListWidgetItem(f"{name} [{scope}; {key}]")
        item.setData(QtCore.Qt.ItemDataRole.UserRole, key)
        item.setCheckState(QtCore.Qt.CheckState.Unchecked)
        groups.addItem(item)
    layout.addWidget(groups)
    buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok
                                        | QtWidgets.QDialogButtonBox.StandardButton.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    write_connection_log("Replacement selection: entering dialog event loop")
    result = dialog.exec()
    write_connection_log(f"Replacement selection: dialog returned {result}")
    if result != QtWidgets.QDialog.DialogCode.Accepted:
        return None
    return frozenset(groups.item(i).data(QtCore.Qt.ItemDataRole.UserRole)
                     for i in range(groups.count())
                     if groups.item(i).checkState() == QtCore.Qt.CheckState.Checked)


def _get_domain_partition(contexts):
    """Extract the domain partition (root domain DN) from list of naming contexts.
    
    Domain partition is typically the first context starting with 'dc=' that is not
    a configuration or schema partition.
    
    Args:
        contexts: List of DN strings from LDAP root DSE
        
    Returns:
        Domain partition DN, or None if not found
    """
    for context in contexts:
        context_lower = context.lower()
        # Skip configuration and schema partitions
        if 'cn=configuration' in context_lower or 'cn=schema' in context_lower:
            continue
        # Domain partition starts with dc=
        if context_lower.startswith('dc='):
            return context
    
    # Fallback: return first dc= context even if config/schema
    for context in contexts:
        if context.lower().startswith('dc='):
            return context
    
    return None


def _extract_rdn(dn):
    """Extract the RDN (first component) from a DN string.
    
    For example, 'cn=Users,dc=example,dc=net' returns 'Users'.
    
    Args:
        dn: Distinguished Name string
        
    Returns:
        RDN value, or empty string if not found
    """
    if not dn:
        return ''
    
    # Find first '=' to get the first component value
    parts = dn.split(',')
    if not parts:
        return ''
    
    first_part = parts[0].strip()
    if '=' not in first_part:
        return ''
    
    # Return value after '='
    return first_part.split('=', 1)[1].strip()


def _extract_ou_names(dn):
    """Extract all OU values from a DN.
    
    For example, 'cn=Users,ou=Groups,ou=Company,dc=example,dc=net' returns ['Groups', 'Company'].
    
    Args:
        dn: Distinguished Name string
        
    Returns:
        List of OU values
    """
    if not dn:
        return []
    
    ous = []
    for part in dn.split(','):
        part = part.strip()
        if part.lower().startswith('ou='):
            value = part.split('=', 1)[1].strip()
            ous.append(value)
    
    return ous


def _match_search_term(dn, search_term):
    """Check if DN matches search term with RDN prioritization.
    
    Returns priority score: 0 = no match, 1 = OU match, 2 = RDN match
    
    Args:
        dn: Distinguished Name string
        search_term: Search string (case-insensitive)
        
    Returns:
        Tuple of (match_score, matched_text) or (0, '') if no match
    """
    if not search_term:
        return 2, _extract_rdn(dn)  # Return RDN by default if no search
    
    search_lower = search_term.lower()
    
    # Check RDN (highest priority)
    rdn = _extract_rdn(dn)
    if search_lower in rdn.lower():
        return 2, rdn
    
    # Check OUs (second priority)
    ous = _extract_ou_names(dn)
    for ou in ous:
        if search_lower in ou.lower():
            return 1, ou
    
    # No match
    return 0, ''



def _browse_ldap_dn(parent, config, title="Select DN"):
    """Browse and select an LDAP DN from the directory tree with optional OU filtering."""
    from api import ldap_utils
    from ldap3 import LEVEL, BASE
    
    dialog = QtWidgets.QDialog(parent)
    dialog.setWindowTitle(title)
    dialog.resize(600, 450)
    layout = QtWidgets.QVBoxLayout(dialog)
    
    # Filter options
    filter_layout = QtWidgets.QHBoxLayout()
    ou_only_cb = QtWidgets.QCheckBox("Show only Organizational Units")
    ou_only_cb.setChecked(True)
    filter_layout.addWidget(ou_only_cb)
    filter_layout.addStretch()
    layout.addLayout(filter_layout)
    
    # Search field for progressive entry filtering
    search_layout = QtWidgets.QHBoxLayout()
    search_input = QtWidgets.QLineEdit()
    search_input.setPlaceholderText("Type to search (RDN, then OUs)...")
    search_input.setMaximumHeight(32)
    search_clear_btn = QtWidgets.QPushButton("Clear")
    search_clear_btn.setMaximumWidth(60)
    search_layout.addWidget(search_input, 1)
    search_layout.addWidget(search_clear_btn)
    layout.addLayout(search_layout)
    
    # Try to fetch available DNs from the LDAP server
    tree = QtWidgets.QTreeWidget()
    tree.setHeaderLabel("Directory Structure")
    tree.setAnimated(True)
    layout.addWidget(tree)
    
    info_label = QtWidgets.QLabel("Loading directory structure...")
    info_label.setStyleSheet("color: gray; font-size: 11px;")
    layout.addWidget(info_label)
    
    domain_partition = None  # Will be set after fetching contexts
    
    try:
        with ldap_utils._connect(
            config.get('host', ''),
            int(config.get('port') or 389),
            bool(config.get('use_ssl', False)),
            config.get('bind_dn', ''),
            config.get('password', ''),
            bool(config.get('start_tls', False)),
            certificate=config.get('certificate'),
            skip_cert_validation=config.get('skip_cert_validation', False),
        ) as conn:
            # Get root DSE to find available naming contexts
            # Use None for attributes to get all available, then filter
            conn.search("", "(objectClass=*)", search_scope=BASE, attributes=['*', '+'])
            if conn.entries:
                root_attrs = conn.entries[0].entry_attributes_as_dict
                # Try multiple attribute names for naming contexts
                contexts = (
                    root_attrs.get('namingContexts') or 
                    root_attrs.get('defaultNamingContext') or 
                    []
                )
                if not isinstance(contexts, list):
                    contexts = [contexts] if contexts else []
            else:
                contexts = [config.get('base_dn', '')] if config.get('base_dn') else []
            
            # Filter out empty strings
            contexts = [c for c in contexts if c]
            
            if not contexts:
                info_label.setText("Could not discover directory suffixes. Using configured base DN.")
                if config.get('base_dn'):
                    contexts = [config.get('base_dn')]
            
            # Identify the domain partition for defaulting
            domain_partition = _get_domain_partition(contexts)
            
            # Create tree items for each naming context
            domain_partition_item = None
            for context in contexts:
                item = QtWidgets.QTreeWidgetItem(tree, [str(context)])
                item.setData(0, QtCore.Qt.ItemDataRole.UserRole, str(context))
                # Mark domain partition item
                if context == domain_partition:
                    domain_partition_item = item
                # Add a placeholder child so the item appears expandable
                QtWidgets.QTreeWidgetItem(item, ["Loading..."])
            
            if contexts:
                if domain_partition:
                    info_label.setText(f"Domain partition: {domain_partition}. Expand to browse.")
                else:
                    info_label.setText(f"Found {len(contexts)} directory suffix(es). Click to expand and browse.")
            

        def expand_item(item):
            """Load child entries when a tree item is expanded."""
            dn = item.data(0, QtCore.Qt.ItemDataRole.UserRole)
            if not dn:
                return
            
            # Clear placeholder
            item.takeChildren()
            
            try:
                with ldap_utils._connect(
                    config.get('host', ''),
                    int(config.get('port') or 389),
                    bool(config.get('use_ssl', False)),
                    config.get('bind_dn', ''),
                    config.get('password', ''),
                    bool(config.get('start_tls', False)),
                    certificate=config.get('certificate'),
                    skip_cert_validation=config.get('skip_cert_validation', False),
                ) as conn:
                    # Determine search filter based on checkbox
                    if ou_only_cb.isChecked():
                        # Only show Organizational Units
                        search_filter = "(objectClass=organizationalUnit)"
                    else:
                        # Show all objects
                        search_filter = "(|(objectClass=*))"
                    
                    # Load one level at a time; a full subtree search can block
                    # the UI on large directories and does not build a hierarchy.
                    conn.search(dn, search_filter, search_scope=LEVEL,
                               attributes=['name', 'cn', 'objectClass'], size_limit=1000)
                    children = sorted(conn.entries, key=lambda e: str(e.entry_dn))
                    for entry in children:
                        child_item = QtWidgets.QTreeWidgetItem(item, [str(entry.entry_dn)])
                        child_item.setData(0, QtCore.Qt.ItemDataRole.UserRole, str(entry.entry_dn))
                        # Add placeholder if this might have children
                        QtWidgets.QTreeWidgetItem(child_item, ["Loading..."])
            except Exception as e:
                # Check if this is an SSL certificate error
                error_str = str(e)
                if 'certificate' in error_str.lower() or 'ssl' in error_str.lower():
                    # Try to handle certificate error
                    host = config.get('host', '')
                    port = int(config.get('port') or 389)
                    if hasattr(parent, 'handle_ldap_certificate_error'):
                        should_retry, cert_path = parent.handle_ldap_certificate_error(
                            host, port, error_str, config
                        )
                        if should_retry:
                            # Retry the expansion
                            expand_item(item)
                        return
                logger.debug(f"Error expanding LDAP tree item: {e}")
                info_label.setText(f"Could not expand {dn}: {e}")
                QtWidgets.QTreeWidgetItem(item, ["Could not load; collapse and expand to retry."])
        
        def on_filter_changed():
            """Refresh tree when filter checkbox is toggled."""
            # Collapse and re-expand to refresh with new filter
            for i in range(tree.topLevelItemCount()):
                top_item = tree.topLevelItem(i)
                tree.collapseItem(top_item)
                # Clear children to force reload on next expand
                top_item.takeChildren()
                QtWidgets.QTreeWidgetItem(top_item, ["Loading..."])
        
        def _get_all_tree_items():
            """Recursively get all items in the tree."""
            items = []
            for i in range(tree.topLevelItemCount()):
                top_item = tree.topLevelItem(i)
                items.append(top_item)
                stack = [top_item]
                while stack:
                    current = stack.pop()
                    for j in range(current.childCount()):
                        child = current.child(j)
                        items.append(child)
                        stack.append(child)
            return items
        
        def _reset_tree_visibility():
            """Show all items and remove highlighting."""
            for item in _get_all_tree_items():
                item.setHidden(False)
                # Reset highlighting
                font = item.font(0)
                font.setBold(False)
                item.setFont(0, font)
                item.setBackground(0, QtGui.QBrush())
        
        def on_search_changed(text):
            """Handle progressive search input."""
            search_term = text.strip()
            
            if not search_term:
                # Clear search - show all items
                _reset_tree_visibility()
                search_input.setStyleSheet("")
                return
            
            # Collect all items with their search scores
            all_items = _get_all_tree_items()
            matches = []
            
            for item in all_items:
                dn = item.data(0, QtCore.Qt.ItemDataRole.UserRole)
                if not dn:
                    continue
                
                score, matched_text = _match_search_term(dn, search_term)
                if score > 0:
                    matches.append((score, matched_text, item, dn))
            
            # Hide non-matching items
            matched_items = set()
            for score, matched_text, item, dn in matches:
                matched_items.add(item)
                # Highlight matching item
                font = item.font(0)
                font.setBold(True)
                item.setFont(0, font)
                item.setBackground(0, QtGui.QBrush(QtGui.QColor("#ffffcc")))
                
                # Auto-expand parents of matching items
                parent = item.parent()
                while parent:
                    matched_items.add(parent)
                    tree.expandItem(parent)
                    parent = parent.parent()
            
            # Hide non-matched items (but show parents of matches)
            for item in all_items:
                is_ancestor_of_match = any(
                    _is_ancestor(item, m) for m in matched_items
                )
                item.setHidden(not (item in matched_items or is_ancestor_of_match))
            
            # Visual feedback: change search field color if matches found
            if matches:
                search_input.setStyleSheet("background-color: #e6f3ff;")
            else:
                search_input.setStyleSheet("background-color: #ffe6e6;")
        
        def _is_ancestor(ancestor, item):
            """Check if ancestor is a parent of item."""
            current = item.parent()
            while current:
                if current == ancestor:
                    return True
                current = current.parent()
            return False
        
        def on_search_key_press(event):
            """Handle Enter/Escape keys in search field."""
            if event.key() == QtCore.Qt.Key.Key_Return or event.key() == QtCore.Qt.Key.Key_Enter:
                # Find first visible match and select it
                for item in _get_all_tree_items():
                    if not item.isHidden():
                        font = item.font(0)
                        if font.bold():  # It's a match
                            tree.setCurrentItem(item)
                            return
                event.accept()
            elif event.key() == QtCore.Qt.Key.Key_Escape:
                # Clear search
                search_input.clear()
                _reset_tree_visibility()
                tree.setFocus()
                event.accept()
            else:
                # For all other keys (including regular typing), use the base class implementation
                QtWidgets.QLineEdit.keyPressEvent(search_input, event)
        
        # Connect search handlers
        search_input.textChanged.connect(on_search_changed)
        search_input.keyPressEvent = on_search_key_press
        search_clear_btn.clicked.connect(search_input.clear)
        
        ou_only_cb.stateChanged.connect(on_filter_changed)
        tree.itemExpanded.connect(expand_item)

        
        # Add enforcement: prevent selecting items outside domain partition
        def on_selection_changed():
            """Enforce domain partition scope - only allow selection within domain partition."""
            if not domain_partition:
                return
            
            selected = tree.currentItem()
            if not selected:
                return
            
            selected_dn = selected.data(0, QtCore.Qt.ItemDataRole.UserRole)
            # Check if selected DN is a top-level item that's not the domain partition
            if selected.parent() is None:  # Top-level item
                if selected_dn != domain_partition:
                    # Prevent selection of non-domain partitions
                    tree.setCurrentItem(None)
                    QtWidgets.QMessageBox.warning(
                        dialog,
                        "Invalid Selection",
                        f"Selection is restricted to the domain partition: {domain_partition}"
                    )
        
        def on_item_expanded(item):
            """Prevent expanding items outside domain partition."""
            if not domain_partition:
                return
            
            item_dn = item.data(0, QtCore.Qt.ItemDataRole.UserRole)
            # Only allow expanding the domain partition at top level
            if item.parent() is None and item_dn != domain_partition:
                tree.collapseItem(item)
        
        tree.itemSelectionChanged.connect(on_selection_changed)
        tree.itemExpanded.connect(on_item_expanded)

        # Auto-expand only after itemExpanded is connected, or the initial
        # placeholder never invokes the loader.
        if domain_partition_item:
            tree.expandItem(domain_partition_item)
            tree.setCurrentItem(domain_partition_item)

    except Exception as e:
        error_str = str(e)
        # Check if this is an SSL certificate error
        if 'certificate' in error_str.lower() or 'ssl' in error_str.lower():
            # Try to handle certificate error
            host = config.get('host', '')
            port = int(config.get('port') or 389)
            if hasattr(parent, 'handle_ldap_certificate_error'):
                should_retry, cert_path = parent.handle_ldap_certificate_error(
                    host, port, error_str, config
                )
                if should_retry:
                    # Close this dialog and re-open it with the new certificate
                    dialog.close()
                    # Re-invoke the browse dialog
                    return _browse_ldap_dn(parent, config, title)
        
        # For other errors, show error message
        info_label.setText(f"Error loading directory: {e}")
    
    # Buttons
    buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok
                                        | QtWidgets.QDialogButtonBox.StandardButton.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    
    if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
        return None
    
    selected = tree.currentItem()
    if selected:
        return selected.data(0, QtCore.Qt.ItemDataRole.UserRole)
    return None


def ldap_mapping(
    window,
    config,
    importing,
    profiles,
    mapping_class,
    *,
    group_base_default=None,
    user_base_default=None,
    direct_only=False,
    group_names_only=False,
):
    dialog = QtWidgets.QDialog(window)
    dialog.setWindowTitle("LDAP Group Mapping")
    dialog.resize(700, 650)
    
    main_layout = QtWidgets.QVBoxLayout(dialog)
    
    # Schema selection
    schema_layout = QtWidgets.QHBoxLayout()
    schema_label = QtWidgets.QLabel("LDAP schema:")
    mode = QtWidgets.QComboBox()
    mode.addItems([
        label for label, (_, attr) in profiles.items()
        if (importing or attr != "memberOf") and (not direct_only or attr != "memberOf")
        and (not group_names_only or attr != "memberOf")
    ])
    schema_layout.addWidget(schema_label)
    schema_layout.addWidget(mode)
    schema_layout.addStretch()
    main_layout.addLayout(schema_layout)
    
    # Scroll area for form
    scroll = QtWidgets.QScrollArea()
    scroll.setWidgetResizable(True)
    scroll_widget = QtWidgets.QWidget()
    form = QtWidgets.QFormLayout(scroll_widget)
    scroll.setWidget(scroll_widget)
    main_layout.addWidget(scroll)
    
    # Group base DN with browse button
    group_base_layout = QtWidgets.QHBoxLayout()
    group_base = QtWidgets.QLineEdit(group_base_default or config.get("base_dn", ""))
    group_base.setMinimumWidth(400)
    group_base_btn = QtWidgets.QPushButton("Browse...")
    group_base_btn.setMaximumWidth(100)
    group_base_layout.addWidget(group_base)
    group_base_layout.addWidget(group_base_btn)
    form.addRow("Group base DN", group_base_layout)

    group_dn_preview = QtWidgets.QLabel()
    group_dn_preview.setTextFormat(QtCore.Qt.TextFormat.PlainText)
    group_dn_preview.setWordWrap(True)

    def update_group_dn_preview(value=None):
        base = (value if value is not None else group_base.text()).strip()
        group_dn_preview.setText(
            f"cn=<GroupName>,{base}" if base else "Enter a group base DN to preview the target DN."
        )

    group_base.textChanged.connect(update_group_dn_preview)
    update_group_dn_preview()
    if not group_names_only:
        form.addRow("New group DN preview", group_dn_preview)
    
    # User base DN with browse button
    user_base_layout = QtWidgets.QHBoxLayout()
    user_base = QtWidgets.QLineEdit(user_base_default or config.get("base_dn", ""))
    user_base.setMinimumWidth(400)
    user_base_btn = QtWidgets.QPushButton("Browse...")
    user_base_btn.setMaximumWidth(100)
    user_base_layout.addWidget(user_base)
    user_base_layout.addWidget(user_base_btn)
    if not group_names_only:
        form.addRow("User base DN", user_base_layout)
    
    # Group class
    group_class = QtWidgets.QLineEdit()
    form.addRow("Group object class", group_class)
    
    # Additional group filter (single line is OK for this one)
    group_filter = QtWidgets.QLineEdit()
    form.addRow("Additional group filter", group_filter)
    
    # Username attribute
    username = QtWidgets.QLineEdit()
    if not group_names_only:
        form.addRow("User's username attribute", username)
    
    # User filter (multi-line)
    user_filter = QtWidgets.QPlainTextEdit()
    user_filter.setMaximumHeight(80)
    user_filter.setPlaceholderText("e.g., (&(objectClass=user)(!(objectClass=computer)))")
    if not group_names_only:
        form.addRow("User filter", user_filter)
    
    # Optional: gidNumber for POSIX
    gid = QtWidgets.QSpinBox()
    gid.setRange(0, 2**31 - 1)
    gid.setSpecialValueText("Not assigned")
    if not importing:
        form.addRow("Starting gidNumber for new POSIX groups", gid)
    
    def select(label):
        object_class, attr = profiles[label]
        group_class.setText(object_class or "group")
        group_class.setReadOnly(bool(object_class))
        ad = object_class == "group" or attr == "memberOf"
        username.setText("sAMAccountName" if ad else "uid")
        user_filter.setPlainText("(&(objectClass=user)(!(objectClass=computer)))" if ad else "(objectClass=person)")
        gid.setEnabled(attr == "memberUid")
    
    def browse_group():
        dn = _browse_ldap_dn(dialog, config, "Select Group Search Base DN")
        if dn:
            group_base.setText(dn)
    
    def browse_user():
        dn = _browse_ldap_dn(dialog, config, "Select User Search Base DN")
        if dn:
            user_base.setText(dn)
    
    group_base_btn.clicked.connect(browse_group)
    user_base_btn.clicked.connect(browse_user)
    mode.currentTextChanged.connect(select)
    select(mode.currentText())
    
    # Buttons
    buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok
                                        | QtWidgets.QDialogButtonBox.StandardButton.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    main_layout.addWidget(buttons)
    
    if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
        return None
    
    mapping = mapping_class(group_base.text(), user_base.text(), group_class.text(),
                            profiles[mode.currentText()][1], username.text(), user_filter.toPlainText(),
                            group_filter.text(), gid.value())
    if group_names_only:
        mapping.validate_groups()
    else:
        mapping.validate()
    return mapping


def run_ldap_export(window):
    """Export groups from a selected LDAP connection to the portable CSV format."""
    from api import ldap_groups

    title = "Export Groups from LDAP"
    try:
        name, connections = window._choose_ldap_connection("Select LDAP Group Directory")
        if not name:
            return
        config = dict(connections[name])
        if not confirm_ldap_transport(window, title, config):
            return

        mapping = ldap_mapping(
            window,
            config,
            True,
            ldap_groups.PROFILES,
            ldap_groups.DirectoryMapping,
            group_names_only=True,
        )
        if mapping is None:
            return

        def load(_):
            with ldap_groups.connect(config, allow_plaintext=True) as conn:
                return ldap_groups.directory_group_names(conn, mapping)

        data = background(window, title, load)
        if not data.groups:
            QtWidgets.QMessageBox.information(
                window,
                title,
                f"No LDAP groups were found under {mapping.group_base}.",
            )
            return

        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            window, title, "ldap_groups.csv", "CSV files (*.csv)"
        )
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8") as file:
            write_csv(file, data)
        QtWidgets.QMessageBox.information(
            window,
            title,
            f"Exported {len(data.groups)} groups to {path}.",
        )
    except (ValueError, KeyError, OSError, RuntimeError, ImportError, csv.Error) as exc:
        QtWidgets.QMessageBox.critical(window, title, str(exc))


def confirm_ldap_transport(window, title, config):
    from api import ldap_groups

    if ldap_groups.uses_tls(config):
        return True
    answer = QtWidgets.QMessageBox.warning(
        window,
        title,
        "This connection uses unencrypted LDAP. The bind credentials will be "
        "sent without transport encryption. Continue?",
        QtWidgets.QMessageBox.StandardButton.Yes
        | QtWidgets.QMessageBox.StandardButton.No,
        QtWidgets.QMessageBox.StandardButton.No,
    )
    return answer == QtWidgets.QMessageBox.StandardButton.Yes


def run_ldap_import(window):
    """Import typed group CSV records into a selected LDAP directory."""
    from api import ldap_groups

    title = "Import Groups to LDAP"
    try:
        name, connections = window._choose_ldap_connection("Select LDAP Group Directory")
        if not name:
            return
        config = dict(connections[name])
        if not confirm_ldap_transport(window, title, config):
            return

        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            window, title, "", "CSV files (*.csv)"
        )
        if not path:
            return
        with open(path, newline="", encoding="utf-8-sig") as file:
            reader = csv.DictReader(file, strict=True)
            headers = reader.fieldnames or []
            sample_row = next(reader, None)

        map_dialog = GroupCsvMappingDialog(
            headers,
            parent=window,
            initial_mapping=config.get("group_csv_import_mapping", {}),
            sample_row=sample_row,
        )
        map_dialog.remember_cb.setText("Remember mapping for this LDAP connection")
        if map_dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return
        column_mapping = map_dialog.get_mapping()
        delimiter = ""
        if "members" in column_mapping.values():
            delimiter, ok = _select_multi_value_delimiter(window, title)
            if not ok:
                return

        if map_dialog.remember_mapping():
            saved_config = window._read_config()
            saved_connection = saved_config.get("ldap_connections", {}).get(name)
            if not isinstance(saved_connection, dict):
                raise ValueError("The selected LDAP connection is no longer available.")
            saved_connection["group_csv_import_mapping"] = column_mapping
            window._write_config(saved_config)

        group_base_default = str(config.get("group_base_dn") or "").strip()
        if not group_base_default:
            group_base_default = ldap_groups.default_group_base(config.get("base_dn", ""))
        mapping = ldap_mapping(
            window,
            config,
            False,
            ldap_groups.PROFILES,
            ldap_groups.DirectoryMapping,
            group_base_default=group_base_default,
            user_base_default=str(config.get("user_base_dn") or config.get("base_dn") or ""),
        )
        if mapping is None:
            return

        def load(_):
            with open(path, newline="", encoding="utf-8-sig") as file:
                return read_csv(file, "members", delimiter, mapping=column_mapping)

        data = background(window, title, load)
        if not data.groups:
            raise ValueError("The selected CSV contains no group records to import.")

        def ldap_preview(_):
            with ldap_groups.connect(config, allow_plaintext=True) as conn:
                return ldap_groups.export_plan(conn, data, mapping)

        writes = background(window, title, ldap_preview)
        if not writes:
            review(window, title, "No LDAP changes are needed.", [])
            return

        created = sum(1 for write in writes if write.create)
        updated = len(writes) - created
        create_noun = "group" if created == 1 else "groups"
        update_noun = "group" if updated == 1 else "groups"
        heading = (
            f"LDAP target: {config.get('host')} / {mapping.group_base}\n"
            f"{created} {create_noun} will be created and {updated} existing "
            f"{update_noun} updated. "
            "Existing memberships will be retained; supplied descriptions and missing "
            "memberships will be added or updated."
        )
        if not review(
            window,
            title,
            heading,
            [write.describe() for write in writes],
            "Apply LDAP changes",
        ):
            return

        def ldap_write(progress):
            with ldap_groups.connect(config, allow_plaintext=True) as conn:
                current = ldap_groups.export_plan(conn, data, mapping)
                if writes != current:
                    raise ValueError(
                        "LDAP changed after preview. Run the import again to review the new plan."
                    )
                return ldap_groups.apply_export(conn, writes, mapping, progress)

        completed, error = background(window, title, ldap_write)
        completed_writes = writes[:len(completed)]
        created_count = sum(1 for write in completed_writes if write.create)
        updated_count = len(completed_writes) - created_count
        failed_count = 1 if error else 0
        created_noun = "group" if created_count == 1 else "groups"
        updated_noun = "group" if updated_count == 1 else "groups"
        failed_noun = "write" if failed_count == 1 else "writes"
        summary = (
            f"Created {created_count} {created_noun}, updated {updated_count} "
            f"{updated_noun}, failed {failed_count} {failed_noun}."
        )
        if error:
            summary += f"\n{error}"
        review(
            window,
            title,
            summary,
            [*(["Rerun to reread the target and skip changes that already succeeded.", ""]
               if error else []), *completed],
        )
    except (ValueError, KeyError, OSError, RuntimeError, ImportError, csv.Error, UnicodeError) as exc:
        QtWidgets.QMessageBox.critical(window, title, str(exc))


def _read_members_csv(window, title, path, initial_mapping, remember_label):
    with open(path, newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file, strict=True)
        headers = reader.fieldnames or []
        sample_row = next(reader, None)
    map_dialog = GroupCsvMappingDialog(
        headers,
        parent=window,
        initial_mapping=initial_mapping,
        sample_row=sample_row,
        members_only=True,
    )
    map_dialog.remember_cb.setText(remember_label)
    if map_dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
        return None, None, False
    column_mapping = map_dialog.get_mapping()
    with open(path, newline="", encoding="utf-8-sig") as file:
        data = read_csv(file, mapping=column_mapping)
    if data.groups or data.nesting:
        raise ValueError("Membership import accepts membership rows only.")
    return data, column_mapping, map_dialog.remember_mapping()


def run_pingone_members(window, importing):
    title = f"{'Import' if importing else 'Export'} Group Members {'to' if importing else 'from'} PingOne"
    try:
        env, app, secret = window.env_id.text(), window.cl_id.text(), window.cl_sec.text()
        if not (env and app and secret):
            raise ValueError("Select an authenticated PingOne profile first.")
        client = PingOneClient(env, app, secret)

        def ping(action):
            async def run():
                async with httpx.AsyncClient(timeout=30.0) as http:
                    return await action(PingOneGroups(client, http))
            return asyncio.run(run())

        if not importing:
            data = background(window, title, lambda _: ping(export_pingone_members))
            path, _ = QtWidgets.QFileDialog.getSaveFileName(
                window, title, "group_members.csv", "CSV files (*.csv)"
            )
            if not path:
                return
            with open(path, "w", newline="", encoding="utf-8") as file:
                write_members_csv(file, data.members)
            QtWidgets.QMessageBox.information(
                window,
                title,
                f"Exported {len(data.members)} direct membership rows across "
                f"{len(data.groups)} groups to {path}.",
            )
            return

        path, _ = QtWidgets.QFileDialog.getOpenFileName(window, title, "", "CSV files (*.csv)")
        if not path:
            return
        profile_name = window.profile_list.currentText() if hasattr(window, "profile_list") else ""
        config = window._read_config()
        initial_mapping = config.get(profile_name, {}).get("group_members_csv_import_mapping", {})
        data, column_mapping, remember = _read_members_csv(
            window,
            title,
            path,
            initial_mapping,
            "Remember membership mapping for this profile",
        )
        if data is None:
            return
        if remember and profile_name:
            config.setdefault(profile_name, {})["group_members_csv_import_mapping"] = column_mapping
            window._write_config(config)

        available = background(
            window,
            title,
            lambda _: ping(lambda api: api.groups()),
        )
        editable_groups = {
            group["id"]: group
            for group in available
            if not any(group.get(flag) for flag in (
                "isAdmin", "isExternal", "isProvisioned", "userFilter"
            ))
        }
        replacement = replacement_selection(window, data, editable_groups)
        if replacement is None:
            return

        plan = background(
            window,
            title,
            lambda _: ping(lambda api: preflight(api, data, replacement=replacement)),
        )
        operations = list(plan.operations())
        preview = [plan.describe(item) for item in operations]
        if not operations:
            review(window, title, f"No changes needed in PingOne environment {env}.", [])
            return
        heading = (
            f"Target PingOne environment: {env}\n"
            f"{len(plan.remove)} direct memberships will be removed. "
            "Groups are referenced by their PingOne IDs. The preview makes no changes."
        )
        if not review(
            window,
            title,
            heading,
            preview,
            "Apply including removals" if plan.remove else "Apply changes",
        ):
            return

        async def write(api, progress):
            current = await preflight(api, data, replacement=replacement)
            if current != plan:
                raise ValueError("Target changed after preview. Run the import again to review the new plan.")
            return await apply_import(api, current, progress)

        completed, error = background(
            window,
            title,
            lambda progress: ping(lambda api: write(api, progress)),
        )
        review(
            window,
            title,
            error or f"Verified {len(completed)} membership changes.",
            [*(["Rerun to reread the target and skip changes that already succeeded.", ""]
               if error else []), *completed],
        )
    except (ValueError, KeyError, OSError, RuntimeError, ImportError, csv.Error, UnicodeError) as exc:
        QtWidgets.QMessageBox.critical(window, title, str(exc))


def run_ldap_members(window, importing):
    from api import ldap_groups

    title = f"{'Import' if importing else 'Export'} Group Members {'to' if importing else 'from'} LDAP"
    try:
        name, connections = window._choose_ldap_connection("Select LDAP Group Directory")
        if not name:
            return
        config = dict(connections[name])
        if not confirm_ldap_transport(window, title, config):
            return

        mapping = ldap_mapping(
            window,
            config,
            importing,
            ldap_groups.PROFILES,
            ldap_groups.DirectoryMapping,
            direct_only=True,
        )
        if mapping is None:
            return

        if not importing:
            def load(_):
                with ldap_groups.connect(config, allow_plaintext=True) as conn:
                    groups, users = ldap_groups.directory_entries(conn, mapping, exporting=True)
                    return ldap_groups.members_from_directory(groups, users, mapping)

            data = background(window, title, load)
            path, _ = QtWidgets.QFileDialog.getSaveFileName(
                window, title, "ldap_group_members.csv", "CSV files (*.csv)"
            )
            if not path:
                return
            with open(path, "w", newline="", encoding="utf-8") as file:
                write_members_csv(file, data.members)
            QtWidgets.QMessageBox.information(
                window,
                title,
                f"Exported {len(data.members)} direct user membership rows across "
                f"{len(data.groups)} groups to {path}.",
            )
            return

        path, _ = QtWidgets.QFileDialog.getOpenFileName(window, title, "", "CSV files (*.csv)")
        if not path:
            return
        data, column_mapping, remember = _read_members_csv(
            window,
            title,
            path,
            config.get("group_members_csv_import_mapping", {}),
            "Remember membership mapping for this connection",
        )
        if data is None:
            return
        if remember:
            saved_config = window._read_config()
            saved_connection = saved_config.get("ldap_connections", {}).get(name)
            if not isinstance(saved_connection, dict):
                raise ValueError("The selected LDAP connection is no longer available.")
            saved_connection["group_members_csv_import_mapping"] = column_mapping
            window._write_config(saved_config)

        def available_groups(_):
            with ldap_groups.connect(config, allow_plaintext=True) as conn:
                groups, _ = ldap_groups.directory_entries(conn, mapping, exporting=True)
                return {
                    entry["dn"]: ldap_groups.Group(
                        entry["dn"],
                        ldap_groups.single(entry, "cn", required=True),
                    )
                    for entry in groups
                }

        targets = background(window, title, available_groups)
        replacement = replacement_selection(window, data, targets)
        if replacement is None:
            return

        def preview(_):
            with ldap_groups.connect(config, allow_plaintext=True) as conn:
                return ldap_groups.membership_import_plan(conn, data, mapping, replacement)

        writes = background(window, title, preview)
        heading = (
            f"LDAP target: {config.get('host')} / {mapping.group_base}\n"
            "Only direct user memberships are imported. "
            "Selected groups use the CSV as their complete direct-user list; "
            "nested groups and unresolved values are preserved."
        )
        if not writes:
            review(window, title, f"No LDAP membership changes are needed.\n{heading}", [])
            return
        if not review(
            window,
            title,
            heading,
            [write.describe() for write in writes],
            "Apply membership changes",
        ):
            return

        def apply(progress):
            with ldap_groups.connect(config, allow_plaintext=True) as conn:
                current = ldap_groups.membership_import_plan(conn, data, mapping, replacement)
                if writes != current:
                    raise ValueError(
                        "LDAP changed after preview. Run the import again to review the new plan."
                    )
                return ldap_groups.apply_membership_import(conn, writes, mapping, progress)

        completed, error = background(window, title, apply)
        review(
            window,
            title,
            error or f"Verified membership updates in {len(completed)} groups.",
            [*(["Rerun to reread the target and skip changes that already succeeded.", ""]
               if error else []), *completed],
        )
    except (ValueError, KeyError, OSError, RuntimeError, ImportError, csv.Error, UnicodeError) as exc:
        QtWidgets.QMessageBox.critical(window, title, str(exc))


def run_transfer(window, importing, source):
    title = f"{'Import' if importing else 'Export'} Groups ({source})"
    try:
        env, app, secret = window.env_id.text(), window.cl_id.text(), window.cl_sec.text()
        if not (env and app and secret):
            raise ValueError("Select an authenticated PingOne profile first.")
        client = PingOneClient(env, app, secret)

        def ping(action):
            async def run():
                async with httpx.AsyncClient(timeout=30.0) as http:
                    return await action(PingOneGroups(client, http))
            return asyncio.run(run())

        if source == "LDAP":
            from api import ldap_groups

            name, connections = window._choose_ldap_connection("Select LDAP Group Directory")
            if not name:
                return
            config = dict(connections[name])
            mapping = ldap_mapping(window, config, importing, ldap_groups.PROFILES,
                                   ldap_groups.DirectoryMapping)
            if mapping is None:
                return

        if importing:
            if source == "CSV":
                path, _ = QtWidgets.QFileDialog.getOpenFileName(window, title, "", "CSV files (*.csv)")
                if not path:
                    return
                with open(path, newline="", encoding="utf-8-sig") as file:
                    reader = csv.DictReader(file, strict=True)
                    headers = reader.fieldnames or []
                    sample_row = next(reader, None)
                prof_name = window.profile_list.currentText() if hasattr(window, "profile_list") else ""
                initial_mapping = {}
                try:
                    cfg = window._read_config()
                    if prof_name and prof_name in cfg:
                        initial_mapping = cfg[prof_name].get("group_csv_import_mapping", {})
                except Exception:
                    pass
                map_dialog = GroupCsvMappingDialog(
                    headers,
                    parent=window,
                    initial_mapping=initial_mapping,
                    sample_row=sample_row,
                )
                if map_dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
                    return
                mapping = map_dialog.get_mapping()
                delimiter = ""
                if "members" in mapping.values():
                    delimiter, ok = _select_multi_value_delimiter(window, title)
                    if not ok:
                        return
                if map_dialog.remember_mapping():
                    try:
                        cfg = window._read_config()
                        if prof_name:
                            cfg.setdefault(prof_name, {})["group_csv_import_mapping"] = mapping
                            window._write_config(cfg)
                    except Exception:
                        pass

                def load(_):
                    with open(path, newline="", encoding="utf-8-sig") as file:
                        return read_csv(file, "members", delimiter, mapping=mapping)
            else:
                def load(_):
                    with ldap_groups.connect(config) as conn:
                        groups, users = ldap_groups.directory_entries(conn, mapping)
                        return ldap_groups.from_directory(groups, users, mapping)
            data = background(
                window, title, load,
                status="Reading source groups and normalizing relationships...",
            )
            write_connection_log(
                f"Group source normalized: {len(data.groups)} groups, "
                f"{len(data.nesting)} nesting links, {len(data.members)} direct members"
            )
            scope = ""
            if any(not group.scope for group in data.groups.values()):
                populations = background(
                    window, title, lambda _: ping(lambda api: api.populations()),
                    status="Loading target PingOne populations...",
                )
                scope = _select_group_scope(window, title, populations)
                if scope is None:
                    write_connection_log("Group import cancelled during population selection.")
                    return
            if source == "LDAP" and mapping.membership == "memberOf":
                # Backlinks are only available for the users returned by the source search.
                replacement = frozenset()
            else:
                write_connection_log(f"Calling replacement selection for source {source}")
                replacement = replacement_selection(window, data)
                write_connection_log("Replacement selection call returned")
            if replacement is None:
                write_connection_log("Group import cancelled during replacement selection.")
                return
            write_connection_log("Group replacement selection completed; preparing Import Review.")
            logger.info("Preparing group import review after population selection")
            try:
                plan = background(
                    window, title,
                    lambda progress: ping(lambda api: preflight(
                        api, data, scope, replacement, progress=progress)),
                    status="Validating parents, children, users, and target populations...",
                )
            except (ValueError, KeyError, OSError, RuntimeError, ImportError,
                    csv.Error, UnicodeError) as exc:
                logger.exception("Could not prepare group import review")
                write_connection_log(
                    f"Group import review failed for population selection in {env}: "
                    f"{traceback.format_exc()}"
                )
                review(
                    window, f"{title} — Import Review",
                    "Import Review — Cannot Continue\n"
                    "No PingOne groups, nesting links, or memberships were changed.",
                    [
                        str(exc),
                        "Correct the source or population selection and retry.",
                        "Diagnostic details were written to connection_errors.log.",
                    ],
                )
                return
            operations = list(plan.operations())
            preview = plan.review_lines()
            logger.info(
                "Import review ready: %d groups to create, %d nesting links to add",
                len(plan.create), len(plan.nest),
            )
            if not operations:
                review(window, title, f"No changes needed in PingOne environment {env}.", [])
                return
            review_action = ("Create Groups" if plan.create
                             else "Apply hierarchy and members")
            if not review(window, title, f"Target PingOne environment: {env}\n"
                          "Groups are shown in parent-first order. Group shells will all be created "
                          "before hierarchy links and direct members are written.\n"
                          f"{len(plan.remove)} direct memberships will be removed. "
                          "The preview itself makes no changes.", preview,
                          review_action):
                return

            async def write(api, progress):
                current = await preflight(
                    api, data, scope, replacement, progress=progress,
                )
                if current != plan:
                    # The user or group inventory may have changed since preview.
                    if (current.resolved != plan.resolved or current.create != plan.create
                            or current.review_lines() != preview):
                        raise ValueError("Target changed after preview. Run the import again to review the new plan.")
                write_connection_log("Starting confirmed PingOne group creation/nesting apply pass.")
                return await apply_import(api, current, progress)

            completed, error = background(
                window, title, lambda progress: ping(lambda api: write(api, progress)),
                status="Creating groups parent-first, then linking hierarchy and members...",
            )
        else:
            data = background(window, title, lambda _: ping(export_pingone))
            if source == "CSV":
                path, _ = QtWidgets.QFileDialog.getSaveFileName(window, title, "groups.csv", "CSV files (*.csv)")
                if not path:
                    return
                with open(path, "w", newline="", encoding="utf-8") as file:
                    write_csv(file, data)
                QtWidgets.QMessageBox.information(window, title, f"Exported {len(data.groups)} groups to {path}.")
                return

            def ldap_preview(_):
                with ldap_groups.connect(config) as conn:
                    return ldap_groups.export_plan(conn, data, mapping)

            writes = background(window, title, ldap_preview)
            heading = (f"LDAP target: {config.get('host')} / {mapping.group_base}\n"
                       "Only direct memberships and explicit nesting are written. "
                       "New AD groups are global distribution groups.")
            if not writes:
                review(window, title, f"No LDAP changes needed.\n{heading}", [])
                return
            if not review(window, title, heading, [item.describe() for item in writes], "Apply LDAP changes"):
                return

            def ldap_write(progress):
                with ldap_groups.connect(config) as conn:
                    current = ldap_groups.export_plan(conn, data, mapping)
                    if writes != current:
                        raise ValueError("LDAP changed after preview. Run the export again to review the new plan.")
                    return ldap_groups.apply_export(conn, writes, mapping, progress)

            completed, error = background(window, title, ldap_write)
        if importing and not error:
            summary = (
                f"Created {len(plan.create)} groups; linked {len(plan.nest)} nesting relationships; "
                f"added {len(plan.add)} direct members; removed {len(plan.remove)} direct members. "
                "All writes were verified. Errors: 0."
            )
        else:
            summary = error or f"Verified {len(completed)} changes."
        review(window, title, summary,
               [*(["Rerun to reread the target and skip changes that already succeeded.", ""] if error else []),
                *completed])
    except Exception as exc:
        # Qt can otherwise swallow unexpected Python exceptions raised by a
        # clicked action, making the workflow appear to return without doing anything.
        logger.exception("Group transfer failed during %s", title)
        write_connection_log(f"Group transfer failed during {title}: {traceback.format_exc()}")
        QtWidgets.QMessageBox.critical(
            window, title,
            f"{title} could not continue:\n{exc}\n"
            "Diagnostic details were written to connection_errors.log.",
        )
