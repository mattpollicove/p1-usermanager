import os
import unittest

from PySide6 import QtGui, QtWidgets

from ui.themes import ThemeManager


class ThemeManagerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def tearDown(self):
        self.app.setStyleSheet("")
        self.app.setPalette(self.app.style().standardPalette())

    def test_all_builtin_themes_apply(self):
        manager = ThemeManager()
        for theme_id, _ in manager.THEME_OPTIONS:
            with self.subTest(theme=theme_id):
                manager.set_theme(theme_id, self.app)
                self.assertEqual(manager.get_current_theme(), theme_id)

    def test_classic_blue_uses_white_text_on_blue_background(self):
        manager = ThemeManager()
        manager.set_theme(ThemeManager.CLASSIC_BLUE, self.app)
        palette = self.app.palette()

        self.assertEqual(
            palette.color(QtGui.QPalette.WindowText), QtGui.QColor("#ffffff")
        )
        self.assertEqual(
            palette.color(QtGui.QPalette.Text), QtGui.QColor("#ffffff")
        )
        self.assertEqual(
            palette.color(QtGui.QPalette.Window), QtGui.QColor("#00529b")
        )
        self.assertEqual(
            palette.color(QtGui.QPalette.Base), QtGui.QColor("#003f78")
        )

    def test_unknown_theme_falls_back_to_light(self):
        manager = ThemeManager()
        manager.set_theme("not-a-theme", self.app)

        self.assertEqual(manager.get_current_theme(), ThemeManager.LIGHT)
        self.assertEqual(self.app.styleSheet(), "")
