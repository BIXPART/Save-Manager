"""Tema visual do Save Manager (azul, minimalista)."""

from __future__ import annotations

BACKGROUND = "#123F86"
TRAY = "#062247"
SURFACE = "#0B3268"
SURFACE_HOVER = "#13447F"
BORDER = "#2E5FA6"
ACCENT = "#2A6FD6"
ACCENT_HOVER = "#3D82E8"
TEXT = "#FFFFFF"
TEXT_MUTED = "#B8CDEC"
SAVE = "#D32F2F"
SAVE_HOVER = "#B71C1C"
LOAD = "#2E7D32"
LOAD_HOVER = "#1B5E20"
DISABLED = "#6B7C93"


STYLESHEET = f"""
QWidget {{
    background-color: {BACKGROUND};
    color: {TEXT};
    font-family: "Segoe UI", "DejaVu Sans", sans-serif;
    font-size: 14px;
}}
QLabel {{
    background: transparent;
}}
QCheckBox {{
    background: transparent;
    color: {TEXT};
    spacing: 8px;
}}
QLabel#GameName {{
    font-size: 26px;
    font-weight: 700;
}}
QLabel#EmptyHint,
QLabel#Hint {{
    color: {TEXT_MUTED};
    font-size: 12px;
}}
QLabel#DateCaption {{
    color: {TEXT_MUTED};
    font-size: 12px;
}}
QLabel#DateValue {{
    font-size: 16px;
    font-weight: 600;
}}
QLabel#IconPreview {{
    background-color: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 10px;
}}

QWidget#TopTray {{
    background-color: {TRAY};
    border: none;
}}
QWidget#TopTray QWidget {{
    background: transparent;
}}

QToolButton#MenuButton {{
    background: transparent;
    border: none;
    border-radius: 6px;
    color: {TEXT};
    font-size: 22px;
}}
QToolButton#MenuButton:hover {{
    background-color: {SURFACE};
}}
QToolButton#GameButton {{
    background: transparent;
    border: 2px solid transparent;
    border-radius: 10px;
}}
QToolButton#GameButton:hover {{
    border-color: {ACCENT};
}}
QToolButton#GameButton[selected="true"] {{
    background-color: {SURFACE};
    border-color: #6FA8FF;
}}
QToolButton#AddButton {{
    background: transparent;
    border: 2px dashed #4C7BC4;
    border-radius: 10px;
    color: {TEXT_MUTED};
    font-size: 24px;
}}
QToolButton#AddButton:hover {{
    border-color: #6FA8FF;
    color: {TEXT};
}}
QToolButton#ImportButton {{
    background: transparent;
    border: 2px solid #4C7BC4;
    border-radius: 10px;
    color: {TEXT_MUTED};
    font-size: 20px;
}}
QToolButton#ImportButton:hover {{
    border-color: #6FA8FF;
    color: {TEXT};
}}

QPushButton {{
    background-color: {ACCENT};
    border: none;
    border-radius: 6px;
    color: {TEXT};
    padding: 6px 14px;
}}
QPushButton:hover {{
    background-color: {ACCENT_HOVER};
}}
QPushButton:pressed {{
    background-color: #1E5CB8;
}}
QPushButton#SecondaryButton {{
    background-color: transparent;
    border: 1px solid {BORDER};
    color: {TEXT_MUTED};
    padding: 4px 10px;
}}
QPushButton#SecondaryButton:hover {{
    border-color: {ACCENT_HOVER};
    color: {TEXT};
}}
QPushButton#SaveButton {{
    background-color: {SAVE};
    border-radius: 10px;
    font-size: 20px;
    font-weight: 700;
    padding: 12px 24px;
}}
QPushButton#SaveButton:hover {{
    background-color: {SAVE_HOVER};
}}
QPushButton#SaveButton:pressed {{
    background-color: #8E0000;
}}
QPushButton#LoadButton {{
    background-color: {LOAD};
    border-radius: 10px;
    font-size: 20px;
    font-weight: 700;
    padding: 12px 24px;
}}
QPushButton#LoadButton:hover {{
    background-color: {LOAD_HOVER};
}}
QPushButton#LoadButton:pressed {{
    background-color: #124A16;
}}
QPushButton#SaveButton:disabled,
QPushButton#LoadButton:disabled {{
    background-color: {DISABLED};
    color: #D8E1EC;
}}

QLineEdit,
QListWidget,
QTableWidget,
QPlainTextEdit {{
    background-color: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 6px;
    color: {TEXT};
    padding: 6px;
    selection-background-color: {ACCENT};
}}
QLineEdit:focus,
QListWidget:focus,
QTableWidget:focus,
QPlainTextEdit:focus {{
    border-color: #6FA8FF;
}}
QTableWidget {{
    gridline-color: {BORDER};
}}
QHeaderView::section {{
    background-color: {TRAY};
    border: none;
    border-right: 1px solid {BORDER};
    color: {TEXT_MUTED};
    padding: 6px;
}}
QTableCornerButton::section {{
    background-color: {TRAY};
    border: none;
}}

QTabWidget::pane {{
    background: transparent;
    border: 1px solid {BORDER};
    border-radius: 8px;
    top: -1px;
}}
QTabBar::tab {{
    background-color: {SURFACE};
    border: 1px solid {BORDER};
    border-bottom: none;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
    padding: 8px 20px;
    color: {TEXT_MUTED};
}}
QTabBar::tab:selected {{
    background-color: {ACCENT};
    color: {TEXT};
}}
QTabBar::tab:hover {{
    color: {TEXT};
}}

QGroupBox {{
    background: transparent;
    border: 1px solid {BORDER};
    border-radius: 8px;
    margin-top: 14px;
    padding: 12px 10px 10px 10px;
    font-weight: 600;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 4px;
    color: {TEXT_MUTED};
}}

QScrollArea {{
    background: transparent;
    border: none;
}}
QScrollArea > QWidget > QWidget {{
    background: transparent;
}}

QProgressBar {{
    background-color: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 5px;
}}
QProgressBar::chunk {{
    background-color: {ACCENT};
    border-radius: 4px;
}}

QMenu {{
    background-color: {SURFACE};
    border: 1px solid {BORDER};
    padding: 4px;
}}
QMenu::item {{
    padding: 6px 18px;
    border-radius: 4px;
}}
QMenu::item:selected {{
    background-color: {ACCENT};
}}

QToolTip {{
    background-color: {TRAY};
    border: 1px solid {BORDER};
    color: {TEXT};
    padding: 4px 8px;
}}
"""
