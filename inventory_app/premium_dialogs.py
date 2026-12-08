"""Validated forms for campus operations. Persistence lives in campus_service."""
from __future__ import annotations
from datetime import date
from PySide6.QtCore import Qt, QDate
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QFormLayout,QLineEdit,QPlainTextEdit,
                              QComboBox,QCheckBox,QSpinBox,QDoubleSpinBox,QDateEdit,QDialogButtonBox,QLabel,
                              QWidget,QScrollArea,QFrame,QApplication,QTabWidget)
from .widgets import button, label
from .ticket_history import event_text
from .i18n import local_time, tr, watch_language
from .i18n_buttons import DialogActionButtons
from .i18n_choices import editable_choice_value, set_translated_choices
from .campus_service import CLOSING_ASSIGNEE_REQUIRED, TICKET_STATUSES, PRIORITIES


class FormDialog(QDialog):
    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(560)
        screen=QApplication.primaryScreen()
        available=screen.availableGeometry().height() if screen else 900
        self.resize(650,min(800,max(540,available-90)))
        self.layout=QVBoxLayout(self);self.layout.setContentsMargins(24,22,24,22);self.layout.setSpacing(14)
        self.layout.addWidget(label(title,"section"))
        body=QWidget();body_layout=QVBoxLayout(body);body_layout.setContentsMargins(0,0,10,0)
        self.form=QFormLayout();self.form.setVerticalSpacing(12)
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        body_layout.addLayout(self.form);body_layout.addStretch()
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.form_scroll = scroll
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setMinimumHeight(180);scroll.setWidget(body);self.layout.addWidget(scroll,1)
        self.error_label=label("","error",True)
        self.layout.addWidget(self.error_label)

    def finish(self, save="Сақтау"):
        buttons=DialogActionButtons(QDialogButtonBox.StandardButton.Save, save)
        buttons.action_button.setObjectName("primary")
        buttons.accepted.connect(self.accept);buttons.rejected.connect(self.reject)
        self.layout.addWidget(buttons)
        return buttons

    def text(self, name, value="", placeholder=""):
        w=QLineEdit(str(value or ""));w.setPlaceholderText(placeholder);self.form.addRow(name,w);return w


class TicketDialog(FormDialog):
    def __init__(self, assets, ticket=None, preselect=None, parent=None):
        super().__init__("Өтінімді өңдеу" if ticket else "Жаңа IT өтінімі",parent)
        t=ticket or {}
        self.asset=QComboBox();self.asset.addItem(tr("Жалпы бөлме мәселесі"),None)
        watch_language(self.asset, lambda: self.asset.setItemText(0, tr("Жалпы бөлме мәселесі")))
        for a in assets:
            self.asset.addItem(f"{a['barcode']} · {a['name']} · {a['location']}",a["id"])
        selected=t.get("asset_id") if ticket else preselect
        index=self.asset.findData(selected)
        if index>=0:self.asset.setCurrentIndex(index)
        self.form.addRow("Жабдық",self.asset)
        self.title_edit=self.text("Тақырып *",t.get("title"),"Мысалы: компьютер іске қосылмайды")
        self.location=self.text("Бөлме *",t.get("location"),"Жабдық таңдалса, оның орны алынады")
        self.reporter=self.text("Өтінім беруші *",t.get("reporter"),"Аты-жөні")
        self.assignee=self.text("Орындаушы",t.get("assignee"),"IT маманы")
        self.priority=QComboBox()
        set_translated_choices(self.priority, PRIORITIES, t.get("priority", "Орташа"))
        self.form.addRow("Маңыздылық",self.priority)
        self.status=QComboBox()
        set_translated_choices(self.status, TICKET_STATUSES, t.get("status", "Жаңа"))
        if ticket:self.form.addRow("Күйі",self.status)
        self.description=QPlainTextEdit(t.get("description",""));self.description.setMaximumHeight(90)
        self.description.setPlaceholderText("Қандай қате шықты, қашан басталды?")
        self.form.addRow("Сипаттама *",self.description)
        self.blocks=QCheckBox("Пайдалануға кедергі жасайды (дайындыққа әсер етеді)")
        self.blocks.setChecked(bool(t.get("blocks_use",True)));self.form.addRow("",self.blocks)
        self.resolution=QPlainTextEdit(t.get("resolution",""));self.resolution.setMaximumHeight(85)
        if ticket:
            self.form.addRow("Шешімі / түсіндірме",self.resolution)
            self.actor=self.text("Өзгертуші *","IT маманы")
            for field in [self.asset,self.title_edit,self.location,self.reporter,self.description]:field.setEnabled(False)
            self.layout.addWidget(label("Өтінімді аяқтау жабдықтың техникалық күйін автоматты өзгертпейді. Қажет болса, паспортта жаңа өлшем енгізіңіз.","muted",True))
        else:
            self.actor=None
        buttons = self.finish("Өзгерісті сақтау" if ticket else "Өтінім ашу")
        self.act_requested = False
        if ticket:
            self.act_button = buttons.addButton(tr("Сақтап, актіні ашу"), QDialogButtonBox.ButtonRole.ActionRole)
            self.act_button.setObjectName("repairActButton")
            watch_language(self.act_button, lambda: self.act_button.setText(tr("Сақтап, актіні ашу")))
            self.act_button.clicked.connect(self._accept_for_act)
            self.assignee_hint = label(CLOSING_ASSIGNEE_REQUIRED, "error", True)
            self.layout.insertWidget(self.layout.indexOf(buttons), self.assignee_hint)

            def update_completion_actions():
                completed = self.status.currentData() == "Аяқталды"
                needs_assignee = completed and not self.assignee.text().strip()
                self.assignee_hint.setVisible(needs_assignee)
                buttons.action_button.setEnabled(not needs_assignee)
                self.act_button.setVisible(completed)
                self.act_button.setEnabled(not needs_assignee)

            self.status.currentIndexChanged.connect(update_completion_actions)
            self.assignee.textChanged.connect(update_completion_actions)
            update_completion_actions()

    def _accept_for_act(self):
        self.act_requested = True
        self.accept()

    def add_activity(self, load_events, send_reply=None):
        tabs = QTabWidget()
        self.layout.removeWidget(self.form_scroll)
        tabs.addTab(self.form_scroll, "Өтінім туралы")
        thread = QWidget()
        layout = QVBoxLayout(thread)
        history = QPlainTextEdit()
        history.setObjectName("ticketHistory")
        history.setReadOnly(True)
        history.setAccessibleName("Өтінім тарихы")
        layout.addWidget(history, 1)

        events = []

        def render():
            history.setPlainText("\n\n".join(
                f"{local_time(event['happened_at'])} · {event['actor']}\n{event_text(event, tr)}"
                for event in events
            ))

        def refresh():
            nonlocal events
            try:
                events = load_events()
            except ValueError as exc:
                events = []
                history.clear()
                self.error_label.setText(tr(str(exc)))
                return
            render()

        self.reply = None
        if send_reply is not None:
            self.reply = QPlainTextEdit()
            self.reply.setObjectName("clientReply")
            self.reply.setPlaceholderText("Клиентке жауап")
            self.reply.setMaximumHeight(90)
            layout.addWidget(self.reply)

            def send():
                try:
                    send_reply(self.reply.toPlainText())
                except ValueError as exc:
                    self.error_label.setText(tr(str(exc)))
                    return
                self.reply.clear()
                self.error_label.clear()
                refresh()

            send_button = button("Жауапты жіберу", send, "primary")
            send_button.setEnabled(False)
            self.reply.textChanged.connect(lambda: send_button.setEnabled(bool(self.reply.toPlainText().strip())))
            layout.addWidget(send_button, 0, Qt.AlignmentFlag.AlignRight)
        refresh()
        watch_language(history, render)
        tabs.addTab(thread, "Хат алмасу және тарих")
        tabs.currentChanged.connect(lambda index: refresh() if index == 1 else None)
        self.layout.insertWidget(1, tabs, 1)

    def values(self):
        return {"asset_id":self.asset.currentData(),"title":self.title_edit.text(),"description":self.description.toPlainText(),
                "location":self.location.text(),"reporter":self.reporter.text(),"assignee":self.assignee.text(),
                "priority":self.priority.currentData(),"status":self.status.currentData(),"blocks_use":self.blocks.isChecked(),
                "resolution":self.resolution.toPlainText(),"actor":self.actor.text() if self.actor else "IT маманы"}


class RoomDialog(FormDialog):
    def __init__(self, room=None, parent=None):
        super().__init__("Бөлме параметрлері" if room else "Бөлме қосу",parent)
        r=room or {}
        self.name=self.text("Орналасу атауы *",r.get("name"),"Жабдықтағы орналасумен дәл бірдей")
        self.name.setReadOnly(bool(room))
        self.building=self.text("Ғимарат *",r.get("building","Оқу корпусы"))
        self.floor=QSpinBox();self.floor.setRange(-3,100);self.floor.setValue(r.get("floor",1));self.form.addRow("Қабат",self.floor)
        self.kind=QComboBox();self.kind.setEditable(True)
        set_translated_choices(self.kind, ["Кабинет","Компьютер сыныбы","Зертхана","Кітапхана","Қойма","Сервис","Басқа"], r.get("kind","Кабинет"))
        self.form.addRow("Түрі",self.kind)
        self.seats=QSpinBox();self.seats.setRange(0,1000);self.seats.setValue(r.get("required_seats",0));self.form.addRow("Қажетті компьютер орны",self.seats)
        self.contact=self.text("Жауапты тұлға",r.get("contact"))
        self.notes=QPlainTextEdit(r.get("notes",""));self.notes.setMaximumHeight(90);self.form.addRow("Ескертпе",self.notes)
        self.layout.addWidget(label("0 орын — дайындық пайызы есептелмейді. Жоспарды нақты сабақ талабына сай өзіңіз енгізіңіз. Карта — сызбалық көрініс.","muted",True))
        self.finish()

    def values(self):
        return {"name":self.name.text(),"building":self.building.text(),"floor":self.floor.value(),"kind":editable_choice_value(self.kind),
                "required_seats":self.seats.value(),"contact":self.contact.text(),"notes":self.notes.toPlainText()}


class ObservationDialog(FormDialog):
    def __init__(self, asset, parent=None):
        super().__init__("Техникалық күйді өлшеу",parent)
        self.layout.insertWidget(1,label(f"{asset['barcode']} · {asset['name']}","muted",True))
        self.day=QDateEdit(QDate.currentDate());self.day.setCalendarPopup(True);self.day.setDisplayFormat("yyyy-MM-dd")
        self.day.setMaximumDate(QDate.currentDate())
        if asset.get("purchase_date"):
            self.day.setMinimumDate(QDate.fromString(asset["purchase_date"],"yyyy-MM-dd"))
        self.form.addRow("Өлшем күні",self.day)
        self.condition=QSpinBox();self.condition.setRange(0,100);self.condition.setValue(int(asset["condition_score"]));self.form.addRow("Техникалық күй /100",self.condition)
        self.repairs=QSpinBox();self.repairs.setRange(0,100);self.repairs.setValue(int(asset["repairs_12m"]));self.form.addRow("12 айдағы жөндеу саны",self.repairs)
        self.down=QDoubleSpinBox();self.down.setRange(0,8760);self.down.setValue(float(asset["downtime_hours"]));self.form.addRow("Тоқтап тұру сағаты",self.down)
        self.note=QPlainTextEdit();self.note.setMaximumHeight(90);self.form.addRow("Өлшем негізі",self.note)
        self.replace=QCheckBox("Осы күнге өлшем бар болса, ауыстыруға келісемін")
        self.form.addRow("",self.replace)
        self.layout.addWidget(label("Бүгінгі өлшем тізілімнің ағымдағы күйін жаңартады. Бұрынғы күн тек тарихқа қосылады. Расталған нақты өлшемдерді ғана енгізіңіз.","muted",True))
        self.finish("Өлшемді сақтау")

    def values(self):
        return {"recorded_on":self.day.date().toString("yyyy-MM-dd"),"condition":self.condition.value(),"repairs":self.repairs.value(),
                "downtime":self.down.value(),"note":self.note.toPlainText(),"replace":self.replace.isChecked()}


class ProfileDialog(FormDialog):
    def __init__(self, profile, parent=None):
        super().__init__("Паспорт мәліметтері",parent)
        self.warranty=self.text("Кепілдік аяқталуы",profile.get("warranty_until"),"YYYY-MM-DD немесе бос")
        self.notes=QPlainTextEdit(profile.get("notes",""));self.notes.setMinimumHeight(150);self.form.addRow("Ескертпе",self.notes)
        self.finish()
