"""Small, theme-aware Qt widgets. All illustrations/icons are local vectors.

Page transitions and counters respect the application's reduced-motion setting.
No web views, remote fonts, web requests or animation timers run in the background.
"""
from __future__ import annotations
import math
from PySide6.QtCore import Qt, QRectF, QSize, QVariantAnimation, QEasingCurve, Signal
from PySide6.QtGui import QPainter, QPainterPath, QPen, QColor, QFont, QIcon, QPixmap, QLinearGradient
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QWidget, QFrame, QLabel, QPushButton, QVBoxLayout, QHBoxLayout, QApplication, QProgressBar
from .themes import blend, default_theme, foreground
from .widgets import SOURCE_TEXT_ROLE, label, button
from .campus_widgets import paint_cover
from .i18n import tr

# Original stroke icons; paths use a common 24x24 grid, not platform emoji.
ICON_PATHS = {
    "qr": '<rect x="3" y="3" width="6" height="6" rx=".6"/><rect x="15" y="3" width="6" height="6" rx=".6"/><rect x="3" y="15" width="6" height="6" rx=".6"/><path d="M14 14h3v3h4v4h-3m-4 0v-3m7-5v1"/>',
    "database": '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v7c0 1.7 3.6 3 8 3s8-1.3 8-3V5M4 12v7c0 1.7 3.6 3 8 3s8-1.3 8-3v-7"/>',
    "logout": '<path d="M11 4H4v16h7m4-4 4-4-4-4m-6 4h10"/>',
    "grid": '<rect x="3" y="3" width="7" height="7" rx="2"/><rect x="14" y="3" width="7" height="7" rx="2"/><rect x="3" y="14" width="7" height="7" rx="2"/><rect x="14" y="14" width="7" height="7" rx="2"/>',
    "monitor": '<rect x="3" y="4" width="18" height="13" rx="2"/><path d="M8 21h8m-4-4v4"/>',
    "scan": '<path d="M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5M7 8v8m3-8v8m4-8v8m3-8v8"/>',
    "ai": '<path d="m12 2 2.5 6.5L21 11l-6.5 2.5L12 20l-2.5-6.5L3 11l6.5-2.5Z"/><path d="m20 17 .8 2.2L23 20l-2.2.8L20 23l-.8-2.2L17 20l2.2-.8Z"/>',
    "chart": '<path d="M3 3v18h18M7 15l4-5 4 3 6-8"/>',
    "file": '<path d="M14 3H5v18h14V8l-5-5Zm0 0v6h5M8 13h8m-8 4h6"/>',
    "print": '<path d="M7 8V3h10v5M7 17H4V9h16v8h-3M7 14h10v7H7zM16 11h1"/>',
    "settings": '<path d="M4 6h16M4 12h16M4 18h16"/><circle cx="9" cy="6" r="2"/><circle cx="16" cy="12" r="2"/><circle cx="8" cy="18" r="2"/>',
    "building": '<path d="M4 21V8l8-5 8 5v13M1 21h22M9 21v-6h6v6M8 10h1m6 0h1"/>',
    "ticket": '<path d="M3 5h18v5a2 2 0 0 0 0 4v5H3v-5a2 2 0 0 0 0-4Z"/><path d="M15 7v2m0 2v2m0 2v2"/>',
    "map": '<path d="m3 5 6-2 6 3 6-2v16l-6 2-6-3-6 2ZM9 3v16m6-13v16"/>',
    "passport": '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="2"/><path d="M6 16v-1a3 3 0 0 1 6 0v1m3-6h3m-3 4h3"/>',
    "health": '<path d="M2 12h5l3-8 4 16 3-8h5"/>',
    "check": '<path d="m4 12 5 5L20 6"/>',
    "box": '<path d="m3 7 9-5 9 5v10l-9 5-9-5Zm0 0 9 5 9-5M12 12v10M7 4.8l10 5.5"/>',
    "plus": '<path d="M12 4v16M4 12h16"/>',
    "search": '<circle cx="10" cy="10" r="6"/><path d="m15 15 6 6"/>',
    "arrow": '<path d="M4 12h16m-6-6 6 6-6 6"/>',
    "download": '<path d="M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5"/>',
    "edit": '<path d="m4 16 12-12 4 4L8 20H4ZM14 6l4 4"/>',
    "trash": '<path d="M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7"/>',
    "refresh": '<path d="M20 10a8 8 0 0 0-14-5L3 8m0-5v5h5M4 14a8 8 0 0 0 14 5l3-3m0 5v-5h-5"/>',
    "photo": '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8" cy="8" r="2"/><path d="m3 17 5-5 4 4 4-6 5 7"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 6v6l4 2"/>',
    "alert": '<path d="M12 3 2 21h20ZM12 9v5m0 3v1"/>',
}


def icon(name, color="#326A91", size=20):
    path = ICON_PATHS.get(name, ICON_PATHS["grid"])
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24"><g fill="none" stroke="{color}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">{path}</g></svg>'
    renderer = QSvgRenderer(svg.encode("utf-8"))
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    renderer.render(p)
    p.end()
    pm.setDevicePixelRatio(2)
    return QIcon(pm)


def motion_enabled():
    app = QApplication.instance()
    return app is not None and app.property("motion_enabled") is not False


def action(text, callback, glyph="plus", primary=False, *, color="#326A91"):
    b = button(text, callback, "primary" if primary else "")
    b.setProperty("glyph", glyph)
    b.setIcon(icon(glyph, color))
    b.setIconSize(QSize(18, 18))
    b.setMinimumHeight(38)
    return b


class AnimatedNumber(QLabel):
    def __init__(self, text="0", parent=None):
        super().__init__(text, parent)
        self.setObjectName("metric")
        self.current = 0.0
        self.animation = QVariantAnimation(self)
        self.animation.setDuration(360)
        self.animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.animation.valueChanged.connect(self._change)

    def _change(self, value):
        self.current = float(value)
        super().setText(str(round(self.current)))

    def setText(self, text):
        try:
            number = float(text)
        except (ValueError, TypeError):
            return super().setText(str(text))
        self.animation.stop()
        if motion_enabled() and self.isVisible():
            self.animation.setStartValue(self.current)
            self.animation.setEndValue(number)
            self.animation.start()
        else:
            self._change(number)


class SmoothProgress(QProgressBar):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setRange(0, 100)
        self.setTextVisible(False)
        self.setFixedHeight(7)
        self.animation = QVariantAnimation(self)
        self.animation.setDuration(340)
        self.animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.animation.valueChanged.connect(lambda v: self.setValue(int(v)))

    def go(self, value):
        self.animation.stop()
        value = max(0, min(100, int(value)))
        if motion_enabled() and self.isVisible():
            self.animation.setStartValue(self.value())
            self.animation.setEndValue(value)
            self.animation.start()
        else:
            self.setValue(value)


class Hero(QWidget):
    def __init__(self, image_path, primary_callback, secondary_callback):
        super().__init__()
        self.pm = QPixmap(str(image_path))
        self.setMinimumHeight(154)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 17, 20, 18)
        layout.setSpacing(3)
        campus = label("АСТАНА ХАЛЫҚАРАЛЫҚ УНИВЕРСИТЕТІ")
        campus.setStyleSheet("color: #C0DAF6; font-size: 11px; font-weight: 600; letter-spacing: 1px;")
        layout.addWidget(campus)
        self.heading = label("Кампус техникасы", "heroTitle")
        self.heading.setStyleSheet("color: #FFFFFF;")
        layout.addWidget(self.heading)
        layout.addSpacing(8)
        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addWidget(action("Жабдық қосу", primary_callback, "plus", True))
        actions.addWidget(action("Жаңа өтінім", secondary_callback, "ticket"))
        actions.addStretch()
        layout.addLayout(actions)
        self.set_colors(default_theme()["colors"])

    def set_colors(self, colors):
        self.ink = QColor(blend(colors["primary"], "#102642", .14))
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        r = QRectF(self.rect())
        path = QPainterPath()
        path.addRoundedRect(r, 15, 15)
        p.setClipPath(path)
        p.fillRect(r, self.ink)
        photo_start = max(180, r.width() * .38)
        photo = QRectF(photo_start, 0, r.width() - photo_start, r.height())
        paint_cover(p, self.pm, photo, focus=(.46, .64))
        grad = QLinearGradient(photo_start, 0, max(photo_start + 140, r.width() * .68), 0)
        grad.setColorAt(0, self.ink)
        transparent = QColor(self.ink)
        transparent.setAlpha(0)
        grad.setColorAt(1, transparent)
        p.fillRect(photo, grad)
        p.end()


class TrendChart(QWidget):
    def __init__(self):
        super().__init__()
        self.points = []
        self.projected = None
        self.colors = default_theme()["colors"]
        self.setMinimumHeight(240)
        self.setMinimumWidth(320)

    def set_data(self, points, colors, projected=None):
        self.points, self.colors, self.projected = points, colors, projected
        self.update()

    def paintEvent(self, event):
        from datetime import date
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = self.colors
        area = QRectF(40, 22, self.width() - 60, self.height() - 62)
        font = QFont(self.font()); font.setPixelSize(11); p.setFont(font)
        for value in (0, 25, 50, 75, 100):
            y = area.bottom() - area.height() * value / 100
            p.setPen(QPen(QColor(c["border"]), 1))
            p.drawLine(int(area.left()), int(y), int(area.right()), int(y))
            p.setPen(QColor(c["muted"]))
            p.drawText(QRectF(0, y - 8, 32, 18), Qt.AlignmentFlag.AlignRight, str(value))
        if not self.points:
            p.setPen(QColor(c["muted"]))
            p.drawText(area, Qt.AlignmentFlag.AlignCenter, tr("Өлшемдер әлі жоқ"))
            p.end(); return
        dates = [date.fromisoformat(x["recorded_on"]) for x in self.points]
        last = (dates[-1] - dates[0]).days
        span = max(1, last + (30 if self.projected is not None else 0))
        coords = [(area.left() + (d - dates[0]).days / span * area.width(), area.bottom() - float(v["condition_score"]) / 100 * area.height()) for d,v in zip(dates,self.points)]
        line = QPainterPath()
        line.moveTo(*coords[0])
        for xy in coords[1:]:
            line.lineTo(*xy)
        p.setPen(QPen(QColor(c["primary"]), 3))
        p.drawPath(line)
        p.setBrush(QColor(c["card"]))
        for x,y in coords:
            p.drawEllipse(QRectF(x-4,y-4,8,8))
        if self.projected is not None:
            dashed = QPen(QColor(c["warning"]), 2, Qt.PenStyle.DashLine)
            p.setPen(dashed)
            p.drawLine(int(coords[-1][0]),int(coords[-1][1]),int(area.right()),int(area.bottom()-self.projected/100*area.height()))
        p.setPen(QColor(c["muted"]))
        p.drawText(QRectF(area.left(),area.bottom()+10,180,20), Qt.AlignmentFlag.AlignLeft, dates[0].strftime("%d.%m.%Y"))
        p.drawText(QRectF(area.right()-180,area.bottom()+10,180,20), Qt.AlignmentFlag.AlignRight, tr("+30 күн (бағалау)") if self.projected is not None else dates[-1].strftime("%d.%m.%Y"))
        p.end()


class EquipmentArt(QWidget):
    """Theme-aware placeholder; real equipment photographs can replace it."""
    def __init__(self):
        super().__init__()
        self.colors = default_theme()["colors"]
        self.pm = QPixmap()
        self.category = "ДК"
        self.setMinimumSize(230, 160)
        self.setMaximumHeight(230)

    def set_data(self, path, category, colors):
        self.pm = QPixmap(str(path)) if path else QPixmap()
        self.category, self.colors = category, colors
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(1,1,-1,-1)
        clip = QPainterPath(); clip.addRoundedRect(r,16,16); p.setClipPath(clip)
        c = self.colors
        p.fillRect(r,QColor(blend(c["primary"], c["card"], .07)))
        if not self.pm.isNull():
            paint_cover(p, self.pm, r)
        else:
            size = min(self.width(), self.height()) * .54
            name = "box" if self.category == "Периферия" else "monitor"
            image = icon(name,c["primary"],int(size)).pixmap(int(size),int(size))
            p.drawPixmap(int((self.width()-size)/2),int((self.height()-size)/2-9),image)
            p.setPen(QColor(c["muted"]))
            p.drawText(r.adjusted(12,0,-12,-10),Qt.AlignmentFlag.AlignBottom|Qt.AlignmentFlag.AlignHCenter,tr("Фото қосуға болады"))
        p.end()


class RoomMap(QWidget):
    roomClicked = Signal(int)
    def __init__(self):
        super().__init__()
        self.rooms = []
        self.colors = default_theme()["colors"]
        self.rects = []
        self.selected_id = None
        self.setMinimumHeight(330)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_data(self, rooms, colors, selected=None):
        self.rooms, self.colors, self.selected_id = rooms, colors, selected
        self.setMinimumHeight(max(330, math.ceil(len(rooms)/6)*275+45))
        self.update()

    def paintEvent(self, event):
        p=QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c=self.colors; self.rects=[]
        if not self.rooms:
            p.setPen(QColor(c["muted"])); p.drawText(self.rect(),Qt.AlignmentFlag.AlignCenter,tr("Бұл қабатта бөлме жоқ. «Бөлме қосу» батырмасын басыңыз.")); p.end(); return
        gap=14; width=(self.width()-48-gap*2)/3
        for chunk in range(math.ceil(len(self.rooms)/6)):
            base=25+chunk*275
            corridor=QRectF(24,base+108,self.width()-48,34)
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(blend(c["primary"],c["card"],.06)))
            p.drawRoundedRect(corridor,10,10)
            p.setPen(QColor(c["muted"])); p.drawText(corridor,Qt.AlignmentFlag.AlignCenter,tr("К О Р И Д О Р   •   С Ы З Б А Л Ы Қ   К Ө Р І Н І С"))
            for index, room in enumerate(self.rooms[chunk*6:chunk*6+6]):
                row,col=divmod(index,3)
                r=QRectF(24+col*(width+gap),base+(151 if row else 0),width,98)
                self.rects.append((r,room["id"]))
                percent=room["percent"]
                status_color=c["muted"] if percent is None else (c["success"] if percent>=90 else c["warning"] if percent>=70 else c["danger"])
                fill=blend(status_color,c["card"],.06)
                p.setPen(QPen(QColor(c["primary"] if room["id"]==self.selected_id else c["border"]),2 if room["id"]==self.selected_id else 1))
                p.setBrush(QColor(fill)); p.drawRoundedRect(r,14,14)
                font=QFont(self.font());font.setPixelSize(14);font.setBold(True);p.setFont(font);p.setPen(QColor(c["text"]))
                name=room["name"] if len(room["name"])<29 else room["name"][:26]+"…"
                p.drawText(r.adjusted(14,10,-14,-45),Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter,name)
                font.setBold(False);font.setPixelSize(11);p.setFont(font);p.setPen(QColor(c["muted"]))
                counts = tr("{count} жабдық  ·  {tickets} ашық өтінім").format(count=room['total_assets'], tickets=room['tickets'])
                p.drawText(r.adjusted(14,43,-14,-24),Qt.AlignmentFlag.AlignLeft,counts)
                p.setPen(QColor(status_color))
                text = (tr("Дайындық {percent}%  ·  {ready}/{total} орын").format(percent=f"{percent:.0f}", ready=room['ready'], total=room['required_seats'])
                        if percent is not None else tr("Орын санын баптаңыз"))
                p.drawText(r.adjusted(14,68,-14,-8),Qt.AlignmentFlag.AlignLeft,text)
        p.end()

    def mousePressEvent(self,event):
        for rect, rid in self.rects:
            if rect.contains(event.position()):
                self.roomClicked.emit(rid)
                break
        super().mousePressEvent(event)


def premium_css(theme):
    c=theme["colors"]; f=theme.get("font_size",13)
    hover=blend(c["primary"],c["card"],.065)
    side_text = foreground(c["sidebar"])
    side_muted = blend(side_text, c["sidebar"], .70)
    side_hover = blend(side_text, c["sidebar"], .10)
    on_primary = foreground(c["primary"])
    return f"""
    QWidget {{ font-family:'Segoe UI','DejaVu Sans',sans-serif; }}
    QLabel#title {{ font-size:{f+12}px; font-weight:700; }}
    QLabel#heroTitle {{ font-size:{f+17}px; font-weight:750; }}
    QLabel#section {{ font-size:{f+3}px; font-weight:700; }}
    QLabel#metric {{ font-size:{f+22}px; font-weight:750; }}
    QLabel#eyebrow {{ color:{c['primary']}; font-size:10px; font-weight:700; letter-spacing:1.5px; }}
    QFrame#sidebar {{ background:{c['sidebar']}; border:0; border-radius:0; }}
    QFrame#sidebar QLabel#appMark {{ background:{c['primary']}; color:{on_primary}; border-radius:9px; font-size:16px; font-weight:800; }}
    QLabel#appName {{ font-size:21px; font-weight:700; }}
    QFrame#sidebar QLabel#navGroup {{ color:{side_muted}; font-size:{max(11,f-1)}px; font-weight:600; }}
    QScrollArea#navScroll QScrollBar:vertical {{ background:transparent; width:5px; }}
    QScrollArea#navScroll QScrollBar::handle:vertical {{ background:{blend(side_text,c['sidebar'],.25)}; border-radius:2px; }}
    QFrame#accountFooter {{ background:transparent; border:0; border-top:1px solid {blend(side_text,c['sidebar'],.22)}; }}
    QFrame#card {{ border-radius:13px; border:1px solid {c['border']}; background:{c['card']}; }}
    QPushButton {{ padding:8px 13px; border-radius:7px; font-weight:600; min-height:{max(18,f+6)}px; }}
    QPushButton:focus {{ border:1px solid {c['primary']}; }}
    QPushButton#nav,QPushButton#profileButton {{ text-align:left; color:{side_text}; background:transparent; border:1px solid transparent; padding:5px 8px; min-height:19px; border-radius:6px; font-size:{f}px; font-weight:500; }}
    QPushButton#nav:hover,QPushButton#profileButton:hover,QPushButton#logout:hover {{ background:{side_hover}; }}
    QPushButton#nav:checked,QPushButton#profileButton:checked {{ background:{c['primary']}; color:{on_primary}; font-weight:600; }}
    QPushButton#nav:focus,QPushButton#profileButton:focus,QPushButton#logout:focus {{ border:1px solid {side_muted}; }}
    QPushButton#logout {{ padding:0; background:transparent; border:1px solid transparent; }}
    QPushButton#databaseButton {{ color:{c['primary']}; background:{c['card']}; padding:7px 12px; }}
    QPushButton#databaseButton:hover {{ background:{hover}; border-color:{c['primary']}; }}
    QPushButton#databaseButton:disabled,QPushButton#primary:disabled {{ background:{c['background']}; color:{c['muted']}; border-color:{c['border']}; }}
    QMenu {{ background:{c['card']}; border:1px solid {c['border']}; padding:4px; }}
    QMenu::item {{ padding:7px 20px; }}
    QMenu::item:selected {{ background:{hover}; }}
    QMenu::item:disabled {{ color:{c['muted']}; }}
    QMenu::separator {{ background:{c['border']}; height:1px; margin:4px; }}
    QLineEdit,QComboBox,QSpinBox,QDoubleSpinBox,QTextEdit,QPlainTextEdit,QDateEdit {{ border-radius:7px; padding:8px; }}
    QLineEdit#globalSearch {{ min-height:20px; padding:8px; }}
    QTableWidget {{ border-radius:13px; alternate-background-color:{blend(c['background'],c['card'],.33)}; }}
    QTableWidget::item {{ padding:10px 9px; border-bottom:1px solid {blend(c['border'],c['card'],.5)}; }}
    QTableWidget::item:hover {{ background:{hover}; }}
    QHeaderView::section {{ background:{blend(c['background'],c['card'],.65)}; color:{c['muted']}; font-size:{f-1}px; padding:13px 9px; }}
    QFrame#ticketCard {{ background:{c['card']}; border:1px solid {c['border']}; border-radius:14px; }}
    QFrame#ticketCard:hover {{ border:1px solid {c['primary']}; }}
    QFrame#kanbanColumn {{ background:{blend(c['primary'],c['background'],.035)}; border-radius:16px; }}
    QLabel#badge {{ background:{hover}; color:{c['primary']}; padding:5px 9px; border-radius:8px; font-size:{f-1}px; }}
    QTabBar::tab {{ padding:11px 16px; border-radius:8px; margin:4px; }}
    QTabBar::tab:selected {{ background:{hover}; color:{c['primary']}; }}
    QProgressBar {{ border:0; background:{c['border']}; border-radius:3px; }}
    QProgressBar::chunk {{ border-radius:3px; background:{c['primary']}; }}
    """


# A shared status presentation for the tables (text remains accessible/sortable).
from PySide6.QtWidgets import QStyledItemDelegate,QStyleOptionViewItem
class StatusBadgeDelegate(QStyledItemDelegate):
    def __init__(self,theme_provider,parent=None):
        super().__init__(parent);self.theme_provider=theme_provider
    def paint(self,painter,option,index):
        text=str(index.data(SOURCE_TEXT_ROLE) or index.data() or "")
        c=self.theme_provider()["colors"]
        color=c["success"] if text in ("Қолданыста","Аяқталды","Қалыпты") else c["warning"] if text in ("Жөндеуде","Қаралуда","Тексеру қажет") else c["danger"] if text in ("Есептен шығарылған","Ауыстыру ұсынылады") else c["primary"]
        opt=QStyleOptionViewItem(option);self.initStyleOption(opt,index);opt.text=""
        super().paint(painter,opt,index)
        painter.save();painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        shown=option.fontMetrics.elidedText(tr(text),Qt.TextElideMode.ElideRight,max(12,option.rect.width()-30))
        width=min(option.rect.width()-12,option.fontMetrics.horizontalAdvance(shown)+18)
        r=QRectF(option.rect.x()+6,option.rect.center().y()-13,width,26)
        painter.setPen(Qt.PenStyle.NoPen);painter.setBrush(QColor(blend(color,c["card"],.12)));painter.drawRoundedRect(r,8,8)
        painter.setPen(QColor(color));painter.setFont(option.font);painter.drawText(r,Qt.AlignmentFlag.AlignCenter,shown);painter.restore()
