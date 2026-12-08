"""Navigation and palette for the native client workspace."""
from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QSizePolicy, QToolButton, QVBoxLayout

from .i18n import tr, watch_language
from .premium_widgets import icon
from .themes import blend, foreground
from .widgets import label


class ClientNavigation(QFrame):
    pageRequested = Signal(int)
    logoutRequested = Signal()
    pages = (
        ("Шолу", "grid"), ("Менің өтінімдерім", "ticket"), ("Жабдықтар каталогы", "monitor"),
        ("Жаңа өтінім", "plus"), ("Жеке профиль", "passport"),
    )

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("clientRail")
        self.compact = None
        self._colors = None
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 18, 10, 12)
        layout.setSpacing(5)
        brand = QHBoxLayout()
        brand.setSpacing(9)
        self.mark = label("AIU", "clientMark")
        self.mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.mark.setFixedSize(39, 38)
        brand.addWidget(self.mark)
        titles = QVBoxLayout()
        titles.setSpacing(0)
        self.brand_name = label("Campus IT", "clientBrand")
        self.role_name = label("Клиент кабинеті", "clientIdentity")
        titles.addWidget(self.brand_name)
        titles.addWidget(self.role_name)
        brand.addLayout(titles, 1)
        layout.addLayout(brand)
        layout.addSpacing(18)
        self.buttons = []
        for index, (title, _) in enumerate(self.pages):
            if index == len(self.pages) - 1:
                layout.addStretch()
                divider = QFrame()
                divider.setObjectName("clientRailLine")
                divider.setFixedHeight(1)
                layout.addWidget(divider)
                self.user_name = label("", "clientIdentity")
                self.user_name.setProperty("i18nSkipText", True)
                self.user_name.setContentsMargins(8, 5, 4, 0)
                self.user_name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
                layout.addWidget(self.user_name)
            item = self._button(title)
            item.setCheckable(True)
            self.group.addButton(item, index)
            self.buttons.append(item)
            layout.addWidget(item)
        self.group.idClicked.connect(self.pageRequested.emit)
        self.logout = self._button("Аккаунттан шығу")
        self.logout.clicked.connect(self.logoutRequested.emit)
        layout.addWidget(self.logout)
        self.set_compact(False)
        watch_language(self, self.retranslate)
        self.retranslate()

    def _button(self, caption):
        item = QToolButton(self)
        item.setObjectName("clientRailButton")
        item.setText(tr(caption))
        item.setIconSize(QSize(20, 20))
        item.setMinimumHeight(38)
        item.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        item.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        item.setCursor(Qt.CursorShape.PointingHandCursor)
        return item

    def retranslate(self):
        for item, title in zip([*self.buttons, self.logout], [p[0] for p in self.pages] + ["Аккаунттан шығу"]):
            item.setText(tr(title))
            item.setAccessibleName(tr(title))
            item.setToolTip(tr(title))

    def set_compact(self, compact):
        if self.compact == compact:
            return
        self.compact = compact
        self.setFixedWidth(66 if compact else 206)
        for widget in (self.brand_name, self.role_name, self.user_name):
            widget.setVisible(not compact)
        style = Qt.ToolButtonStyle.ToolButtonIconOnly if compact else Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        for item in [*self.buttons, self.logout]:
            item.setToolButtonStyle(style)

    def select(self, index):
        self.buttons[index].setChecked(True)
        if self._colors:
            self.apply_colors(self._colors)

    def apply_colors(self, colors):
        self._colors = colors
        regular = foreground(colors["sidebar"])
        selected = foreground(colors["primary"])
        for item, (_, glyph) in zip(self.buttons, self.pages):
            item.setIcon(icon(glyph, selected if item.isChecked() else regular))
        self.logout.setIcon(icon("logout", regular))


def workspace_css(theme):
    c = theme["colors"]
    f = theme["font_size"]
    side_ink = foreground(c["sidebar"])
    side_muted = blend(side_ink, c["sidebar"], .77)
    selected = foreground(c["primary"])
    hover = blend(c["primary"], c["card"], .10)
    return f"""
    QFrame#clientRail {{ background:{c['sidebar']}; border:0; }}
    QFrame#clientRailLine {{ background:{blend(side_ink, c['sidebar'], .22)}; }}
    QLabel#clientMark {{ color:{selected}; background:{c['primary']}; border-radius:8px; font-size:{f+3}px; font-weight:750; }}
    QLabel#clientBrand {{ color:{side_ink}; font-size:{f+5}px; font-weight:650; }}
    QLabel#clientIdentity {{ color:{side_muted}; font-size:{max(11,f-1)}px; }}
    QToolButton#clientRailButton {{ color:{side_ink}; background:transparent; border:1px solid transparent;
        border-radius:6px; padding:4px 6px; text-align:left; font-size:{f}px; }}
    QToolButton#clientRailButton:hover {{ background:{blend(side_ink,c['sidebar'],.11)}; }}
    QToolButton#clientRailButton:checked {{ background:{c['primary']}; color:{selected}; font-weight:650; }}
    QToolButton#clientRailButton:focus {{ border-color:{side_muted}; }}
    QFrame#clientCommandBar {{ background:{c['card']}; border:0; border-bottom:1px solid {c['border']}; }}
    QLabel#clientPageTitle {{ font-size:{f+9}px; font-weight:650; }}
    QTabWidget#clientPages::pane {{ border:none; margin:0; padding:0; background:{c['background']}; }}
    QFrame#clientWorkPane, QFrame#clientStatusRail, QFrame#card {{
        background:{c['card']}; border:1px solid {c['border']}; border-radius:7px; }}
    QLabel#clientPanelTitle {{ color:{c['text']}; font-size:{f+2}px; font-weight:650; }}
    QLabel#clientStatusValue {{ color:{c['text']}; font-size:{f+9}px; font-weight:700; }}
    QLabel#clientSelection {{ color:{c['muted']}; }}
    QPushButton#clientStatusCell {{ background:{c['card']}; border:1px solid transparent; border-radius:4px; padding:2px; min-height:{max(58,3*f+16)}px; }}
    QPushButton#clientStatusCell:hover {{ background:{hover}; }}
    QPushButton#clientStatusCell:focus {{ border-color:{c['primary']}; }}
    QFrame#clientStatusMark[stage="new"] {{ background:{c['primary']}; }}
    QFrame#clientStatusMark[stage="review"] {{ background:{c['warning']}; }}
    QFrame#clientStatusMark[stage="working"] {{ background:{blend(c['primary'],c['text'],.55)}; }}
    QFrame#clientStatusMark[stage="done"] {{ background:{c['success']}; }}
    QTableWidget {{ border-radius:3px; }}
    QTableWidget::item {{ padding:5px 7px; }}
    QPlainTextEdit:focus {{ border:1px solid {c['primary']}; }}
    QLabel#clientNotice {{ color:{c['text']}; background:{hover}; border-left:3px solid {c['primary']}; padding:6px 10px; }}
    """
