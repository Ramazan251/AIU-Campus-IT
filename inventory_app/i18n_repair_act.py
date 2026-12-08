"""Service completion form and print preview captions."""

_TEXT = {
    "Өтінімді аяқтау үшін жұмысты орындаған маманның аты-жөнін жазыңыз.": (
        "Чтобы закрыть заявку, укажите, кто выполнил работу.",
        "Enter the name of the person who did the work before closing the ticket.",
    ),
    "Сақтап, актіні ашу": ("Сохранить и открыть акт", "Save and open certificate"),
    "Орындалған жұмыс актісі": ("Акт выполненных работ", "Work completion certificate"),
    "Астана халықаралық университеті": ("Международный университет Астана", "Astana International University"),
    "Өтінім деректері": ("Сведения о заявке", "Ticket details"),
    "Ашылған күні": ("Дата открытия", "Opened"),
    "Орындалған күні": ("Дата выполнения", "Completed"),
    "Өтінімді аяқтаған": ("Заявку закрыл(а)", "Closed by"),
    "Жабдық және орналасқан жері": ("Оборудование и расположение", "Equipment and location"),
    "Жабдық көрсетілмеген": ("Оборудование не указано", "Equipment not specified"),
    "Ақаудың сипаттамасы": ("Описание неисправности", "Reported issue"),
    "Орындалған жұмыс": ("Выполненные работы", "Work performed"),
    "Жұмысты орындаған": ("Работу выполнил(а)", "Performed by"),
    "Жұмысты қабылдаған": ("Работу принял(а)", "Accepted by"),
    "Қол қою": ("Подписи", "Sign-off"),
    "Қолы": ("Подпись", "Signature"),
    "Тіркелмеген": ("Не зафиксировано", "Not recorded"),
    "Акт тек аяқталған өтінімге беріледі.": ("Акт доступен только для завершённой заявки.", "A certificate is available only for a completed ticket."),
    "Акт тек аяқталған өтінімге қолжетімді.": ("Акт доступен только для завершённой заявки.", "A certificate is available only for a completed ticket."),
    "Актінің сақталған деректері жарамсыз.": ("Сохранённые данные акта повреждены.", "The saved certificate data is invalid."),
    "Бар PDF файлын ауыстыру керек пе?": ("Заменить существующий PDF-файл?", "Replace the existing PDF file?"),
    "Актіні басып шығару": ("Печать акта", "Print certificate"),
    "PDF-ке сақтау": ("Сохранить в PDF", "Save as PDF"),
    "Алдыңғы бет": ("Предыдущая страница", "Previous page"),
    "Келесі бет": ("Следующая страница", "Next page"),
    "Акт сақталды.": ("Акт сохранён.", "Certificate saved."),
    "Акт басып шығаруға жіберілді.": ("Акт отправлен на печать.", "Certificate sent to the printer."),
    "PDF файлын сақтау мүмкін болмады.": ("Не удалось сохранить PDF.", "Could not save the PDF."),
    "Баспа құрылғысы бетті қабылдамады.": ("Печатающее устройство не приняло страницу.", "The print device could not accept the page."),
}

RU = {source: pair[0] for source, pair in _TEXT.items()}
EN = {source: pair[1] for source, pair in _TEXT.items()}
TEMPLATES = {}
EN_TEMPLATES = {}
