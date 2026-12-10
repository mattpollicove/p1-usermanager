import os
import unittest
from contextlib import nullcontext
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from ldap3 import BASE, LEVEL
from PySide6 import QtCore, QtWidgets

from ui.group_transfer import _browse_ldap_dn
from ui.ldap_browser import browse_ldap_dn


class LDAPBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def test_browsers_load_domain_root_on_initial_expansion(self):
        domain = "dc=example,dc=test"
        child = "ou=Groups,dc=example,dc=test"

        for browser, cancelled in ((_browse_ldap_dn, None), (browse_ldap_dn, "")):
            with self.subTest(browser=browser.__module__):
                root = Mock(entry_attributes_as_dict={"namingContexts": [domain]})
                conn = Mock(entries=[])

                def search(base, *_args, **_kwargs):
                    conn.entries = [root] if base == "" else [Mock(entry_dn=child)]

                conn.search.side_effect = search

                def inspect(dialog):
                    tree = dialog.findChild(QtWidgets.QTreeWidget)
                    domain_item = tree.topLevelItem(0)
                    self.assertTrue(domain_item.isExpanded())
                    self.assertEqual(domain_item.childCount(), 1)
                    self.assertEqual(domain_item.child(0).text(0), child)
                    return QtWidgets.QDialog.DialogCode.Rejected

                with patch("api.ldap_utils._connect",
                           side_effect=[nullcontext(conn), nullcontext(conn)]), \
                     patch.object(QtWidgets.QDialog, "exec", new=inspect):
                    self.assertEqual(browser(None, {"base_dn": domain}), cancelled)

                self.assertEqual(conn.search.call_count, 2)
                expansion = conn.search.call_args_list[1]
                self.assertEqual(expansion.args[0], domain)
                self.assertEqual(expansion.kwargs["search_scope"], LEVEL)
                self.assertEqual(conn.search.call_args_list[0].kwargs["search_scope"], BASE)

    def test_expansion_failure_is_visible_and_retryable(self):
        domain = "dc=example,dc=test"
        root = Mock(entry_attributes_as_dict={"namingContexts": [domain]})
        conn = Mock(entries=[root])

        def inspect(dialog):
            tree = dialog.findChild(QtWidgets.QTreeWidget)
            domain_item = tree.topLevelItem(0)
            self.assertEqual(domain_item.child(0).text(0), "Could not load; collapse and expand to retry.")
            labels = [label.text() for label in dialog.findChildren(QtWidgets.QLabel)]
            self.assertTrue(any("Could not expand" in text and "Directory unavailable" in text
                                for text in labels))
            return QtWidgets.QDialog.DialogCode.Rejected

        with patch("api.ldap_utils._connect",
                   side_effect=[nullcontext(conn), RuntimeError("Directory unavailable")]), \
             patch.object(QtWidgets.QDialog, "exec", new=inspect):
            self.assertIsNone(_browse_ldap_dn(None, {"base_dn": domain}))


if __name__ == "__main__":
    unittest.main()
