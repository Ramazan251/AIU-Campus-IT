"""Client ticket workspace and equipment catalog captions."""

_CAPTIONS = {
    "Кабинет дизайнын өзгерту": ("Изменить оформление кабинета", "Change workspace appearance"),
    "Кабинет дизайны сақталды.": ("Оформление кабинета сохранено.", "Workspace appearance saved."),
    "Тақырыпты, бөлмені және сипаттаманы толтырыңыз.": ("Заполните тему, аудиторию и описание.", "Enter a subject, room and description."),
    "Жабдық тіркелген бөлмелер": ("Аудитории с оборудованием", "Rooms with equipment"),
    "Жабдық саны": ("Количество оборудования", "Equipment count"),
    "Бөлме жабдығын ашу": ("Открыть оборудование аудитории", "View room equipment"),
    "Барлық бөлме": ("Все аудитории", "All rooms"),
    "Жабдық саны — {assets}  ·  Бөлме саны — {rooms}": (
        "Оборудование — {assets}  ·  Аудитории — {rooms}", "Equipment items — {assets}  ·  Rooms — {rooms}",
    ),
    "Шолу": ("Обзор", "Overview"),
    "Кампустың IT көмегі": ("ИТ-поддержка кампуса", "Campus IT support"),
    "Аудиториядағы ақауды хабарлаңыз немесе жабдықты каталогтан таңдаңыз.": (
        "Сообщите о проблеме в аудитории или выберите оборудование из каталога.",
        "Report a problem in a room or choose equipment from the catalog.",
    ),
    "Жабдықты табу": ("Найти оборудование", "Find equipment"),
    "Соңғы өтінімдерім": ("Мои последние заявки", "My recent tickets"),
    "Өтінімді ашу": ("Открыть заявку", "Open ticket"),
    "Бірінші өтініміңізді жібергенде оның күйі осында көрсетіледі.": (
        "Здесь появится статус вашей первой заявки.", "Your first ticket and its status will appear here.",
    ),
    "Жабдықтар каталогы": ("Каталог оборудования", "Equipment catalog"),
    "Кампус жабдықтары": ("Оборудование кампуса", "Campus equipment"),
    "Жабдықты атауы, нөмірі немесе бөлмесі бойынша іздеу": (
        "Поиск по названию, номеру или аудитории", "Search by name, inventory number or room",
    ),
    "Жабдық табылмады. Іздеуді немесе сүзгіні өзгертіңіз.": (
        "Оборудование не найдено. Измените запрос или фильтр.", "No equipment found. Change the search or filters.",
    ),
    "Осы жабдыққа өтінім беру": ("Создать заявку на это оборудование", "Report an issue with this equipment"),
    "Өтінімді нөмірі, тақырыбы немесе бөлмесі бойынша іздеу": (
        "Поиск по номеру, теме или аудитории", "Search by ticket number, subject or room",
    ),
    "Өтінім туралы": ("Данные заявки", "Ticket details"),
    "Өтінімге қосымша мәлімет жазыңыз": ("Добавьте сообщение к заявке", "Add a message to this ticket"),
    "Хабарлама жіберу": ("Отправить сообщение", "Send message"),
    "Хат алмасу және тарих": ("Переписка и история", "Messages and history"),
    "Бөлме бойынша": ("Заявка по аудитории", "Room issue"),
    "Каталогтан таңдау": ("Выбрать из каталога", "Choose from catalog"),
    "Таңдауды алып тастау": ("Убрать выбор", "Remove selection"),
    "Өтінім аяқталды": ("Заявка закрыта", "Ticket closed"),
    "Хабарлама жіберілді.": ("Сообщение отправлено.", "Message sent."),
    "Іздеу шартына сай өтінім жоқ.": ("Нет заявок по заданным условиям.", "No tickets match these filters."),
    "Аяқталған өтінімге хабарлама қосу мүмкін емес.": (
        "К закрытой заявке нельзя добавить сообщение.", "This ticket is closed to new messages.",
    ),
    "Хабарлама": ("Сообщение", "Message"),
    "Өтінім ашылды.": ("Заявка открыта.", "Ticket opened."),
    "{previous} → {current}; орындаушы: {assignee}; маңыздылық: {priority}; пайдалануды бұғаттайды: {blocked}.": (
        "{previous} → {current}; исполнитель: {assignee}; приоритет: {priority}; блокирует использование: {blocked}.",
        "{previous} → {current}; assignee: {assignee}; priority: {priority}; blocks use: {blocked}.",
    ),
    "иә": ("да", "yes"),
    "жоқ": ("нет", "no"),
}

RU = {source: translations[0] for source, translations in _CAPTIONS.items()}
EN = {source: translations[1] for source, translations in _CAPTIONS.items()}
TEMPLATES = {}
EN_TEMPLATES = {}
