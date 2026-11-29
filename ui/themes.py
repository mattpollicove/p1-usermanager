"""Theme management for PingOne UserManager application."""

import platform
from PySide6 import QtGui, QtWidgets


def get_monospace_font_family() -> str:
    """Get the best available monospace font for the current platform.
    
    Returns the most appropriate monospace font family available on the system,
    avoiding "Monospace" which may not exist and causes Qt warnings.
    
    Returns:
        Font family name suitable for monospace text.
    """
    system = platform.system()
    
    if system == 'Darwin':  # macOS
        # Try Monaco first, then fall back to Courier New
        return "Monaco"
    elif system == 'Windows':
        # Windows: Consolas is modern, Courier New is fallback
        return "Consolas"
    else:  # Linux and others
        # Linux: DejaVu Sans Mono is widely available
        return "DejaVu Sans Mono"


class ThemeManager:
    """Manages application themes and provides color schemes."""
    
    # Theme identifiers
    LIGHT = "light"
    DARK = "dark"
    SOLARIZED_LIGHT = "solarized_light"
    SOLARIZED_DARK = "solarized_dark"
    DRACULA = "dracula"
    NORD = "nord"
    CLASSIC_BLUE = "classic_blue"

    THEME_OPTIONS = (
        (LIGHT, "Light"),
        (DARK, "Dark"),
        (SOLARIZED_LIGHT, "Solarized Light"),
        (SOLARIZED_DARK, "Solarized Dark"),
        (DRACULA, "Dracula"),
        (NORD, "Nord"),
        (CLASSIC_BLUE, "Classic Blue (white on blue)"),
    )

    _PALETTE_COLORS = {
        DARK: {
            "window": "#353535", "window_text": "#ffffff", "base": "#232323",
            "alternate": "#353535", "button": "#353535", "button_text": "#ffffff",
            "highlight": "#2a82da", "highlighted_text": "#ffffff",
            "link": "#42a5f5", "disabled": "#7f7f7f",
        },
        SOLARIZED_LIGHT: {
            "window": "#fdf6e3", "window_text": "#586e75", "base": "#eee8d5",
            "alternate": "#f5efdc", "button": "#eee8d5", "button_text": "#586e75",
            "highlight": "#268bd2", "highlighted_text": "#ffffff",
            "link": "#268bd2", "disabled": "#93a1a1",
        },
        SOLARIZED_DARK: {
            "window": "#002b36", "window_text": "#839496", "base": "#073642",
            "alternate": "#002b36", "button": "#073642", "button_text": "#93a1a1",
            "highlight": "#268bd2", "highlighted_text": "#fdf6e3",
            "link": "#2aa198", "disabled": "#586e75",
        },
        DRACULA: {
            "window": "#282a36", "window_text": "#f8f8f2", "base": "#21222c",
            "alternate": "#343746", "button": "#44475a", "button_text": "#f8f8f2",
            "highlight": "#bd93f9", "highlighted_text": "#282a36",
            "link": "#8be9fd", "disabled": "#6272a4",
        },
        NORD: {
            "window": "#2e3440", "window_text": "#eceff4", "base": "#3b4252",
            "alternate": "#434c5e", "button": "#3b4252", "button_text": "#eceff4",
            "highlight": "#88c0d0", "highlighted_text": "#2e3440",
            "link": "#81a1c1", "disabled": "#7b88a1",
        },
        CLASSIC_BLUE: {
            "window": "#00529b", "window_text": "#ffffff", "base": "#003f78",
            "alternate": "#0b5da5", "button": "#00529b", "button_text": "#ffffff",
            "highlight": "#2a82da", "highlighted_text": "#ffffff",
            "link": "#ffffff", "disabled": "#b7cde0",
        },
    }
    
    def __init__(self):
        self.current_theme = self.LIGHT
        
    def set_theme(self, theme_name: str, app: QtWidgets.QApplication):
        """Apply the specified theme to the application.
        
        Args:
            theme_name: One of the identifiers in THEME_OPTIONS.
            app: The QApplication instance
        """
        if theme_name not in dict(self.THEME_OPTIONS):
            theme_name = self.LIGHT
        self.current_theme = theme_name
        
        if theme_name == self.LIGHT:
            self._apply_light_theme(app)
        else:
            self._apply_palette_theme(theme_name, app)
    
    def get_current_theme(self) -> str:
        """Return the current theme name."""
        return self.current_theme
    
    def _apply_light_theme(self, app: QtWidgets.QApplication):
        """Apply light theme to the application."""
        # Reset to default light palette
        app.setStyleSheet("")
        app.setPalette(app.style().standardPalette())
    
    def _apply_palette_theme(self, theme_name: str, app: QtWidgets.QApplication):
        """Apply a built-in non-default color palette."""
        colors = self._PALETTE_COLORS[theme_name]
        palette = QtGui.QPalette()
        color_roles = {
            QtGui.QPalette.Window: "window",
            QtGui.QPalette.WindowText: "window_text",
            QtGui.QPalette.Base: "base",
            QtGui.QPalette.AlternateBase: "alternate",
            QtGui.QPalette.ToolTipBase: "window",
            QtGui.QPalette.ToolTipText: "window_text",
            QtGui.QPalette.Text: "window_text",
            QtGui.QPalette.Button: "button",
            QtGui.QPalette.ButtonText: "button_text",
            QtGui.QPalette.BrightText: "highlighted_text",
            QtGui.QPalette.Link: "link",
            QtGui.QPalette.Highlight: "highlight",
            QtGui.QPalette.HighlightedText: "highlighted_text",
        }
        for role, color_name in color_roles.items():
            palette.setColor(role, QtGui.QColor(colors[color_name]))

        disabled = QtGui.QColor(colors["disabled"])
        palette.setColor(QtGui.QPalette.Disabled, QtGui.QPalette.WindowText, disabled)
        palette.setColor(QtGui.QPalette.Disabled, QtGui.QPalette.Text, disabled)
        palette.setColor(QtGui.QPalette.Disabled, QtGui.QPalette.ButtonText, disabled)
        palette.setColor(QtGui.QPalette.Disabled, QtGui.QPalette.Highlight, disabled)
        palette.setColor(QtGui.QPalette.Disabled, QtGui.QPalette.HighlightedText, disabled)
        app.setPalette(palette)

        if theme_name == self.DARK:
            app.setStyleSheet("""
                QToolTip {
                    color: #ffffff;
                    background-color: #2a2a2a;
                    border: 1px solid #555555;
                }
                QMenuBar::item:selected, QMenu::item:selected {
                    background-color: #555555;
                }
                QPushButton:hover {
                    background-color: #666666;
                }
                QPushButton:pressed {
                    background-color: #444444;
                }
            """)
        else:
            app.setStyleSheet("")
    
    def get_delete_button_style(self) -> str:
        """Return the appropriate style for the delete button based on current theme."""
        if self.current_theme == self.DARK:
            # Darker red for dark mode with better contrast
            return "background-color: #8b0000; color: white; font-weight: bold;"
        else:
            # Original red for light mode
            return "background-color: #d9534f; color: white;"
