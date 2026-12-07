"""Self-contained pages for the equipment QR service."""

from html import escape


STYLE = """
:root {color-scheme:light; font:16px/1.5 system-ui,"Segoe UI",sans-serif; color:#192d43; background:#f1f5f9}
* {box-sizing:border-box}
body {margin:0}
header {background:#14293f;color:white}
.brand,main {max-width:37rem;margin:auto}
.brand {display:flex;align-items:center;gap:.7rem;padding:1.05rem 1.15rem;font-weight:700}
.mark {display:inline-grid;place-items:center;background:#3168d6;color:white;border-radius:.55rem;width:2.6rem;height:2.3rem;font-size:.9rem}
main {padding:1.25rem 1rem 2.5rem}
section {background:white;padding:1.25rem;border-radius:1rem;border:1px solid #d7e1ea;margin-bottom:1rem}
h1,h2,p,dl {margin:0}
h1 {font-size:clamp(1.45rem,5.5vw,2rem);line-height:1.18;overflow-wrap:anywhere}
h2 {font-size:1.25rem;margin-bottom:1rem}
dl {display:grid;grid-template-columns:minmax(6rem,auto) 1fr;gap:.35rem 1rem;margin-top:1rem}
dt,.hint {color:#52677a}
dd {margin:0;font-weight:600;overflow-wrap:anywhere}
label {display:block;font-weight:650;margin:.9rem 0 .4rem}
textarea,input[type=file] {font:inherit;width:100%;border:1px solid #aebccd;border-radius:.6rem;padding:.7rem;background:white;color:inherit}
textarea {resize:vertical;min-height:6rem}
.check {display:flex;align-items:center;gap:.55rem;font-weight:500}
.check input {width:1.15rem;height:1.15rem;accent-color:#235ac8}
.hint {font-size:.875rem;margin-top:.35rem}
button,.link {display:block;width:100%;font:inherit;font-weight:650;color:white;background:#235ac8;border:0;border-radius:.6rem;padding:.8rem 1rem;margin-top:1.1rem;text-align:center;text-decoration:none;cursor:pointer}
button:focus-visible,.link:focus-visible,input:focus-visible,textarea:focus-visible {outline:3px solid #358de0;outline-offset:2px}
.notice {margin:.3rem 0 .8rem;color:#8b2934;font-weight:600}
.good {font-weight:700;color:#117764;margin:1rem 0 .35rem}
"""


# Page copy and submission errors only. Equipment fields and reports are user data.
_COPY = {
    "Түгендеу №": ("Инвентарный №", "Inventory number"),
    "Орналасуы": ("Местоположение", "Location"),
    "Санаты": ("Категория", "Category"),
    "Ақау туралы хабарлау": ("Сообщить о неисправности", "Report an issue"),
    "Қандай мәселе байқалды?": ("Какую проблему вы заметили?", "What problem did you notice?"),
    "Мысалы, компьютердің экраны қосылмайды": ("Например, экран компьютера не включается", "For example, the computer screen will not turn on"),
    "Жабдықты пайдалану мүмкін емес": ("Оборудованием невозможно пользоваться", "The equipment cannot be used"),
    "Фото тіркеу": ("Прикрепить фото", "Attach a photo"),
    "Қалауыңыз бойынша · JPEG немесе PNG · 12 МБ дейін": ("Необязательно · JPEG или PNG · до 12 МБ", "Optional · JPEG or PNG · up to 12 MB"),
    "Өтінімді жіберу": ("Отправить заявку", "Submit report"),
    "Өтінім қабылданды": ("Заявка принята", "Report received"),
    "Ақау IT қызметінің өтінімдер тізіміне қосылды.": ("Заявка добавлена в список обращений ИТ-службы.", "Your report has been added to the IT team's ticket list."),
    "Жабдыққа оралу": ("Вернуться к оборудованию", "Back to equipment"),
    "Қызмет уақытша қолжетімсіз": ("Сервис временно недоступен", "Service temporarily unavailable"),
    "Кейінірек қайталап көріңіз.": ("Попробуйте позже.", "Please try again later."),
    "Жабдық табылмады": ("Оборудование не найдено", "Equipment not found"),
    "Жабдық табылмады.": ("Оборудование не найдено.", "Equipment not found."),
    "Жабдықтағы QR-кодты қайта сканерлеңіз.": ("Отсканируйте QR-код на оборудовании ещё раз.", "Scan the QR code on the equipment again."),
    "Өтінім расталмады": ("Заявку не удалось подтвердить", "Could not verify the report"),
    "QR-кодты қайта сканерлеңіз.": ("Отсканируйте QR-код ещё раз.", "Scan the QR code again."),
    "Өтінім оқылмады": ("Не удалось прочитать заявку", "Could not read the report"),
    "Форманы қайта ашып көріңіз.": ("Откройте форму ещё раз.", "Open the form again."),
    "Форманың уақыты аяқталды. Өтінімді қайта жіберіңіз.": ("Срок действия формы истёк. Отправьте заявку ещё раз.", "The form has expired. Submit the report again."),
    "Форма деректері оқылмады.": ("Не удалось прочитать данные формы.", "Could not read the form data."),
    "Форма толық жіберілмеді.": ("Форма отправлена не полностью.", "The form submission was incomplete."),
    "Формада артық өрістер бар.": ("В форме слишком много полей.", "The form contains too many fields."),
    "Форма өрісі оқылмады.": ("Не удалось прочитать поле формы.", "Could not read a form field."),
    "Форма өрісі қате.": ("Недопустимое поле формы.", "Invalid form field."),
    "Көлемі 12 МБ дейінгі фотоны таңдаңыз.": ("Выберите фото размером до 12 МБ.", "Choose a photo no larger than 12 MB."),
    "Мәтін тым ұзын.": ("Слишком длинный текст.", "The text is too long."),
    "Мәтіннің кодталуы қате.": ("Неверная кодировка текста.", "Invalid text encoding."),
    "JPEG немесе PNG форматындағы фотоны таңдаңыз.": ("Выберите фото в формате JPEG или PNG.", "Choose a JPEG or PNG photo."),
    "Фото оқылмады немесе өлшемі тым үлкен.": ("Не удалось прочитать фото или его размеры слишком велики.", "The photo could not be read or its dimensions are too large."),
    "Фото ашылмады. Басқа файлды таңдаңыз.": ("Не удалось открыть фото. Выберите другой файл.", "Could not open the photo. Choose another file."),
    "Фото өңделмеді.": ("Не удалось обработать фото.", "Could not process the photo."),
    "Өтінім толық жіберілмеді.": ("Заявка отправлена не полностью.", "The report submission was incomplete."),
    "Ақау сипаттамасын 1–4000 таңбамен енгізіңіз.": ("Опишите неисправность, используя от 1 до 4000 символов.", "Describe the issue in 1–4000 characters."),
    "Өтінім нөмірі жарамсыз.": ("Неверный номер заявки.", "Invalid report number."),
    "Сипаттама немесе өтінім нөмірі жарамсыз.": ("Недопустимое описание или номер заявки.", "Invalid description or report number."),
    "Жабдық күйі дұрыс емес.": ("Некорректное состояние оборудования.", "Invalid equipment status."),
    "Фотосурет жарамсыз.": ("Недопустимое фото.", "Invalid photo."),
}


def _translator(language):
    if language in ("ru", "en"):
        index = 0 if language == "ru" else 1
        return lambda text: _COPY[text][index] if text in _COPY else text
    return str


def document(title, body, language="kk"):
    language = language if language in ("ru", "en") else "kk"
    return f"""<!doctype html><html lang="{language}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)} · Campus IT</title><style>{STYLE}</style></head>
<body><header><div class="brand"><span class="mark">AIU</span>Campus IT</div></header>
<main>{body}</main></body></html>""".encode("utf-8")


def asset_page(asset, path, form_token, description="", error="", blocks_use=False, *, language="kk"):
    t = _translator(language)
    fields = (("Түгендеу №", "inventory_no"), ("Орналасуы", "location"), ("Санаты", "category"))
    details = "".join(f"<dt>{t(label)}</dt><dd>{escape(str(asset[key]))}</dd>"
                      for label, key in fields if asset.get(key))
    notice = f'<p role="alert" class="notice">{escape(t(error))}</p>' if error else ""
    return document(str(asset["name"]), f"""
<section><h1>{escape(str(asset['name']))}</h1><dl>{details}</dl></section>
<section><h2>{t('Ақау туралы хабарлау')}</h2>
{notice}
<form method="post" action="{path}" enctype="multipart/form-data">
<input type="hidden" name="form" value="{form_token}">
<label for="description">{t('Қандай мәселе байқалды?')}</label>
<textarea id="description" name="description" required maxlength="4000" rows="4"
 placeholder="{t('Мысалы, компьютердің экраны қосылмайды')}">{escape(description)}</textarea>
<label class="check"><input type="checkbox" name="blocks_use" value="1"{" checked" if blocks_use else ""}>{t('Жабдықты пайдалану мүмкін емес')}</label>
<label for="photo">{t('Фото тіркеу')}</label>
<input type="file" id="photo" name="photo" accept="image/jpeg,image/png" aria-describedby="photo-hint">
<p class="hint" id="photo-hint">{t('Қалауыңыз бойынша · JPEG немесе PNG · 12 МБ дейін')}</p>
<button type="submit">{t('Өтінімді жіберу')}</button></form></section>""", language)


def receipt_page(ticket_id, path, *, language="kk"):
    t = _translator(language)
    title = t("Өтінім қабылданды")
    return document(title, f"""
<section><h1>{title}</h1><p class="good">IT-{ticket_id:04d}</p>
<p>{t('Ақау IT қызметінің өтінімдер тізіміне қосылды.')}</p>
<a class="link" href="{path}">{t('Жабдыққа оралу')}</a></section>""", language)


def message_page(title, message, *, language="kk"):
    t = _translator(language)
    title = t(title)
    return document(title, f"<section><h1>{escape(title)}</h1><p>{escape(t(message))}</p></section>", language)
