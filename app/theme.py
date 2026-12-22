"""Black, white and bronze."""
from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette

BG = "#0d0d0e"
SIDE = "#141415"
CARD = "#18181a"
RAISED = "#232326"
HOVER = "#38383e"  # a button under the pointer
WARM = "#2b241c"  # the same for a button without a background
LINE = "#2c2c30"
TEXT = "#f4f4f2"
MUTED = "#a6a6a6"
FAINT = "#76767a"
BRONZE = "#b8864f"
BRONZE_HOVER = "#c9975f"
BRONZE_DOWN = "#9f7140"
GREEN = "#4fdc7a"
YELLOW = "#f0c24b"
RED = "#ef6a5a"

STYLE = f"""
* {{ color: {TEXT}; outline: none; }}
QWidget#window, QWidget#page, QWidget#wizard {{ background: {BG}; }}
QWidget#side {{ background: {SIDE}; }}
QWidget#header {{ background: {SIDE}; border-bottom: 1px solid {LINE}; }}
QWidget#menu {{ background: {SIDE}; border-radius: 14px; }}
QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
QLabel {{ background: transparent; }}
QLabel[kind="status"] {{ font-size: 40px; }}
QLabel[kind="title"] {{ font-size: 32px; }}
QLabel[kind="section"] {{ font-size: 25px; }}
QLabel[kind="number"] {{ font-size: 56px; }}
QLabel[kind="count"] {{ font-size: 24px; color: {TEXT}; }}
QLabel[kind="botname"] {{ font-size: 23px; font-weight: 600; }}
QLabel[kind="status-line"] {{ font-size: 16px; color: {MUTED}; }}
QLabel[kind="step"] {{ font-size: 15px; color: {BRONZE}; font-weight: 600; }}
QLabel[kind="arrow"] {{ font-size: 22px; color: {FAINT}; }}
QPlainTextEdit[kind="preview"] {{ background: {BG}; border: 1px solid {LINE}; font-size: 15px;
    color: {MUTED}; }}
QPushButton[kind="mark"] {{ font-size: 14px; padding: 5px 10px; border-radius: 12px;
    background: {RAISED}; color: {TEXT}; }}
QPushButton[kind="mark"]:hover {{ background: #3a3020; color: {BRONZE_HOVER}; }}
QPushButton[kind="mark"]:focus {{ border: none; padding: 5px 10px; }}
QLabel[kind="caption"] {{ font-size: 22px; }}
QLabel[kind="order"] {{ font-size: 21px; font-weight: 600; }}
QLabel[kind="strong"] {{ font-size: 18px; font-weight: 600; }}
QLabel[kind="text"] {{ font-size: 17px; }}
QLabel[kind="muted"] {{ font-size: 16px; color: {MUTED}; }}
QLabel[kind="faint"] {{ font-size: 15px; color: {FAINT}; }}
QLabel[kind="error"] {{ font-size: 16px; color: {RED}; }}
QLabel[kind="warn"] {{ font-size: 17px; color: {YELLOW}; }}
QLabel[kind="good"] {{ font-size: 16px; color: {GREEN}; }}
QLabel[kind="brand"] {{ font-size: 20px; }}
QFrame#card {{ background: {CARD}; border-radius: 12px; }}
QFrame#card[hover="true"]:hover {{ background: {RAISED}; }}
QFrame#qr {{ background: white; border-radius: 12px; }}
QPushButton {{ font-size: 18px; border-radius: 10px; padding: 11px 24px; border: none;
               background: {RAISED}; }}
QPushButton:hover {{ background: {HOVER}; }}
QPushButton:pressed {{ background: {LINE}; }}
QPushButton:focus {{ border: 2px solid {BRONZE}; padding: 9px 22px; }}
QPushButton:disabled {{ color: {FAINT}; background: {CARD}; }}
QPushButton[kind="main"] {{ background: {BRONZE}; color: #0d0d0e; font-weight: 600; }}
QPushButton[kind="main"]:hover {{ background: {BRONZE_HOVER}; }}
QPushButton[kind="main"]:pressed {{ background: {BRONZE_DOWN}; }}
QPushButton[kind="main"]:focus {{ border: 2px solid {TEXT}; }}
QPushButton[kind="main"]:disabled {{ background: #4a3b2c; color: {MUTED}; }}
QPushButton[kind="danger"] {{ background: transparent; color: {RED}; border: 1px solid {RED}; }}
QPushButton[kind="danger"]:hover {{ background: #2a1614; }}
QPushButton[kind="danger"]:focus {{ border: 2px solid {RED}; padding: 9px 22px; }}
QPushButton[kind="icon"] {{ background: transparent; padding: 8px; border-radius: 10px; }}
QPushButton[kind="icon"]:focus {{ border: none; padding: 8px; background: {RAISED}; }}
QPushButton[kind="icon"]:hover {{ background: {WARM}; }}
QPushButton[kind="big"] {{ background: {BRONZE}; color: #0d0d0e; font-weight: 600; font-size: 23px;
                           padding: 16px 36px; }}
QPushButton[kind="big"]:hover {{ background: {BRONZE_HOVER}; }}
QPushButton[kind="big"]:pressed {{ background: {BRONZE_DOWN}; }}
QPushButton[kind="big"]:focus {{ border: 2px solid {TEXT}; padding: 14px 34px; }}
QPushButton[kind="small"] {{ font-size: 16px; padding: 8px 16px; }}
QPushButton[kind="small"]:focus {{ border: 2px solid {BRONZE}; padding: 6px 14px; }}
QPushButton[kind="link"] {{ background: transparent; color: {MUTED}; font-size: 17px;
                            padding: 8px 10px; border-radius: 9px; }}
QPushButton[kind="link"]:focus {{ border: none; color: {TEXT}; padding: 8px 10px; }}
QPushButton[kind="link"]:hover {{ color: {BRONZE_HOVER}; background: {WARM}; }}
QPushButton[back="true"], QPushButton[back="true"]:focus {{ padding: 8px 12px 8px 4px; }}
QPushButton[kind="link"]:disabled {{ color: {FAINT}; background: transparent; }}
QPushButton[kind="tab"] {{ background: transparent; font-size: 17px; padding: 9px 18px;
                           color: {MUTED}; }}
QPushButton[kind="tab"]:checked {{ background: {RAISED}; color: {TEXT}; }}
QPushButton[kind="tab"]:hover {{ color: {BRONZE_HOVER}; background: {WARM}; }}
QPushButton[kind="tab"]:checked:hover {{ color: {TEXT}; background: {HOVER}; }}
QPushButton[kind="tab"]:focus {{ border: none; padding: 9px 18px; }}
QPushButton[kind="chip"] {{ font-size: 16px; padding: 7px 14px; border-radius: 16px; }}
QPushButton[kind="chip"]:focus {{ border: none; padding: 7px 14px; }}
QPushButton[kind="chip"]:checked {{ background: {BRONZE}; color: #0d0d0e; }}
QPushButton[kind="chip"]:checked:hover {{ background: {BRONZE_HOVER}; }}
QPushButton[kind="nav"] {{ background: transparent; text-align: left; font-size: 19px;
                           padding: 13px 18px; border-radius: 8px; }}
QPushButton[kind="nav"]:hover {{ background: {RAISED}; }}
QPushButton[kind="nav"]:checked {{ background: {RAISED}; }}
QPushButton[kind="nav"]:focus {{ border: none; padding: 13px 18px; }}
QLineEdit, QPlainTextEdit, QSpinBox {{ background: {BG}; border: 1px solid {LINE};
    border-radius: 10px; padding: 11px 14px; font-size: 18px;
    selection-background-color: {BRONZE}; }}
QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus {{ border: 1px solid {BRONZE}; }}
QLineEdit[kind="search"] {{ background: {CARD}; border: 1px solid {CARD}; }}
QLineEdit[kind="search"]:focus {{ border: 1px solid {BRONZE}; }}
QSpinBox::up-button, QSpinBox::down-button {{ width: 0; }}
QComboBox {{ background: {RAISED}; border: none; border-radius: 10px; padding: 11px 16px;
             font-size: 18px; }}
QComboBox:hover {{ background: {HOVER}; }}
QComboBox:focus {{ border: 2px solid {BRONZE}; padding: 9px 14px; }}
QComboBox::drop-down {{ border: none; width: 28px; }}
QComboBox QAbstractItemView {{ background: {CARD}; border: 1px solid {LINE}; padding: 4px;
    selection-background-color: {RAISED}; font-size: 16px; outline: none; }}
QScrollBar:vertical {{ background: transparent; width: 12px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {LINE}; border-radius: 4px; min-height: 40px; }}
QScrollBar::handle:vertical:hover {{ background: {FAINT}; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page
    {{ background: none; height: 0; }}
QMenu {{ background: {CARD}; border: 1px solid {LINE}; padding: 6px; font-size: 15px; }}
QMenu::item {{ padding: 8px 22px; border-radius: 6px; }}
QMenu::item:selected {{ background: {RAISED}; }}
QToolTip {{ background: {RAISED}; border: 1px solid {LINE}; padding: 4px; }}
"""


def apply(app) -> None:
    app.setStyle("Fusion")
    family = next((f for f in ("Segoe UI", "Noto Sans", "DejaVu Sans")
                   if f in QFontDatabase.families()), app.font().family())
    font = QFont(family)
    font.setPixelSize(17)
    app.setFont(font)
    palette = QPalette()
    for role, color in ((QPalette.Window, BG), (QPalette.Base, BG), (QPalette.Text, TEXT),
                        (QPalette.WindowText, TEXT), (QPalette.Button, RAISED),
                        (QPalette.ButtonText, TEXT), (QPalette.PlaceholderText, FAINT),
                        (QPalette.Highlight, BRONZE)):
        palette.setColor(role, QColor(color))
    app.setPalette(palette)
    app.setStyleSheet(STYLE + _arrow_style())
    from .widgets import WheelGuard

    app.wheel_guard = WheelGuard(app)  # kept alive by the application
    app.installEventFilter(app.wheel_guard)


def _arrow_style() -> str:
    """Dropdowns lose their arrow under a style sheet: draw our own."""
    import tempfile
    from pathlib import Path

    from . import icons

    path = Path(tempfile.gettempdir()) / "telegram_parser_down.png"
    try:
        if not path.exists():
            icons.pixmap("down", 16, MUTED).save(str(path))
    except OSError:
        return ""
    return (f"QComboBox::down-arrow {{ image: url({path.as_posix()}); width: 16px; "
            "height: 16px; }\n")
