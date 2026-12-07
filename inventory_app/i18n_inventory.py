"""Inventory reconciliation messages shown in the scan preview."""

_CAPTIONS = (
    ("Орын мен жауапты тұлға автоматты өзгермейді; өткізу әрекетін бөлек орындаңыз.",
     "Чтобы изменить место или ответственного, оформите перемещение отдельно.",
     "Record a transfer separately to change the location or custodian."),
    ("Сәйкестік белгісіз", "Совпадение не установлено", "Match unknown"),
    ("Штрихкод, инвентарлық және сериялық нөмір көрсетілмеген.",
     "Штрихкод, инвентарный и серийный номера отсутствуют.", "No barcode, inventory number or serial number was supplied."),
    ("Сәйкестік екіұшты", "Неоднозначное совпадение", "Ambiguous match"),
    ("Тізілімде қайталанған идентификатор бар.", "В реестре есть повторяющийся идентификатор.", "An identifier appears more than once in the register."),
    ("Идентификаторлар қайшы", "Противоречивые идентификаторы", "Conflicting identifiers"),
    ("Штрихкод, инвентарлық немесе сериялық нөмірлер бөлек жабдықтарға тиесілі. Қолмен тексеріңіз.",
     "Идентификаторы принадлежат разным устройствам. Проверьте их вручную.",
     "The identifiers belong to different devices. Check them manually."),
    ("Тізілімде жоқ", "Отсутствует в реестре", "Missing from register"),
    ("Бір идентификаторға қайшы бақылау жолдары берілген. Қолмен тексеріңіз.",
     "Одному идентификатору соответствуют противоречащие друг другу записи. Проверьте их вручную.",
     "Conflicting observations share the same identifier. Check them manually."),
    ("Айырмашылық: орналасуы. Тізілім автоматты өзгертілген жоқ.",
     "Расхождение в местоположении. Запись в реестре сохранена без изменений.",
     "The location differs. The register entry is unchanged."),
    ("Айырмашылық: есептен шығару күйі. Тізілім автоматты өзгертілген жоқ.",
     "Расхождение в статусе списания. Запись в реестре сохранена без изменений.",
     "The retirement status differs. The register entry is unchanged."),
    ("Айырмашылық: орналасуы, есептен шығару күйі. Тізілім автоматты өзгертілген жоқ.",
     "Расхождение в местоположении и статусе списания. Запись в реестре сохранена без изменений.",
     "The location and retirement status differ. The register entry is unchanged."),
    ("CSV немесе сканер тек осы тексеруде байқалған құрылғыларды көрсетеді. Бақыланбаған жабдық жоғалды деген қорытынды жасалмайды.",
     "CSV и сканер показывают устройства, обнаруженные при этой проверке. Отсутствие сканирования не означает утрату.",
     "The CSV or scanner shows the devices observed during this check. An unobserved device may still be present."),
)

_PATTERNS = (
    ("Есептен шығарылған {count} жазба күтілетін құрылғылар санынан алынды.",
     "Списанных записей исключено из ожидаемого количества устройств: {count}.",
     "Retired records excluded from the expected device count: {count}."),
    ("Тізілімдегі {field} нөмір қайталанады: {identifier}. Автоматты сәйкестік қолданылмады.",
     "В реестре повторяется {field}: {identifier}. Требуется ручная сверка.",
     "Duplicate {field} in the register: {identifier}. Manual matching is required."),
    ("Берілген идентификаторлар бір жабдықтың тіркелген кодтарына сәйкес емес: {fields}. Қолмен тексеріңіз.",
     "Идентификаторы не совпадают с кодами одного устройства: {fields}. Проверьте их вручную.",
     "These identifiers do not match the recorded codes of one device: {fields}. Check them manually."),
    ("Қайшы бақылаулар: {field}={identifier}, {count} жол.",
     "Противоречивые наблюдения: {field}={identifier}, строк: {count}.",
     "Conflicting observations: {field}={identifier}, rows: {count}."),
    ("Қайталанған бірдей бақылау: {field}={identifier}, {count} жол.",
     "Повторяющееся наблюдение: {field}={identifier}, строк: {count}.",
     "Duplicate observation: {field}={identifier}, rows: {count}."),
    ("{inventory}: бір жабдық бірнеше бақылаумен сәйкестенді; артық жол есептелмеді.",
     "{inventory}: несколько наблюдений совпали с одним устройством. Лишняя строка пропущена.",
     "{inventory}: several observations matched one device. The extra row was skipped."),
)

RU = {source: ru for source, ru, en in _CAPTIONS}
EN = {source: en for source, ru, en in _CAPTIONS}
TEMPLATES = {source: ru for source, ru, en in _PATTERNS}
EN_TEMPLATES = {source: en for source, ru, en in _PATTERNS}
