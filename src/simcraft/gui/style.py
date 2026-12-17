"""Glow design as a Qt stylesheet (tokens in one place, no scattered colours)."""
from __future__ import annotations

import glob
import os

from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette

# ----------------------------------------------------------------- Tokens
# Two themes (dark = Glow, light). set_theme() switches the module values; all modules read style.X at run time.
THEMES = {
    "dark": dict(
        BG="#0B0B0C", BG_RGB="11,11,12", CARD_TOP="#2B2C30", CARD_MID="#18191C", CARD_BOT="#0D0D0F",
        GLASS="rgba(22,22,25,240)", FG="255,255,255",
        BORDER="rgba(255,255,255,26)", BORDER_STRONG="rgba(255,255,255,31)", GHOST_BORDER="rgba(255,255,255,89)",
        TEXT="#FFFFFF", TEXT_NAV="rgba(255,255,255,209)", TEXT_BODY="rgba(255,255,255,199)",
        TEXT_DIM="rgba(255,255,255,173)", ACCENT_INK="#59B233",
        INPUT_BG="#121215", POPUP_BG="#18191C", LIST_BG="#101012", LIST_ALT="#141417",
        PRIMARY_BG="#FFFFFF", PRIMARY_HOVER="#EDEDED", PRIMARY_TEXT="#0B0B0C",
        ICON="#FFFFFF", ICON_PRIMARY="#0B0B0C", BAR="#111114", RIBBON="#151518",
        VIEW_BG_BOTTOM="#0B0B0C", VIEW_BG_TOP="#1C1D21", VIEW_TEXT="#FFFFFF", LEGEND_BG="#18191C",
        FACE_BASE=(178, 186, 196), CAD_EDGE="#0B0B0C", MESH_EDGE="#1a1a1a", STREAM="#e8ecf1"),
    "light": dict(
        BG="#F2F3F5", BG_RGB="242,243,245", CARD_TOP="#FFFFFF", CARD_MID="#FCFCFD", CARD_BOT="#F6F7F9",
        GLASS="rgba(255,255,255,242)", FG="20,22,26",
        BORDER="rgba(20,22,26,28)", BORDER_STRONG="rgba(20,22,26,38)", GHOST_BORDER="rgba(20,22,26,90)",
        TEXT="#14161A", TEXT_NAV="rgba(20,22,26,215)", TEXT_BODY="rgba(20,22,26,200)",
        TEXT_DIM="rgba(20,22,26,160)", ACCENT_INK="#3E8A1F",
        INPUT_BG="#FFFFFF", POPUP_BG="#FFFFFF", LIST_BG="#FFFFFF", LIST_ALT="#F6F7F9",
        PRIMARY_BG="#14161A", PRIMARY_HOVER="#2A2D33", PRIMARY_TEXT="#FFFFFF",
        ICON="#14161A", ICON_PRIMARY="#FFFFFF", BAR="#E9EBEE", RIBBON="#F7F8F9",
        VIEW_BG_BOTTOM="#D9DDE3", VIEW_BG_TOP="#F8F9FB", VIEW_TEXT="#14161A", LEGEND_BG="#FFFFFF",
        FACE_BASE=(160, 168, 180), CAD_EDGE="#2A2D33", MESH_EDGE="#3a3d44", STREAM="#2A2D33"),
}
THEME = "dark"


def set_theme(name: str):
    """Set the theme ("dark"/"light"); then apply palette() and stylesheet() again."""
    global THEME
    THEME = name if name in THEMES else "dark"
    globals().update(THEMES[THEME])


def fg(alpha: int) -> QColor:
    """Foreground colour of the theme with opacity (0–255), e.g. for guide lines and secondary text."""
    r, g, b = (int(x) for x in FG.split(","))
    return QColor(r, g, b, alpha)


ACCENT = "#59B233"
ACCENT_TEXT = "#07130A"
ACCENT_GLOW = QColor(89, 178, 51, 140)
WARM_GLOW = QColor(255, 236, 214, 51)
set_theme("dark")

R_PILL = 999
R_PANEL = 28
R_CARD = 20
R_TILE = 16
R_SMALL = 12
PAD_CARD = 8                     # spacing card -> child
R_INNER = max(4, R_CARD - PAD_CARD)        # 12: concentric with the card
R_INNER2 = max(4, R_INNER - 8)             # 4
R_PANEL_S = 14                   # side panels (SolidCraft layout, more compact)

# colours in the 3D view
FACE_SELECTED = (110, 214, 64)
FACE_HOVER = (150, 210, 120)
BC_COLORS = {
    "fixed": (80, 165, 255), "displacement": (130, 200, 255),
    "force": (255, 100, 82), "pressure": (255, 172, 64),
    "temperature": (255, 105, 180), "heat_flux": (255, 220, 80),
    "heat_power": (255, 145, 80), "convection": (80, 225, 225),
    "bolt": (200, 140, 255), "bolt2": (235, 200, 255),
    "weld": (60, 230, 200),
    "inlet": (70, 170, 255), "outlet": (255, 90, 90),
    "slip_wall": (190, 190, 120), "symmetry": (170, 120, 255),
}
# flow domain: colours of the boundaries in the preview (RGB) and opacity
DOMAIN_COLORS = {"inlet": (70, 170, 255), "outlet": (255, 90, 90), "far": (150, 160, 175),
                 "ground": (110, 120, 110), "wall": (89, 178, 51), "fluid": (70, 170, 255)}
def _colormap():
    """Bright rainbow scale (blue -> cyan -> green -> yellow -> red) without
    dark ends, so that low values stay readable on the dark background."""
    from matplotlib.colors import LinearSegmentedColormap
    return LinearSegmentedColormap.from_list("simcraft", [
        (0.00, (0.20, 0.40, 1.00)), (0.22, (0.10, 0.75, 1.00)), (0.42, (0.15, 0.88, 0.55)),
        (0.60, (0.75, 0.93, 0.20)), (0.78, (1.00, 0.78, 0.15)), (1.00, (1.00, 0.25, 0.20))])


COLORMAP = _colormap()

FONT_FAMILY = "Segoe UI"


def load_fonts(base_dirs):
    """Load Instrument Sans if present in the fonts/ folder."""
    global FONT_FAMILY
    for d in base_dirs:
        for f in glob.glob(os.path.join(d, "fonts", "*.ttf")):
            fid = QFontDatabase.addApplicationFont(f)
            fams = QFontDatabase.applicationFontFamilies(fid)
            if fams and "Instrument" in fams[0]:
                FONT_FAMILY = fams[0]
    return FONT_FAMILY


def palette() -> QPalette:
    p = QPalette()
    p.setColor(QPalette.Window, QColor(BG))
    p.setColor(QPalette.WindowText, QColor(TEXT))
    p.setColor(QPalette.Base, QColor(INPUT_BG))
    p.setColor(QPalette.AlternateBase, QColor(LIST_ALT))
    p.setColor(QPalette.Text, QColor(TEXT))
    p.setColor(QPalette.Button, QColor(POPUP_BG))
    p.setColor(QPalette.ButtonText, QColor(TEXT))
    p.setColor(QPalette.Highlight, QColor(ACCENT))
    p.setColor(QPalette.HighlightedText, QColor(ACCENT_TEXT))
    p.setColor(QPalette.ToolTipBase, QColor(POPUP_BG))
    p.setColor(QPalette.ToolTipText, QColor(TEXT))
    p.setColor(QPalette.PlaceholderText, fg(120))
    return p


def app_font() -> QFont:
    f = QFont(FONT_FAMILY, 10)
    f.setHintingPreference(QFont.PreferNoHinting)
    return f


def stylesheet() -> str:
    card = (f"qlineargradient(x1:0.1, y1:0, x2:0, y2:1, stop:0 {CARD_TOP}, "
            f"stop:0.55 {CARD_MID}, stop:1 {CARD_BOT})")
    return f"""
* {{ font-family: "{FONT_FAMILY}", "Segoe UI", system-ui; color: {TEXT}; }}
QMainWindow, QWidget#central {{ background: {BG}; }}
QToolTip {{ background: {POPUP_BG}; border: 1px solid {BORDER_STRONG}; border-radius: 8px; padding: 6px 8px; }}

/* Glas-Leiste oben (Pill) */
QFrame#topbar {{ background: {GLASS}; border: 1px solid {BORDER_STRONG}; border-radius: 30px; }}
QLabel#brand {{ font-size: 17px; font-weight: 700; letter-spacing: -0.3px; }}
QLabel#brandAccent {{ font-size: 17px; font-weight: 300; font-style: italic; color: {ACCENT}; }}

/* Karten */
QFrame.card, QFrame#card {{ background: {card}; border: 1px solid {BORDER}; border-radius: {R_CARD}px; }}
QLabel.cardTitle {{ font-size: 14px; font-weight: 600; color: {TEXT}; background: transparent; }}
QLabel.hint {{ color: {TEXT_DIM}; font-size: 12px; background: transparent; }}
QLabel {{ background: transparent; color: {TEXT_BODY}; }}
QLabel.value {{ color: {TEXT}; }}

/* Buttons: Pill */
QPushButton, QToolButton {{
  background: transparent; color: {TEXT}; border: 1px solid {GHOST_BORDER};
  border-radius: 17px; padding: 0 14px; min-height: 32px; font-weight: 600; font-size: 13px;
}}
QPushButton:hover, QToolButton:hover {{ border-color: rgba({FG},170); background: rgba({FG},13); }}
QPushButton:pressed, QToolButton:pressed {{ background: rgba({FG},26); }}
QPushButton:disabled, QToolButton:disabled {{ color: rgba({FG},115); border-color: rgba({FG},55); }}
QPushButton:checked {{ background: rgba(89,178,51,46); border-color: {ACCENT}; }}
QPushButton#primary {{ background: {PRIMARY_BG}; color: {PRIMARY_TEXT}; border: 1px solid {PRIMARY_BG}; }}
QPushButton#primary:hover {{ background: {PRIMARY_HOVER}; }}
QPushButton#primary:disabled {{ background: rgba({FG},90); color: rgba({BG_RGB},150); }}
QPushButton.round, QToolButton.round {{ min-width: 32px; max-width: 32px; min-height: 32px; max-height: 32px; padding: 0; border-radius: 16px; }}
QToolButton::menu-indicator {{ image: none; width: 0; }}

/* Status-Pill */
QLabel#status {{ background: {BG}; border: 1px solid {TEXT}; border-radius: 12px; padding: 0 12px 0 10px;
  min-height: 24px; max-height: 24px; color: {TEXT}; font-size: 12px; font-weight: 600; }}
QLabel.badge {{ background: {ACCENT}; color: {ACCENT_TEXT}; border-radius: 11px; padding: 0 8px;
  min-height: 22px; max-height: 22px; font-size: 11px; font-weight: 700; }}

/* Eingaben: konzentrisch in Karte (20 - 8 = 12) */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
  background: {INPUT_BG}; border: 1px solid {BORDER_STRONG}; border-radius: {R_INNER}px;
  padding: 4px 10px; min-height: 24px; selection-background-color: {ACCENT}; selection-color: {ACCENT_TEXT};
}}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{ border-color: {ACCENT}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{ background: {POPUP_BG}; border: 1px solid {BORDER_STRONG}; border-radius: {R_SMALL}px;
  selection-background-color: rgba(89,178,51,60); selection-color: {TEXT}; padding: 4px; outline: 0; }}
QSpinBox::up-button, QDoubleSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::down-button {{ width: 0; border: none; }}
QCheckBox {{ color: {TEXT_NAV}; spacing: 8px; background: transparent; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 4px; border: 1px solid {GHOST_BORDER}; background: transparent; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}

/* Listen und Tabellen */
QListWidget, QTableWidget, QTreeWidget, QPlainTextEdit {{
  background: {LIST_BG}; border: 1px solid {BORDER}; border-radius: {R_INNER}px; padding: 4px; outline: 0;
  alternate-background-color: {LIST_ALT};
}}
QListWidget::item {{ border-radius: {R_INNER2}px; padding: 6px 8px; color: {TEXT_NAV}; }}
QListWidget::item:hover {{ background: rgba({FG},13); }}
QListWidget::item:selected {{ background: rgba(89,178,51,46); color: {TEXT}; }}
QHeaderView::section {{ background: transparent; color: {TEXT_DIM}; border: none; padding: 4px 6px; font-weight: 600; }}
QTableWidget {{ gridline-color: transparent; }}
QTableWidget::item {{ padding: 2px 6px; color: {TEXT_NAV}; }}
QPlainTextEdit {{ font-family: Consolas, "Cascadia Mono", monospace; font-size: 12px; color: {TEXT_BODY}; }}

QTabWidget::pane {{ border: none; }}
QTabBar::tab {{ background: transparent; color: {TEXT_DIM}; border: none; padding: 6px 14px; margin-right: 4px;
  border-radius: 14px; font-weight: 600; }}
QTabBar::tab:selected {{ background: rgba({FG},20); color: {TEXT}; }}

QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 4px 2px; }}
QScrollBar::handle:vertical {{ background: rgba({FG},40); border-radius: 3px; min-height: 30px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px 4px; }}
QScrollBar::handle:horizontal {{ background: rgba({FG},40); border-radius: 3px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QSlider::groove:horizontal {{ height: 4px; background: rgba({FG},40); border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {PRIMARY_BG}; width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QProgressBar {{ background: rgba({FG},20); border: none; border-radius: 3px; max-height: 6px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}

/* ---------- Aufbau wie SolidCraft: Titelzeile, Menueband, Panels, Zeitleiste ---------- */
QFrame#titlebar {{ background: {BAR}; border-bottom: 1px solid {BORDER}; }}
QFrame#titlebar QLabel#brand, QFrame#titlebar QLabel#brandAccent {{ font-size: 15px; }}
QToolButton#titleBtn, QPushButton#titleBtn {{ border: none; border-radius: 8px; padding: 0 8px; min-height: 28px;
  font-weight: 500; color: {TEXT_NAV}; }}
QToolButton#titleBtn:hover, QPushButton#titleBtn:hover {{ background: rgba({FG},18); color: {TEXT}; }}
QLabel#docTab {{ background: rgba({FG},20); border-radius: 8px; padding: 0 12px; min-height: 26px;
  max-height: 26px; color: {TEXT}; font-weight: 600; }}
QLabel#version {{ color: {TEXT_DIM}; font-size: 11px; }}

QFrame#ribbonTabs {{ background: {BAR}; }}
QPushButton#ribbonTab {{ border: none; border-radius: 8px; padding: 0 12px; min-height: 26px; max-height: 26px;
  color: {TEXT_DIM}; font-weight: 600; font-size: 12.5px; background: transparent; }}
QPushButton#ribbonTab:hover {{ color: {TEXT}; background: rgba({FG},13); }}
QPushButton#ribbonTab:checked {{ color: {TEXT}; background: rgba(89,178,51,56); border: none; }}
QFrame#ribbon {{ background: {RIBBON}; border-top: 1px solid {BORDER}; border-bottom: 1px solid {BORDER}; }}
QToolButton#ribbonBtn {{ border: none; border-radius: 10px; padding: 4px 6px 3px 6px; min-width: 54px;
  min-height: 52px; font-size: 11.5px; font-weight: 500; color: {TEXT_NAV}; background: transparent; }}
QToolButton#ribbonBtn:hover {{ background: rgba({FG},18); color: {TEXT}; }}
QToolButton#ribbonBtn:pressed, QToolButton#ribbonBtn:checked {{ background: rgba(89,178,51,56); }}
QToolButton#ribbonBtn:disabled {{ color: rgba({FG},90); }}
QToolButton#ribbonPrimary {{ border: none; border-radius: 10px; padding: 4px 8px 3px 8px; min-width: 58px;
  min-height: 52px; font-size: 11.5px; font-weight: 700; color: {PRIMARY_TEXT}; background: {PRIMARY_BG}; }}
QToolButton#ribbonPrimary:hover {{ background: {PRIMARY_HOVER}; }}
QToolButton#ribbonPrimary:disabled {{ background: rgba({FG},90); }}
QLabel.groupLabel {{ color: {TEXT_DIM}; font-size: 10.5px; }}
QFrame.vsep {{ background: {BORDER}; min-width: 1px; max-width: 1px; margin: 6px 4px; }}
QFrame#ribbon QComboBox {{ min-height: 22px; padding: 2px 8px; }}

QFrame#panel {{ background: {card}; border: 1px solid {BORDER}; border-radius: {R_PANEL_S}px; }}
QLabel.panelTitle {{ font-size: 13px; font-weight: 700; color: {TEXT}; }}
QFrame#panelHead {{ border-bottom: 1px solid {BORDER}; background: transparent; }}
QFrame#section {{ background: transparent; border: none; border-bottom: 1px solid {BORDER}; border-radius: 0; }}
QFrame#viewport {{ background: {BG}; border: 1px solid {BORDER}; border-radius: 0; }}
QFrame#viewbar {{ background: {GLASS}; border: 1px solid {BORDER_STRONG}; border-radius: 19px; }}
QFrame#viewbar QPushButton.round {{ border: none; }}
QFrame#viewbar QPushButton.round:hover {{ background: rgba({FG},22); }}
QFrame#timeline {{ background: {BAR}; border-top: 1px solid {BORDER}; }}
QFrame#timeline QPushButton.round {{ border: none; }}
QFrame#timeline QPushButton.round:hover {{ background: rgba({FG},22); }}
QFrame#timeline QPushButton.round:checked {{ background: rgba(89,178,51,70); }}
QLabel#timeLabel {{ color: {TEXT}; font-weight: 600; min-width: 92px; }}
QFrame#statusbar {{ background: {BG}; border-top: 1px solid {BORDER}; }}
QFrame#statusbar QLabel {{ color: {TEXT_DIM}; font-size: 11px; }}
QFrame#verdict {{ background: rgba({FG},10); border-radius: {R_SMALL}px; }}
QLabel#verdictBadge {{ font-size: 10.5px; font-weight: 800; }}
QLabel#verdictHead {{ font-size: 17px; font-weight: 700; color: {TEXT}; }}
QLabel#verdictText {{ color: {TEXT_BODY}; font-size: 12.5px; }}
QLabel.findingTitle {{ color: {TEXT}; font-weight: 600; font-size: 12.5px; }}
QLabel.findingText {{ color: {TEXT_BODY}; font-size: 12px; }}

QMenu {{ background: {POPUP_BG}; border: 1px solid {BORDER_STRONG}; border-radius: {R_SMALL}px; padding: 6px; }}
QMenu::item {{ padding: 7px 16px; border-radius: {R_SMALL - 6}px; color: {TEXT_NAV}; }}
QMenu::item:selected {{ background: rgba(89,178,51,46); color: {TEXT}; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 4px 8px; }}
QDialog {{ background: {BG}; }}
QSplitter::handle {{ background: transparent; }}
"""
