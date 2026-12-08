"""Theme tokens are data, not hardcoded widget colors. Users can edit and save them."""

from __future__ import annotations

import json
import re

COLOR_LABELS = {
    "background": "Терезе фоны",
    "card": "Карточкалар",
    "sidebar": "Сол жақ мәзір",
    "primary": "Негізгі батырма",
    "text": "Негізгі мәтін",
    "muted": "Қосымша мәтін",
    "border": "Шекаралар",
    "success": "Сәтті нәтиже",
    "warning": "Ескерту",
    "danger": "Қате",
}
_ORIGINAL_BLUE = {
    "background": "#E9EFF3", "card": "#F9FBFC", "sidebar": "#DFE8EE",
    "primary": "#356C91", "text": "#253D4D", "muted": "#607584",
    "border": "#D2DFE7", "success": "#397B68", "warning": "#A16C2D", "danger": "#AE5667",
}
PRESETS = {
    "AIU Premium · Көк": {
        "background": "#F1F5F9", "card": "#FFFFFF", "sidebar": "#14293F",
        "primary": "#235AC8", "text": "#192D43", "muted": "#52677A",
        "border": "#D7E1EA", "success": "#117764", "warning": "#955711", "danger": "#AA3F52",
    },
    "Түнгі графит": {
        "background": "#151D29", "card": "#202B39", "sidebar": "#111825",
        "primary": "#85B5FF", "text": "#EDF2F8", "muted": "#A9B8CB",
        "border": "#405065", "success": "#69CEAA", "warning": "#F8C978", "danger": "#FF99AA",
    },
    "AIU · Университет": {
        "background": "#ECECF2",
        "card": "#F8F7F2",
        "sidebar": "#E0E2EE",
        "primary": "#393185",
        "text": "#2E3249",
        "muted": "#62687D",
        "border": "#D2D5E2",
        "success": "#3C7C6D",
        "warning": "#926C32",
        "danger": "#A35869",
    },
    "Көк академиялық": {
        "background": "#E7EFF5",
        "card": "#F8FBFD",
        "sidebar": "#CEDFEA",
        "primary": "#326A91",
        "text": "#233D50",
        "muted": "#526B7C",
        "border": "#C9D9E3",
        "success": "#34765E",
        "warning": "#95692F",
        "danger": "#A34F59",
    },
    "Шалфей жасыл": {
        "background": "#E8EEE4",
        "card": "#F8F9F1",
        "sidebar": "#CDDCC5",
        "primary": "#4B7254",
        "text": "#2A4533",
        "muted": "#58705B",
        "border": "#CDD9C6",
        "success": "#3F7753",
        "warning": "#976730",
        "danger": "#A3524F",
    },
    "Бордо және крем": {
        "background": "#F2ECE4",
        "card": "#FCF8F2",
        "sidebar": "#7B4653",
        "primary": "#8C4E60",
        "text": "#48303B",
        "muted": "#795E67",
        "border": "#E0D2CB",
        "success": "#547750",
        "warning": "#996C31",
        "danger": "#A93E52",
    },
    "Жұмсақ лаванда": {
        "background": "#EAE5F0",
        "card": "#FAF8FC",
        "sidebar": "#D4C9E2",
        "primary": "#726193",
        "text": "#43364F",
        "muted": "#70617D",
        "border": "#D8CDE2",
        "success": "#587560",
        "warning": "#9B703A",
        "danger": "#A6536A",
    },
    "Жылы кеңсе": {
        "background": "#F1EFE7",
        "card": "#FAF9F4",
        "sidebar": "#345970",
        "primary": "#2E7B73",
        "text": "#223D4D",
        "muted": "#536975",
        "border": "#D7DED7",
        "success": "#2C6D56",
        "warning": "#895F27",
        "danger": "#9A4D51",
    },
}
DEFAULT = "AIU Premium · Көк"


def luminance(color: str) -> float:
    rgb = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in rgb]
    return sum(a * b for a, b in zip(linear, (0.2126, 0.7152, 0.0722)))


def contrast(a: str, b: str) -> float:
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def foreground(background: str) -> str:
    return (
        "#FFFFFF"
        if contrast(background, "#FFFFFF") >= contrast(background, "#172B38")
        else "#172B38"
    )


def blend(a: str, b: str, ratio: float = 0.18) -> str:
    av = [int(a[i : i + 2], 16) for i in (1, 3, 5)]
    bv = [int(b[i : i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x*ratio+y*(1-ratio)):02X}" for x, y in zip(av, bv))


def validate_theme(value: dict) -> dict:
    if not isinstance(value, dict):
        raise ValueError("Тақырып JSON объектісі болуы тиіс.")
    colors = value.get("colors", value)
    if not isinstance(colors, dict):
        raise ValueError("Тақырып түстері JSON объектісі болуы тиіс.")
    result = {}
    for key in COLOR_LABELS:
        v = colors.get(key)
        if not isinstance(v, str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", v):
            raise ValueError(
                f"{COLOR_LABELS[key]}: #RRGGBB түріндегі HEX түсін енгізіңіз."
            )
        result[key] = v.upper()
    try:
        font_size = int(value.get("font_size", 13))
    except (ValueError, TypeError):
        raise ValueError("Қаріп өлшемі сан болуы тиіс.")
    if not 11 <= font_size <= 18:
        raise ValueError("Қаріп өлшемі 11–18 аралығында болуы тиіс.")
    return {
        "name": str(value.get("name", "Менің тақырыбым"))[:60],
        "colors": result,
        "font_size": font_size,
    }


def default_theme(name=DEFAULT):
    return {
        "name": name,
        "colors": dict(PRESETS.get(name, PRESETS[DEFAULT])),
        "font_size": 13,
    }


def saved_theme(db):
    """Refresh the original stock palette while preserving personal choices."""
    stored = db.get_setting("theme", None)
    try:
        if isinstance(stored, str):
            stored = json.loads(stored)
        theme = validate_theme(stored)
    except (ValueError, TypeError):
        return default_theme()
    if theme["name"] == DEFAULT and theme["colors"] == _ORIGINAL_BLUE:
        theme["colors"] = dict(PRESETS[DEFAULT])
    return theme


def stylesheet(theme: dict) -> str:
    theme = validate_theme(theme)
    c = theme["colors"]
    f = theme["font_size"]
    side_text = foreground(c["sidebar"])
    button_text = foreground(c["primary"])
    selected = blend(c["primary"], c["card"], 0.14)
    hover = blend(c["primary"], c["card"], 0.08)
    return f"""
    QWidget {{ color:{c['text']}; font-family:'Segoe UI','Noto Sans','DejaVu Sans'; font-size:{f}px; }}
    QMainWindow, QDialog, QWidget#root, QWidget#page {{ background:{c['background']}; }}
    QScrollArea, QScrollArea > QWidget > QWidget {{ background:transparent; border:none; }}
    QFrame#sidebar {{ background:{c['sidebar']}; border-radius:18px; }}
    QFrame#sidebar QLabel {{ color:{side_text}; background:transparent; }}
    QLabel#brand {{ font-size:23px; font-weight:800; letter-spacing:1px; }}
    QLabel#campusBrand {{ font-size:17px; font-weight:800; letter-spacing:1px; }}
    QLabel#eyebrow {{ color:{c['primary']}; font-size:11px; font-weight:800; letter-spacing:2px; }}
    QLabel#heroTitle {{ font-size:30px; font-weight:750; color:{c['text']}; }}
    QLabel#heroSubtitle {{ font-size:14px; color:{c['muted']}; }}
    QWidget#campusTextPanel {{ background:transparent; }}
    QLabel#caption {{ font-size:11px; color:{c['muted']}; }}
    QLabel#logo {{ background:{c['primary']}; color:{button_text}; border-radius:11px; font-size:21px; font-weight:800; }}
    QPushButton#nav {{ text-align:left; color:{side_text}; background:transparent; border:0; padding:13px 14px; border-radius:10px; font-weight:500; }}
    QPushButton#nav:hover {{ background:{blend(side_text,c['sidebar'],.11)}; }}
    QPushButton#nav:checked {{ background:{c['primary']}; color:{button_text}; font-weight:700; }}
    QFrame#card {{ background:{c['card']}; border:1px solid {c['border']}; border-radius:15px; }}
    QFrame#hero {{ background:{selected}; border:1px solid {c['border']}; border-radius:15px; }}
    QLabel {{ background:transparent; }}
    QLabel#title {{ font-size:{f+12}px; font-weight:750; }}
    QLabel#section {{ font-size:{f+4}px; font-weight:700; }}
    QLabel#metric {{ font-size:{f+22}px; font-weight:800; }}
    QLabel#muted {{ color:{c['muted']}; }}
    QLabel#warning {{ color:{c['warning']}; }}
    QLabel#error {{ color:{c['danger']}; }}
    QLabel#authFeedback {{ color:{c['muted']}; padding:8px 10px; border-radius:8px; }}
    QLabel#authFeedback[status="error"] {{ color:{c['danger']}; background:{blend(c['danger'],c['card'],.08)}; }}
    QLabel#authFeedback[status="success"] {{ color:{c['success']}; background:{blend(c['success'],c['card'],.08)}; }}
    QLineEdit[invalid="true"],QLineEdit[invalid="true"]:focus {{ border:1px solid {c['danger']}; }}
    QTabWidget#authTabs QTabBar::tab {{ padding:10px 12px; margin:2px; }}
    QPushButton {{ background:{c['card']}; color:{c['text']}; border:1px solid {c['border']}; border-radius:8px; padding:9px 13px; min-height:18px; }}
    QPushButton:hover {{ background:{hover}; border-color:{c['primary']}; }}
    QPushButton:pressed {{ background:{selected}; }}
    QPushButton:disabled {{ color:{c['muted']}; background:{c['background']}; }}
    QPushButton#primary {{ background:{c['primary']}; color:{button_text}; border:1px solid {c['primary']}; font-weight:700; }}
    QPushButton#primary:hover {{ background:{blend(c['text'],c['primary'],.12)}; }}
    QPushButton#danger {{ color:{c['danger']}; border-color:{c['danger']}; }}
    QLineEdit,QComboBox,QSpinBox,QDoubleSpinBox,QDateEdit,QTextEdit,QPlainTextEdit {{ background:{c['card']}; border:1px solid {c['border']}; border-radius:7px; padding:8px; selection-background-color:{c['primary']}; selection-color:{button_text}; }}
    QLineEdit:focus,QComboBox:focus,QTextEdit:focus,QSpinBox:focus,QDoubleSpinBox:focus,QDateEdit:focus {{ border:1px solid {c['primary']}; }}
    QComboBox {{ min-height:20px; padding-right:24px; }}
    QComboBox QAbstractItemView {{ background:{c['card']}; color:{c['text']}; selection-background-color:{selected}; border:1px solid {c['border']}; }}
    QTableWidget {{ background:{c['card']}; alternate-background-color:{hover}; gridline-color:{c['border']}; border:1px solid {c['border']}; border-radius:9px; selection-background-color:{selected}; selection-color:{c['text']}; }}
    QTableWidget::item {{ padding:7px; border:0; }}
    QTableWidget::item:selected {{ background:{selected}; color:{c['text']}; }}
    QHeaderView::section {{ background:{selected}; color:{c['text']}; font-weight:700; border:0; border-bottom:1px solid {c['border']}; padding:10px 8px; }}
    QTableCornerButton::section {{ background:{selected}; border:0; }}
    QTabWidget::pane {{ border:1px solid {c['border']}; border-radius:9px; background:{c['card']}; }}
    QTabBar::tab {{ background:{c['background']}; padding:10px 16px; border:0; }}
    QTabBar::tab:selected {{ background:{selected}; color:{c['primary']}; font-weight:700; }}
    QProgressBar {{ border:1px solid {c['border']}; background:{c['card']}; border-radius:6px; text-align:center; min-height:12px; }}
    QProgressBar::chunk {{ background:{c['primary']}; border-radius:5px; }}
    QStatusBar {{ color:{c['muted']}; background:{c['background']}; }}
    QScrollBar:vertical {{ background:{c['background']}; width:11px; margin:0; }}
    QScrollBar::handle:vertical {{ background:{c['border']}; min-height:28px; border-radius:5px; }}
    QScrollBar:horizontal {{ background:{c['background']}; height:11px; }}
    QScrollBar::handle:horizontal {{ background:{c['border']}; min-width:28px; border-radius:5px; }}
    QScrollBar::add-line,QScrollBar::sub-line {{ width:0; height:0; }}
    QToolTip {{ background:{c['card']}; color:{c['text']}; border:1px solid {c['border']}; padding:5px; }}
    QCheckBox {{ spacing:7px; }}
    QCheckBox::indicator {{ width:16px; height:16px; }}
    """
