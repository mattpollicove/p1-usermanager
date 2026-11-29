import os
import tempfile
import unittest
from unittest.mock import patch

from PySide6 import QtWidgets

from ui.main_window import MainWindow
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


if __name__ == "__main__":
    unittest.main()
