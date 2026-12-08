"""Authenticated desktop shell; extends, rather than replaces, campus features."""
from __future__ import annotations
from datetime import date
from pathlib import Path
import hashlib
import tempfile

from PySide6.QtCore import Qt, QSize, Signal, QTimer, QDate
from PySide6.QtWidgets import (QFrame,QVBoxLayout,QHBoxLayout,
    QFormLayout,QLineEdit,QComboBox,QCheckBox,QDateEdit,QMessageBox,QDialog,QFileDialog,QTextEdit,QSizePolicy)
from .accounts import AccountError, AuthenticatedDatabase
from .account_management import AccountManagementDialog
from .account_dialogs import AsyncDialog,ChangePasswordDialog,SMTPDialog,EmailReportDialog,password_field
from .history_service import HistoryService
from .i18n import tr, watch_language
from .i18n_choices import set_translated_choices
from .premium_window import PremiumMainWindow,NAV_ICONS
from .premium_widgets import action
from .widgets import label,button,card,page,table,set_rows
from .ai_explanation import prediction_html,ranking_html

NAV_ICONS.update({13:'passport',14:'clock'})


class SecureMainWindow(PremiumMainWindow):
    WORKSPACE_LABEL = 'Әкімші кабинеті'
    sessionClosed=Signal(bool)  # True: return to login; False: quit application
    PAGE_NAMES=PremiumMainWindow.PAGE_NAMES+['Жеке профиль','Әрекеттер тарихы']
    PAGE_HINTS=PremiumMainWindow.PAGE_HINTS+[
        'Аккаунтыңыз, құпиясөз, расталған пошта және жергілікті пайдаланушылар.',
        'Әрекеттерді іздеу, күні бойынша сүзу және сақталған талдауларды қайта қарау.']

    def __init__(self,raw_db,project_dir,accounts,token,mailer):
        self.accounts,self.token,self.mailer=accounts,token,mailer
        self.user=accounts.require(token,admin=True)
        self.history=HistoryService(raw_db,accounts)
        self._account_ready=False
        self._return_to_login=False
        self._expired=False
        self._session_closed=False
        self._analysis_inputs={}
        super().__init__(AuthenticatedDatabase(raw_db,accounts,token),project_dir)
        self.setWindowTitle('AIU Campus IT 3.1.2 · Әкімші кабинеті')
        self._build_profile()
        self._build_history()
        self._account_ready=True
        self._style_tables()
        self.refresh_profile()
        self.refresh_history_actions()
        self.refresh_history()
        self.apply_theme(self.theme,persist=False)
        self.navigate(0)
        self.session_timer=QTimer(self)
        self.session_timer.timeout.connect(self.check_session)
        self.session_timer.start(5000)

    def _translate_result_details(self):
        if self._session_closed or self._expired:
            return
        try:
            self.accounts.require(self.token, admin=True)
            super()._translate_result_details()
        except AccountError:
            self.check_session()

    def _build_shell(self):
        super()._build_shell()
        sidebar = self.findChild(QFrame, 'sidebar')
        self.manage_users_button = action('Пайдаланушылар', self.manage_users, 'passport')
        self.manage_users_button.setToolTip('Пайдаланушыларды басқару')
        sidebar.layout().insertWidget(sidebar.layout().count()-1, self.manage_users_button)
        footer = QFrame()
        footer.setObjectName('accountFooter')
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(0, 7, 0, 0)
        footer_layout.setSpacing(3)
        self.user_chip = self._nav_button(13)
        self.user_chip.setObjectName('profileButton')
        self.user_chip.setProperty('i18nSkipText', True)
        self.user_chip.setText(self.user['full_name'])
        self.user_chip.setAccessibleName('Жеке профиль')
        self.user_chip.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        footer_layout.addWidget(self.user_chip, 1)
        self.logout_button = button('', self.logout, 'logout')
        self.logout_button.setProperty('glyph', 'logout')
        self.logout_button.setIconSize(QSize(17, 17))
        self.logout_button.setFixedSize(35, 35)
        self.logout_button.setAccessibleName('Аккаунттан шығу')
        self.logout_button.setToolTip('Аккаунттан шығу')
        footer_layout.addWidget(self.logout_button)
        sidebar.layout().addWidget(footer)

    def open_database_browser(self):
        from .database_browser_dialog import DatabaseBrowserDialog
        try:
            self.accounts.require(self.token,admin=True)
            dialog=DatabaseBrowserDialog(self.db,self,
                authorize=lambda:self.accounts.require(self.token,admin=True))
            dialog.exec()
        except Exception as exc:self.error(exc)

    def _build_reports(self):
        super()._build_reports()
        self.report_actions.insertWidget(1, action('Поштамен жіберу', self.email_report, 'file'))

    def navigate(self,index):
        if self._account_ready:
            try:self.accounts.require(self.token,admin=True)
            except AccountError:
                self.check_session();return
        super().navigate(index)
        if self._account_ready:
            if index==13:self.refresh_profile()
            if index==14:self.refresh_history_actions();self.refresh_history()

    def _build_profile(self):
        content,layout=page()
        profile,pl=card('Менің аккаунтым')
        self.profile_summary=label('','muted',True);pl.addWidget(self.profile_summary)
        form=QFormLayout();form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.profile_name=QLineEdit();self.profile_name.setMaxLength(100)
        self.profile_department=QLineEdit();self.profile_department.setMaxLength(100)
        self.profile_email=QLineEdit();self.profile_email.setReadOnly(True)
        form.addRow('Аты-жөні',self.profile_name);form.addRow('Бөлім',self.profile_department);form.addRow('Қазіргі пошта',self.profile_email)
        pl.addLayout(form)
        actions=QHBoxLayout()
        actions.addWidget(action('Профильді сақтау',self.save_profile_account,'check',True))
        actions.addWidget(action('Құпиясөзді өзгерту',self.change_password,'settings'))
        pl.addLayout(actions);layout.addWidget(profile)
        verify,vl=card('Поштаны растау немесе ауыстыру')
        vl.addWidget(label('Қалпына келтіру коды тек расталған поштаға жіберіледі. Поштаны ауыстыру үшін қазіргі құпиясөзді және жаңа поштаға келген кодты енгізіңіз.','muted',True))
        form=QFormLayout();form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.new_email=QLineEdit();self.new_email.setMaxLength(254);form.addRow('Расталатын пошта',self.new_email)
        self.email_password=password_field(form,'Қазіргі құпиясөз')
        self.email_code=QLineEdit();self.email_code.setMaxLength(8);self.email_code.setPlaceholderText('8 сан · 10 минут');form.addRow('Поштадағы код',self.email_code)
        vl.addLayout(form)
        row=QHBoxLayout();row.addWidget(action('Код жіберу',self.send_verification,'file'))
        row.addWidget(action('Кодты растау',self.confirm_verification,'check',True));vl.addLayout(row);layout.addWidget(verify)
        config,cl=card('Әкімші құралдары')
        cl.addWidget(action('Пайдаланушыларды басқару', self.manage_users, 'passport'))
        cl.addWidget(label('Деректер базасы: '+getattr(self.db,'connection_label','SQLite'),'section',True))
        cl.addWidget(action('База байланысын тексеру',self.check_database_connection,'check'))
        cl.addWidget(action('База кестелерін ашу',self.open_database_browser,'grid'))
        cl.addWidget(label('SMTP — есеп пен бір реттік кодтарды жіберуге арналған. Құпиясөз бағдарлама коды мен базаға ашық түрде жазылмайды.','muted',True))
        cl.addWidget(action('Пошта баптауы (SMTP)',self.smtp_settings,'settings',True))
        self.users_table=table(['ID','Аты-жөні','Пошта','Құқығы','Күйі'], translated_columns=(3,4));cl.addWidget(self.users_table)
        row=QHBoxLayout();row.addWidget(action('Таңдалған аккаунтты растау',lambda:self.activate_user(True),'check'))
        row.addWidget(action('Қолжетімділікті тоқтату',lambda:self.activate_user(False),'alert'))
        cl.addLayout(row);layout.addWidget(config)
        layout.addWidget(label('Бұл — оқу жобасының тіркелгісі. AIU/Platonus аккаунтымен байланыспайды. Фото мен құжаттар осы компьютердегі data/media бумасында сақталады.','caption',True))
        layout.addStretch();self._add_page(content)

    def check_database_connection(self):
        try:
            self.accounts.require(self.token,admin=True)
            with self.db._lock:
                ready=self.db._conn.execute('SELECT 1').fetchone()[0]==1
            if ready:self.notify('База байланысы жұмыс істейді: '+getattr(self.db,'connection_label','SQLite'))
        except Exception as exc:self.error(exc)

    def refresh_profile(self):
        self.user=self.accounts.require(self.token,admin=True)
        self.profile_name.setText(self.user['full_name']);self.profile_department.setText(self.user['department'])
        self.profile_email.setText(self.user['email']);self.new_email.setText(self.user['email'])
        self.user_chip.setText(self.user['full_name'])
        self.user_chip.setToolTip(self.user['full_name'] + ' · Жеке профиль')
        self.profile_name.setToolTip('Өзгертіп болған соң «Профильді сақтау» батырмасын басыңыз.')
        state='Пошта расталған' if self.user['email_verified'] else 'Пошта әлі расталмаған'
        self.profile_summary.setText(f"Әкімші · {state}\nАккаунт құрылған: {self.user['created_at'][:10]}")
        self._refresh_profile_users()

    def _refresh_profile_users(self):
        users=self.accounts.users(self.token)
        set_rows(self.users_table,[[u['id'],u['full_name'],u['email'],'Әкімші' if u['is_admin'] else 'Клиент','Белсенді' if u['active'] else 'Растауды күтеді / бұғатталған'] for u in users],[u['id'] for u in users])

    def save_profile_account(self):
        try:
            self.accounts.update_profile(self.token,self.profile_name.text(),self.profile_department.text())
            self.refresh_profile();self.notify('Профиль сақталды.')
        except Exception as exc:self.error(exc)

    def change_password(self):
        dialog=ChangePasswordDialog(self.accounts,self.token,self)
        if dialog.exec()==QDialog.DialogCode.Accepted:self.notify('Құпиясөз өзгерді; басқа сеанстар жабылды.')

    def send_verification(self):
        if self.workers:self.notify('Алдыңғы операция әлі орындалып жатыр.');return
        email,pw=self.new_email.text(),self.email_password.text();self.email_password.clear()
        self.run_task(lambda:self.accounts.request_verification(self.token,email,pw),self.notify,'Растау коды жіберілуде…')

    def confirm_verification(self):
        email,code=self.new_email.text(),self.email_code.text()
        def done(_):
            self.email_code.clear();self.refresh_profile();self.notify('Пошта расталды. Қалпына келтіру осы поштаға қолжетімді.')
        self.run_task(lambda:self.accounts.confirm_email(self.token,email,code),done,'Код тексерілуде…')

    def smtp_settings(self):
        try:SMTPDialog(self.accounts,self.token,self.mailer,self).exec()
        except Exception as exc:self.error(exc)

    def activate_user(self,active):
        row=self.users_table.currentRow()
        if row<0 or not self.users_table.item(row,0):self.notify('Алдымен пайдаланушыны таңдаңыз.');return
        ident=self.users_table.item(row,0).data(Qt.ItemDataRole.UserRole)
        verb='растау' if active else 'бұғаттау'
        if QMessageBox.question(self,'Пайдаланушыны '+verb,f'Таңдалған аккаунтты {verb} керек пе?',
            QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
        try:
            self.accounts.activate(self.token,int(ident),active);self._refresh_profile_users();self.notify('Аккаунт күйі жаңарды.')
        except Exception as exc:self.error(exc)

    def manage_users(self):
        try:
            dialog = AccountManagementDialog(self.accounts, self.token, self)
            try:
                dialog.exec()
            finally:
                dialog.deleteLater()
            if not self._expired:
                self._refresh_profile_users()
        except Exception as exc:
            self.error(exc)

    def email_report(self):
        try:
            self.accounts.require(self.token,admin=True)
            self.mailer.ensure_ready()
            with tempfile.TemporaryDirectory() as directory:
                report=Path(directory)/'AIU_inventory_report.pdf'
                self.write_pdf_report(report)
                data=report.read_bytes()
            if not data.startswith(b'%PDF'):raise ValueError('PDF есебі жасалмады.')
            EmailReportDialog(self.accounts,self.token,self.mailer,self.history,[(report.name,data,'application/pdf')],self).exec()
        except Exception as exc:self.error(exc)

    def _build_history(self):
        content,layout=page()
        controls=QHBoxLayout()
        self.history_query=QLineEdit();self.history_query.setPlaceholderText('Аты-жөні, жабдық, әрекет немесе хат алушысы…')
        self.history_kind=QComboBox()
        set_translated_choices(self.history_kind, ['Барлығы','Жабдық','ЖИ','TOPSIS','Пошта','Аккаунт'])
        self.history_action=QComboBox();self.history_action.addItem(tr('Барлық әрекет'),'')
        watch_language(self.history_action, self._translate_history_actions)
        controls.addWidget(self.history_query,1);controls.addWidget(self.history_kind)
        controls.addWidget(self.history_action)
        controls.addWidget(action('Іздеу',self.refresh_history,'search',True))
        controls.addWidget(action('Тазарту',self.clear_history_filters,'refresh'));layout.addLayout(controls)
        dates=QHBoxLayout();self.history_dates=QCheckBox('Күн аралығын қолдану (UTC)');dates.addWidget(self.history_dates)
        self.history_start=QDateEdit(QDate.currentDate().addMonths(-1));self.history_end=QDateEdit(QDate.currentDate())
        for w in (self.history_start,self.history_end):w.setCalendarPopup(True);w.setDisplayFormat('yyyy-MM-dd');dates.addWidget(w)
        dates.addStretch();layout.addLayout(dates)
        self.history_table=table(['Уақыт (UTC)','Түрі','Әрекет','Пайдаланушы','Түсіндірме'], translated_columns=(1,2));self.history_table.setMinimumHeight(330)
        self.history_table.itemSelectionChanged.connect(self.history_selection)
        watch_language(self.history_table, self.history_selection)
        self.history_table.doubleClicked.connect(lambda _:self.open_history_result())
        layout.addWidget(self.history_table)
        actions=QHBoxLayout();actions.addWidget(action('Сақталған нәтижені ашу',self.open_history_result,'file',True))
        actions.addWidget(action('Көрсетілген тарихты CSV сақтау',self.export_history,'download'));actions.addStretch();layout.addLayout(actions)
        self.history_detail=QTextEdit();self.history_detail.setReadOnly(True);self.history_detail.setMinimumHeight(180);layout.addWidget(self.history_detail)
        self.history_count=label('','caption',True);layout.addWidget(self.history_count)
        layout.addWidget(label('Талдау мұрағаты — есептеу сәтіндегі кірістер мен нәтиже. Ол ағымдағы деректерді өзгертпейді. Жаңартудан бұрын сақталмаған талдаулар қайта ойдан жасалмайды.','muted',True))
        self.history_query.returnPressed.connect(self.refresh_history)
        self.history_kind.currentIndexChanged.connect(self.history_kind_changed)
        self.history_action.currentIndexChanged.connect(lambda _:self.refresh_history())
        self.history_dates.toggled.connect(lambda _:self.refresh_history())
        self.history_start.dateChanged.connect(lambda _:self.history_dates.isChecked() and self.refresh_history())
        self.history_end.dateChanged.connect(lambda _:self.history_dates.isChecked() and self.refresh_history())
        self.history_rows=[];self._add_page(content)

    def refresh_history_actions(self):
        if not hasattr(self,'history_action'):return
        kind='' if self.history_kind.currentIndex()==0 else self.history_kind.currentData()
        selected=self.history_action.currentData()
        self.history_action.blockSignals(True)
        try:
            self.history_action.clear();self.history_action.addItem(tr('Барлық әрекет'),'')
            for name in self.history.actions(self.token,kind):self.history_action.addItem(tr(name),name)
            index=self.history_action.findData(selected)
            self.history_action.setCurrentIndex(max(0,index))
        finally:self.history_action.blockSignals(False)

    def _translate_history_actions(self):
        for index in range(self.history_action.count()):
            source = self.history_action.itemData(index) or 'Барлық әрекет'
            self.history_action.setItemText(index, tr(source))

    def history_kind_changed(self, _=None):
        if not self._account_ready:return
        try:self.refresh_history_actions();self.refresh_history()
        except Exception as exc:self.error(exc)

    def clear_history_filters(self):
        for w in (self.history_kind,self.history_action,self.history_dates):w.blockSignals(True)
        try:
            self.history_query.clear();self.history_kind.setCurrentIndex(0)
            self.history_action.setCurrentIndex(0);self.history_dates.setChecked(False)
        finally:
            for w in (self.history_kind,self.history_action,self.history_dates):w.blockSignals(False)
        self.refresh_history_actions();self.refresh_history()

    def refresh_history(self):
        if not hasattr(self,'history_table'):return
        try:
            kind='' if self.history_kind.currentIndex()==0 else self.history_kind.currentData()
            start=self.history_start.date().toString('yyyy-MM-dd') if self.history_dates.isChecked() else ''
            end=self.history_end.date().toString('yyyy-MM-dd') if self.history_dates.isChecked() else ''
            self.history_rows=self.history.search(self.token,self.history_query.text(),kind,start,end,action=self.history_action.currentData() or '')
            self.history_detail.clear()
            set_rows(self.history_table,[[r['time'],r['kind'],r['action'],r['actor'],r['details']] for r in self.history_rows],[r['ref'] for r in self.history_rows])
            self.history_count.setText(f'{len(self.history_rows)} жазба көрсетілді. Барлық пайдаланушының тарихынан іздеуге сәйкес келетін соңғы 300 жазба қамтылады.')
        except Exception as exc:self.error(exc)

    def _selected_history(self):
        row=self.history_table.currentRow()
        if row<0 or not self.history_table.item(row,0):return None
        ref=self.history_table.item(row,0).data(Qt.ItemDataRole.UserRole)
        return next((r for r in self.history_rows if r['ref']==ref),None)

    def history_selection(self):
        r=self._selected_history()
        if r:self.history_detail.setPlainText('\n'.join([r['time'],tr(r['kind'])+' · '+tr(r['action']),r['actor'],r['details']]))

    def open_history_result(self):
        r=self._selected_history()
        if not r:self.notify('Алдымен тарих жазбасын таңдаңыз.');return
        if not r['ref'].startswith('analysis:'):
            self.show_text('Әрекет туралы мәлімет','\n'.join(str(v) for v in r.values()));return
        try:
            snapshot=self.history.analysis(self.token,int(r['ref'].split(':')[1]))
            dialog=QDialog(self);dialog.setWindowTitle('Сақталған талдау · '+snapshot['kind'])
            available=self.screen().availableGeometry()
            dialog.resize(min(1050,available.width()-60),min(800,available.height()-80))
            layout=QVBoxLayout(dialog)
            layout.addWidget(label(snapshot['title'],'section',True))
            layout.addWidget(label(f"{snapshot['happened_at']} · бұл ағымдағы база емес, есептеу сәтінің көшірмесі.",'muted',True))
            data=snapshot['results'];t=table(['Нөмір','Жабдық','Ұсыныс / рейтинг','Ұпай'], translated_columns=(2,))
            if snapshot['kind']=='ЖИ':
                records=data
                rows=[[v['inventory_no'],v['name'],v['label'],round(v['priority_score'],2)] for v in records]
            else:
                records=data.get('ranking',[])
                rows=[[v['inventory_no'],v['name'],v['rank'],round(v['score'],4)] for v in records]
            t.setMinimumHeight(150);layout.addWidget(t)
            detail=QTextEdit();detail.setReadOnly(True);detail.setMinimumHeight(220);layout.addWidget(detail,1)
            def selected_result():
                item=t.item(t.currentRow(),0)
                if item is None:
                    detail.setPlainText(tr('Бұл талдауда жабдық нәтижелері жоқ.'));return
                record=records[item.data(Qt.ItemDataRole.UserRole)]
                detail.setHtml(prediction_html(record,translate=tr) if snapshot['kind']=='ЖИ' else ranking_html(data,record,translate=tr))
            t.itemSelectionChanged.connect(selected_result)
            set_rows(t,rows,list(range(len(records))))
            layout.addWidget(button('Жабу',dialog.accept));dialog.exec()
        except Exception as exc:self.error(exc)

    def export_history(self):
        path,_=QFileDialog.getSaveFileName(self,tr('Тарих CSV'),'AIU_history.csv','CSV (*.csv)')
        if not path:return
        try:
            self.accounts.require(self.token,admin=True)
            self.history.export_csv(self.token,path,self.history_rows)
            self.notify('Көрсетілген тарих CSV файлына сақталды.')
        except Exception as exc:self.error(exc)

    def _capture_inputs(self,kind):
        inputs={'assets':self.db.list_assets(),'evaluation_date':date.today().isoformat(),
                'model_sha256':hashlib.sha256((self.project_dir/'models'/'maintenance_tree.json').read_bytes()).hexdigest()}
        if kind=='TOPSIS':
            inputs['weights']={k:w.value() for k,w in self.weight_inputs.items()}
            inputs['budget']=self.budget.value() if self.use_budget.isChecked() else None
        self._analysis_inputs[kind]=inputs

    def run_ai(self):
        if self.workers:self.notify('Алдыңғы операция аяқталмаған.');return
        self._capture_inputs('ЖИ');super().run_ai()

    def calculate_decisions(self):
        if self.workers:self.notify('Алдыңғы операция аяқталмаған.');return
        self._capture_inputs('TOPSIS');super().calculate_decisions()

    def render_ai(self,results):
        super().render_ai(results)
        self._save_result('ЖИ',results)

    def render_decisions(self,result):
        super().render_decisions(result)
        self._save_result('TOPSIS',result)

    def _save_result(self,kind,result):
        inputs=self._analysis_inputs.pop(kind,None)
        if inputs is not None:
            count=len(inputs['assets'])
            self.history.save_analysis(self.token,kind,f'{count} жабдық · {kind} нәтижесі',inputs,result)
            self.notify(f'{kind} нәтижесі «Әрекеттер тарихы» бөліміне сақталды.')

    def error(self, exc):
        # The next click after expiry should return to login, not show repeated
        # SQL warnings or leave another account's data available in dialogs.
        if hasattr(self,'_account_ready') and self._account_ready:
            try:self.accounts.require(self.token,admin=True)
            except AccountError:
                self.check_session();return
        super().error(exc)

    def logout(self):
        if self.workers:self.notify('Ағымдағы әрекет аяқталғаннан кейін шығыңыз.');return
        self._return_to_login=True
        self.close()

    def _dialogs_busy(self):
        return any(dialog.worker is not None for dialog in self.findChildren(AsyncDialog))

    def check_session(self):
        try:self.accounts.require(self.token,admin=True)
        except AccountError:
            self._expired=True;self._return_to_login=True;self.centralWidget().setEnabled(False)
            for dialog in self.findChildren(QDialog):
                dialog.setEnabled(False)
                if not getattr(dialog,'worker',None):dialog.reject()
            if not self.workers and not self._dialogs_busy():self.close()

    def closeEvent(self,event):
        if self._session_closed:
            event.accept()
            return
        if self._dialogs_busy():
            event.ignore();return
        if self._expired:
            if self.workers:event.ignore();return
            event.accept()
        else:
            super().closeEvent(event)
        if event.isAccepted():
            self._session_closed=True
            if hasattr(self,'session_timer'):self.session_timer.stop()
            self.accounts.logout(self.token)
            self.ai_results=[];self.decision_result=None
            self.history_rows=[];self._analysis_inputs.clear()
            for widget in self.findChildren(QLineEdit):
                if widget.echoMode()==QLineEdit.EchoMode.Password:widget.clear()
            self.hide()
            self.sessionClosed.emit(self._return_to_login)
        else:self._return_to_login=False
