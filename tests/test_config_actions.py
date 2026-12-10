import os
import tempfile
import unittest
from unittest.mock import Mock, patch

from PySide6 import QtCore, QtGui, QtWidgets

from ui.dialogs import LDAPConnectionsManager
from ui.main_window import IS_MACOS, MainWindow
from ui.themes import ThemeManager


class ConfigurationActionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        self.previous_directory = os.getcwd()
        self.directory = tempfile.TemporaryDirectory()
        os.chdir(self.directory.name)
        self.window = MainWindow()
        self.window.setMinimumSize(320, 300)
        self.window.resize(320, 300)
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.window.close()
        self.app.processEvents()
        os.chdir(self.previous_directory)
        self.directory.cleanup()

    def test_default_test_action_is_visible_and_executable(self):
        scroll = self.window.tabs.widget(0)
        viewport = scroll.viewport()
        for control in (self.window.config_action_combo, self.window.config_action_execute_btn):
            position = control.mapTo(viewport, control.rect().topLeft())
            self.assertTrue(viewport.rect().contains(position))
            self.assertTrue(viewport.rect().contains(position + control.rect().bottomRight()))

        self.assertEqual(self.window.config_action_combo.currentText(), "Test Credentials")
        with patch.object(self.window, "test_credentials") as test_credentials:
            self.window.config_action_execute_btn.click()
            test_credentials.assert_called_once_with()

    def test_new_connection_returns_action_to_test_credentials(self):
        self.window.config_action_combo.setCurrentText("New Connection")
        self.window.config_action_execute_btn.click()
        self.assertEqual(self.window.config_action_combo.currentText(), "Test Credentials")
        with patch.object(self.window, "test_credentials") as test_credentials:
            self.window.config_action_execute_btn.click()
            test_credentials.assert_called_once_with()

    def test_ldap_connections_survive_profile_column_migration_and_manager(self):
        connection = {"host": "directory.example", "password": "test-secret"}
        cfg = {
            "profile": {"env_id": "environment"},
            "ldap_connections": {
                "directory": connection.copy(),
                "columns": self.window.default_columns.copy(),
            },
            "db_connections": {"database": {"host": "db.example"}},
            "__meta__": {"theme": "light"},
        }
        self.window._write_config(cfg)

        with patch.object(self.window, "load_selected_profile"):
            self.window.load_profiles_from_disk(skip_connect=True)
            self.window.load_profiles_from_disk(skip_connect=True)

        saved = self.window._read_config()
        self.assertEqual(saved["ldap_connections"], {"directory": connection})
        self.assertEqual(saved["db_connections"], cfg["db_connections"])
        self.assertEqual(saved["__meta__"], cfg["__meta__"])
        self.assertEqual(saved["profile"]["columns"], self.window.default_columns)
        self.assertEqual(
            [self.window.profile_list.itemText(i) for i in range(self.window.profile_list.count())],
            ["profile"],
        )

        def close_manager(dialog):
            self.assertEqual(dialog.list_widget.count(), 1)
            self.assertEqual(dialog.list_widget.item(0).text(), "directory")
            return QtWidgets.QDialog.DialogCode.Rejected

        with patch.object(LDAPConnectionsManager, "exec", new=close_manager), \
             patch.object(QtWidgets.QMessageBox, "critical") as critical:
            self.window.manage_ldap_connections()
            critical.assert_not_called()
        self.assertEqual(self.window._read_config()["ldap_connections"], {"directory": connection})

    def test_column_migration_preserves_unexpected_ldap_data(self):
        for value in (["custom"], {"host": "directory.example"}):
            with self.subTest(value=value):
                cfg = {"ldap_connections": {"columns": value}}
                self.window._migrate_profiles_columns(cfg)
                self.assertEqual(cfg["ldap_connections"]["columns"], value)

    def test_manager_reports_unexpected_ldap_data_without_modifying_it(self):
        cfg = {"ldap_connections": {"invalid": ["unexpected"]}}
        self.window._write_config(cfg)
        with patch.object(QtWidgets.QMessageBox, "critical") as critical:
            self.window.manage_ldap_connections()
        self.assertIn("Invalid saved LDAP connection data for: invalid", critical.call_args.args[2])
        self.assertEqual(self.window._read_config(), cfg)

    def test_preferences_menu_action_opens_preferences_dialog(self):
        dialog_titles = []

        def capture_dialog(dialog):
            dialog_titles.append(dialog.windowTitle())
            return QtWidgets.QDialog.DialogCode.Rejected

        with patch.object(QtWidgets.QDialog, "exec", new=capture_dialog), \
             patch.object(self.window, "_show_text_help_dialog") as show_help:
            actions = [self.window.preferences_action]
            self.assertEqual(
                self.window.preferences_action.menuRole(),
                QtGui.QAction.MenuRole.NoRole,
            )
            if IS_MACOS:
                self.assertIn(
                    self.window.preferences_action,
                    self.window.settings_menu.actions(),
                )
            for action in actions:
                action.trigger()

        self.assertEqual(dialog_titles, ["Preferences"] * len(actions))
        show_help.assert_not_called()

    def test_configuration_help_is_not_moved_to_application_menu(self):
        action = next(
            action for action in self.window.findChildren(QtGui.QAction)
            if action.text() == "Configuration Help"
        )
        self.assertEqual(action.menuRole(), QtGui.QAction.MenuRole.NoRole)
        with patch.object(self.window, "_show_text_help_dialog") as show_help:
            action.trigger()
        self.assertEqual(show_help.call_args.args[0], "Configuration Help")

    def test_selected_theme_is_persisted_and_dark_toggle_still_works(self):
        def accept_blue_theme(dialog):
            theme_combo = next(
                combo for combo in dialog.findChildren(QtWidgets.QComboBox)
                if combo.findData(ThemeManager.CLASSIC_BLUE) >= 0
            )
            self.assertEqual(theme_combo.count(), len(ThemeManager.THEME_OPTIONS))
            theme_combo.setCurrentIndex(
                theme_combo.findData(ThemeManager.CLASSIC_BLUE)
            )
            return QtWidgets.QDialog.DialogCode.Accepted

        with patch.object(QtWidgets.QDialog, "exec", new=accept_blue_theme):
            self.window.show_preferences_dialog()

        self.assertEqual(
            self.window.theme_manager.get_current_theme(), ThemeManager.CLASSIC_BLUE
        )
        self.assertFalse(self.window.dark_mode_action.isChecked())
        self.assertEqual(
            self.window._read_config()["__meta__"]["theme"], ThemeManager.CLASSIC_BLUE
        )

        self.window.dark_mode_action.setChecked(True)
        self.window.toggle_theme()
        self.assertEqual(
            self.window.theme_manager.get_current_theme(), ThemeManager.DARK
        )

    def test_theme_survives_restart_with_auto_connect_enabled(self):
        self.window.auto_connect_cb.setChecked(True)
        self.window.prompt_before_delete = False
        self.window.apply_theme(ThemeManager.CLASSIC_BLUE)
        self.window.close()

        with patch.object(MainWindow, "_show_keyring_startup_warning"), \
             patch.object(MainWindow, "_show_java_startup_warning"):
            self.window = MainWindow()

        self.assertEqual(self.window.theme_manager.get_current_theme(), ThemeManager.CLASSIC_BLUE)
        self.assertTrue(self.window.auto_connect_cb.isChecked())
        self.assertFalse(self.window.prompt_before_delete)
        meta = self.window._read_config()["__meta__"]
        self.assertEqual(meta["theme"], ThemeManager.CLASSIC_BLUE)
        self.assertFalse(meta["prompt_before_delete"])

    def test_theme_save_failure_is_reported(self):
        with patch.object(self.window, "_write_config", side_effect=OSError("disk full")), \
             patch.object(QtWidgets.QMessageBox, "critical") as critical:
            self.window.apply_theme(ThemeManager.NORD)

        self.assertIn("disk full", critical.call_args.args[2])

    def test_status_bar_empty_values_show_placeholder(self):
        for label in (
            self.window.profile_name_label,
            self.window.processing_label,
            self.window.last_tps_label,
            self.window.api_calls_label,
        ):
            label.setText("")
            self.assertEqual(label.text(), "--")
            label.setText(None)
            self.assertEqual(label.text(), "--")

    def test_status_bar_proportions_persist_and_restore(self):
        splitter = self.window.status_bar_splitter
        self.window.resize(1000, 400)
        splitter.setSizes([90, 180, 130, 210, 170, 120, 100])
        self.app.processEvents()
        initial_sizes = splitter.sizes()
        initial_total = sum(initial_sizes)
        initial = [size / initial_total for size in initial_sizes]

        self.window.resize(1200, 400)
        self.app.processEvents()
        resized_sizes = splitter.sizes()
        resized_total = sum(resized_sizes)
        resized = [size / resized_total for size in resized_sizes]
        for actual, expected in zip(resized, initial):
            self.assertAlmostEqual(actual, expected, delta=0.03)

        self.window._save_status_bar_proportions()

        saved = self.window._read_config()["__meta__"]["status_bar_proportions"]
        self.assertEqual(len(saved), splitter.count())
        self.assertAlmostEqual(sum(saved), 1.0)

        self.window.close()
        self.window = MainWindow()
        self.window.setMinimumSize(320, 300)
        self.window.resize(1200, 400)
        self.window.show()
        self.app.processEvents()

        restored_sizes = self.window.status_bar_splitter.sizes()
        total = sum(restored_sizes)
        restored = [size / total for size in restored_sizes]
        for actual, expected in zip(restored, saved):
            self.assertAlmostEqual(actual, expected, delta=0.03)

    def test_status_bar_context_menu_hides_items_and_persists_visibility(self):
        profile_widget = self.window.status_bar_items["profile"][1]
        self.assertEqual(
            profile_widget.contextMenuPolicy(),
            QtCore.Qt.ContextMenuPolicy.CustomContextMenu,
        )
        menu = self.window._create_status_bar_context_menu("profile")
        hide_action = menu.actions()[0]
        self.assertEqual(hide_action.text(), "Hide Profile")
        hide_action.trigger()
        self.app.processEvents()

        self.assertTrue(profile_widget.isHidden())
        self.assertEqual(
            self.window.status_bar_splitter.sizes()[1],
            0,
        )
        visible_count = len(self.window.status_bar_items) - 1
        self.assertEqual(
            sum(self.window.status_bar_splitter.sizes())
            + self.window.status_bar_splitter.handleWidth() * (visible_count - 1),
            self.window.status_bar_splitter.width(),
        )
        self.assertIn(
            "profile",
            self.window._read_config()["__meta__"]["hidden_status_bar_items"],
        )

        for item_key in list(self.window.status_bar_items):
            if item_key != "profile":
                self.window._hide_status_bar_item(item_key)

        visible_keys = [
            key for key in self.window.status_bar_items
            if not self.window.status_bar_items[key][1].isHidden()
        ]
        self.assertEqual(len(visible_keys), 1)
        final_item_menu = self.window._create_status_bar_context_menu(visible_keys[0])
        self.assertFalse(final_item_menu.actions()[0].isEnabled())
        self.window._hide_status_bar_item(visible_keys[0])
        self.assertFalse(self.window.status_bar_items[visible_keys[0]][1].isHidden())

        self.window.close()
        self.window = MainWindow()
        self.assertIn("profile", self.window.hidden_status_bar_item_keys)
        self.assertTrue(self.window.status_bar_items["profile"][1].isHidden())
        self.assertGreater(
            len(self.window.status_bar_items) - len(self.window.hidden_status_bar_item_keys),
            0,
        )

    def test_preferences_restore_all_hidden_status_bar_items_immediately(self):
        self.window._hide_status_bar_item("profile")
        self.assertTrue(self.window.status_bar_items["profile"][1].isHidden())

        def click_restore(dialog):
            restore_button = next(
                button for button in dialog.findChildren(QtWidgets.QPushButton)
                if button.text() == "Reveal All Hidden Status Bar Items"
            )
            self.assertTrue(restore_button.isEnabled())
            restore_button.click()
            return QtWidgets.QDialog.DialogCode.Accepted

        with patch.object(QtWidgets.QDialog, "exec", new=click_restore):
            self.window.show_preferences_dialog()

        self.assertFalse(self.window.hidden_status_bar_item_keys)
        self.assertTrue(
            all(not widget.isHidden() for _name, widget in self.window.status_bar_items.values())
        )
        self.assertEqual(
            self.window._read_config()["__meta__"]["hidden_status_bar_items"],
            [],
        )

    def test_successful_credential_test_prompts_and_remembered_yes_navigates(self):
        client = Mock(env_id="test-env", client_id="test-client", last_error="")
        client.get_token_sync.return_value = "token"

        def answer_yes(prompt):
            self.assertIn("Token obtained successfully", prompt.text())
            self.assertIn("User Management", prompt.informativeText())
            self.assertIsNotNone(prompt.checkBox())
            prompt.checkBox().setChecked(True)
            return QtWidgets.QMessageBox.StandardButton.Yes

        with patch("ui.main_window.api_client.PingOneClient", return_value=client), \
             patch.object(QtWidgets.QMessageBox, "exec", new=answer_yes), \
             patch("ui.main_window.api_client.credential_logger.info"):
            self.window.test_credentials()

        self.assertEqual(
            self.window.tabs.currentWidget(),
            self.window.user_management_tab,
        )
        self.assertEqual(
            self.window._get_connection_test_navigation_preference(),
            "always",
        )

        self.window.close()
        self.window = MainWindow()
        self.window.tabs.setCurrentIndex(0)
        with patch("ui.main_window.api_client.PingOneClient", return_value=client), \
             patch.object(
                 QtWidgets.QMessageBox,
                 "exec",
                 side_effect=AssertionError("Saved preference should skip the prompt"),
             ), \
             patch("ui.main_window.api_client.credential_logger.info"):
            self.window.test_credentials()

        self.assertEqual(
            self.window.tabs.currentWidget(),
            self.window.user_management_tab,
        )

    def test_no_answer_without_remembering_keeps_current_tab(self):
        client = Mock(env_id="test-env", client_id="test-client", last_error="")
        client.get_token_sync.return_value = "token"

        def answer_no(prompt):
            prompt.checkBox().setChecked(False)
            return QtWidgets.QMessageBox.StandardButton.No

        with patch("ui.main_window.api_client.PingOneClient", return_value=client), \
             patch.object(QtWidgets.QMessageBox, "exec", new=answer_no), \
             patch("ui.main_window.api_client.credential_logger.info"):
            self.window.test_credentials()

        self.assertEqual(self.window.tabs.currentIndex(), 0)
        self.assertEqual(
            self.window._get_connection_test_navigation_preference(),
            "ask",
        )

    def test_remembered_no_stays_on_current_tab_without_reprompting(self):
        client = Mock(env_id="test-env", client_id="test-client", last_error="")
        client.get_token_sync.return_value = "token"

        def answer_no_and_remember(prompt):
            prompt.checkBox().setChecked(True)
            return QtWidgets.QMessageBox.StandardButton.No

        with patch("ui.main_window.api_client.PingOneClient", return_value=client), \
             patch.object(QtWidgets.QMessageBox, "exec", new=answer_no_and_remember), \
             patch("ui.main_window.api_client.credential_logger.info"):
            self.window.test_credentials()

        self.assertEqual(self.window.tabs.currentIndex(), 0)
        self.assertEqual(
            self.window._get_connection_test_navigation_preference(),
            "never",
        )

        with patch("ui.main_window.api_client.PingOneClient", return_value=client), \
             patch.object(
                 QtWidgets.QMessageBox,
                 "exec",
                 side_effect=AssertionError("Saved preference should skip the prompt"),
             ), \
             patch("ui.main_window.api_client.credential_logger.info"):
            self.window.test_credentials()

        self.assertEqual(self.window.tabs.currentIndex(), 0)

    def test_failed_credential_test_keeps_existing_error_flow_without_navigation_prompt(self):
        client = Mock(
            env_id="test-env",
            client_id="test-client",
            last_error="invalid credentials",
        )
        client.get_token_sync.return_value = None

        def dismiss_error(dialog):
            self.assertEqual(dialog.text(), "Auth Failed. Check credentials.")
            self.assertIsNone(dialog.checkBox())
            return QtWidgets.QMessageBox.StandardButton.No

        with patch("ui.main_window.api_client.PingOneClient", return_value=client), \
             patch.object(QtWidgets.QMessageBox, "exec", new=dismiss_error), \
             patch("ui.main_window.api_client.credential_logger.error"):
            self.window.test_credentials()

        self.assertEqual(self.window.tabs.currentIndex(), 0)
        self.assertEqual(
            self.window._get_connection_test_navigation_preference(),
            "ask",
        )

    def test_preferences_can_view_change_and_reset_navigation_preference(self):
        self.window._save_connection_test_navigation_preference("never")

        def choose_always(dialog):
            preference_combo = dialog.findChild(
                QtWidgets.QComboBox,
                "connection_test_navigation_preference",
            )
            self.assertEqual(preference_combo.currentData(), "never")
            preference_combo.setCurrentIndex(preference_combo.findData("always"))
            return QtWidgets.QDialog.DialogCode.Accepted

        with patch.object(QtWidgets.QDialog, "exec", new=choose_always):
            self.window.show_preferences_dialog()

        self.assertEqual(
            self.window._get_connection_test_navigation_preference(),
            "always",
        )

        def reset_to_ask(dialog):
            preference_combo = dialog.findChild(
                QtWidgets.QComboBox,
                "connection_test_navigation_preference",
            )
            preference_combo.setCurrentIndex(preference_combo.findData("ask"))
            return QtWidgets.QDialog.DialogCode.Accepted

        with patch.object(QtWidgets.QDialog, "exec", new=reset_to_ask):
            self.window.show_preferences_dialog()

        self.assertEqual(
            self.window._get_connection_test_navigation_preference(),
            "ask",
        )
        self.assertNotIn(
            "credential_test_navigation",
            self.window._read_config()["__meta__"],
        )

    def test_group_transfer_menus_route_to_existing_flows(self):
        self.assertEqual(self.window.btn_import_groups.text(), "Import Groups")
        self.assertEqual(self.window.btn_export_groups.text(), "Export Groups")
        import_menu = self.window.btn_import_groups.menu()
        export_menu = self.window.btn_export_groups.menu()
        self.assertEqual(
            [action.text() for action in import_menu.actions()],
            ["CSV file to PingOne", "LDAP directory to PingOne", "CSV file to LDAP directory"],
        )
        self.assertEqual(
            [action.text() for action in export_menu.actions()],
            ["PingOne to CSV file", "PingOne to LDAP directory", "LDAP directory to CSV file"],
        )

        self.window.env_id.setText("environment")
        self.window.cl_id.setText("client")
        self.window.cl_sec.setText("secret")
        self.window._update_groups_tab_state()
        with patch.object(self.window, "_open_group_transfer") as transfer:
            for action, expected in (
                (self.window.import_groups_csv_pingone_action, (True, "CSV")),
                (self.window.import_groups_ldap_pingone_action, (True, "LDAP")),
                (self.window.export_groups_pingone_csv_action, (False, "CSV")),
                (self.window.export_groups_pingone_ldap_action, (False, "LDAP")),
            ):
                with self.subTest(route=action.text()):
                    transfer.reset_mock()
                    action.trigger()
                    transfer.assert_called_once_with(*expected)

        with patch.object(self.window, "_export_groups_from_ldap") as export_groups:
            self.window.export_groups_ldap_csv_action.trigger()
            export_groups.assert_called_once_with()
        with patch.object(self.window, "_import_groups_to_ldap") as import_groups:
            self.window.import_groups_csv_ldap_action.trigger()
            import_groups.assert_called_once_with()

    def test_group_transfer_menus_keep_ldap_only_routes_available(self):
        self.window.env_id.clear()
        self.window.cl_id.clear()
        self.window.cl_sec.clear()
        self.window._update_groups_tab_state()
        self.assertTrue(self.window.btn_import_groups.isEnabled())
        self.assertTrue(self.window.btn_export_groups.isEnabled())
        for action in (
            self.window.import_groups_csv_pingone_action,
            self.window.import_groups_ldap_pingone_action,
            self.window.export_groups_pingone_csv_action,
            self.window.export_groups_pingone_ldap_action,
        ):
            self.assertFalse(action.isEnabled(), action.text())
        self.assertTrue(self.window.import_groups_csv_ldap_action.isEnabled())
        self.assertTrue(self.window.export_groups_ldap_csv_action.isEnabled())

        self.window.env_id.setText("environment")
        self.window.cl_id.setText("client")
        self.window.cl_sec.setText("secret")
        self.window._update_groups_tab_state()
        self.assertTrue(self.window.import_groups_csv_pingone_action.isEnabled())
        self.assertTrue(self.window.import_groups_ldap_pingone_action.isEnabled())
        self.assertTrue(self.window.export_groups_pingone_csv_action.isEnabled())
        self.assertTrue(self.window.export_groups_pingone_ldap_action.isEnabled())

    def test_group_csv_template_is_available_in_groups_menu(self):
        action = next(
            action for action in self.window.findChildren(QtGui.QAction)
            if action.text() == "Download CSV Template..."
        )
        self.assertEqual(action.parent().title(), "Groups")
        with patch.object(self.window, "_save_group_csv_template") as save_template:
            action.trigger()
            save_template.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
