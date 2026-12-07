"""Desktop captions for the machine-learning and budget explanations."""

# Keep the Kazakh source alongside both translations so each explanation can be reviewed as a unit.
_MESSAGES = (
    (
        "Сақталған ұсыныстың қолжетімді есеп деректері төменде берілген.",
        "Доступные данные расчёта для сохранённой рекомендации приведены ниже.",
        "The available calculations for this saved recommendation are shown below.",
    ),
    (
        "Есептің санат ұпайлары мен көбейтінділері бұл нәтижеде сақталмаған.",
        "В этом результате не сохранились баллы категорий и их взвешенные значения.",
        "The class scores and their weighted contributions were not saved with this result.",
    ),
    (
        "Көрсеткіш",
        "Показатель",
        "Feature",
    ),
    (
        "Бастапқы → қолданылған",
        "Исходное → использованное значение",
        "Original → applied value",
    ),
    (
        "Дерек көзі және әсері",
        "Источник данных и роль в расчёте",
        "Data source and use",
    ),
    (
        "Критерий / бағыты",
        "Критерий / направление",
        "Criterion / direction",
    ),
    (
        "Нақты мән",
        "Исходное значение",
        "Raw value",
    ),
    (
        "Салмақ",
        "Вес",
        "Weight",
    ),
    (
        "Нормалау → салмақтау",
        "Нормированное → взвешенное значение",
        "Normalized → weighted value",
    ),
    (
        "Басымдық",
        "Приоритет",
        "Priority",
    ),
    (
        "Бағалау күні",
        "Дата оценки",
        "Assessment date",
    ),
    (
        "Бұл — техникалық маман тексеретін ұсыныс. Жабдықтың күйі немесе бюджет осы талдаудан автоматты өзгермейді.",
        "Рекомендацию должен проверить технический специалист. Состояние оборудования и бюджет автоматически не меняются.",
        "A technician should review this recommendation. The analysis does not automatically change the equipment status or budget.",
    ),
    (
        "Қандай деректер қолданылды?",
        "Какие данные использованы?",
        "Which inputs were used?",
    ),
    (
        "Кіріс — жабдық карточкасына енгізілген деректер. Бұл талдау құрылғыдан автоматты өлшем алмайды. Жас сатып алу күні мен бағалау күнінің айырмасынан (күн / 365,25) есептеледі.",
        "Для анализа используются данные из карточки оборудования. Программа не снимает показания с устройства автоматически. Возраст в годах равен числу дней от даты покупки до даты оценки, делённому на 365,25.",
        "The inputs come from the equipment record. This analysis does not take live measurements from the device. Age in years is the number of days between purchase and assessment divided by 365.25.",
    ),
    (
        "Бастапқы мәні мен дерек көзі сақталмаған",
        "Исходное значение и источник данных не сохранились",
        "Original value and data source unavailable",
    ),
    (
        "Модель қандай шарттарды тексерді?",
        "Какие условия проверила модель?",
        "Which conditions did the model check?",
    ),
    (
        "Ұсыныс неліктен осы санатқа түсті?",
        "Почему выбрана эта категория?",
        "Why did the model choose this class?",
    ),
    (
        "Оқу санаты",
        "Категория обучения",
        "Training class",
    ),
    (
        "Мысал саны / үлесі",
        "Число примеров / доля",
        "Example count / share",
    ),
    (
        "Оқу ұпайы",
        "Балл категории",
        "Class score",
    ),
    (
        "Басымдық ұпайы қалай есептелді?",
        "Как рассчитан балл приоритета?",
        "How was the priority score calculated?",
    ),
    (
        "Әр санаттың жапырақтағы үлесі оның оқу ұпайына көбейтіліп, нәтижелер қосылады.",
        "Доля каждой категории в листе умножается на её балл, затем полученные значения складываются.",
        "The model multiplies each class’s share in the leaf by its class score, then adds the results.",
    ),
    (
        "Бұл ұпай TOPSIS салыстыруына кіріс болады. TOPSIS орны мен бюджетке енуі бөлек есептеледі.",
        "Этот балл используется в сравнении по TOPSIS. Место в рейтинге и включение в бюджетный план рассчитываются отдельно.",
        "This score is an input to TOPSIS. The ranking and the budget decision are calculated separately.",
    ),
    (
        "Модель қайдан алынған?",
        "Откуда взята модель?",
        "Where does the model come from?",
    ),
    (
        "Модельдің шектеуі",
        "Ограничение модели",
        "Model limitation",
    ),
    (
        "Неге есепке кірмеді?",
        "Причина исключения",
        "Reason for exclusion",
    ),
    (
        "TOPSIS орны",
        "Место в рейтинге TOPSIS",
        "TOPSIS rank",
    ),
    (
        "Ұпайы",
        "Балл",
        "Score",
    ),
    (
        "TOPSIS осы тізімдегі жабдықтарды салыстырады. Ұпай ақау ықтималдығын көрсетпейді; тізім немесе салмақ өзгерсе, орын да өзгеруі мүмкін.",
        "TOPSIS сравнивает оборудование в этом списке. Балл не отражает вероятность отказа. Изменение состава списка или весов может изменить место в рейтинге.",
        "TOPSIS compares the equipment in this list. The score does not measure the probability of failure. Changing the list or the weights can change the ranking.",
    ),
    (
        "Қандай критерийлер мен салмақтар қолданылды?",
        "Какие критерии и веса использованы?",
        "Which criteria and weights were used?",
    ),
    (
        "Орын қалай анықталды?",
        "Как рассчитано место в рейтинге?",
        "How was the rank determined?",
    ),
    (
        "Жақсы идеалға қашықтық",
        "Расстояние до лучшей альтернативы (идеала)",
        "Distance to the ideal best",
    ),
    (
        "нашар идеалға қашықтық",
        "расстояние до худшей альтернативы (антиидеала)",
        "distance to the ideal worst",
    ),
    (
        "Салыстырылатын айырмашылық жоқ: бейтарап <b>0,5</b> ұпайы берілді.",
        "У сравниваемых вариантов нет различий. Присвоен нейтральный балл <b>0,5</b>.",
        "The alternatives are indistinguishable on these criteria. Each receives a neutral score of <b>0.5</b>.",
    ),
    (
        "Неге бюджет жоспарына енді немесе енбеді?",
        "Почему оборудование включено в бюджетный план или отложено?",
        "Why was this equipment included in the budget plan or deferred?",
    ),
    (
        "Шартта қолданылды",
        "Использован в условии",
        "Used in a decision",
    ),
    (
        "Осы жолда шарт болған жоқ",
        "На этом пути не проверялся",
        "Unused on this decision path",
    ),
    (
        "Төмендегі шарттар ретімен орындалып, бір шешім жапырағына жеткізді. Бұлар модель оқыту кезінде тапқан шектер; қолданушы бекіткен норматив емес.",
        "Проверка этих условий по порядку привела к одному листу дерева. Пороговые значения определены при обучении модели. Пользователь их не задавал.",
        "The model checked these conditions in order to reach a leaf. It learned the thresholds during training. They are not user-defined limits.",
    ),
    (
        "Жапырақтағы оқу мысалдарының саны сақталмаған. Үлестер нақты ақау ықтималдығы емес.",
        "Число обучающих примеров в листе не сохранилось. Доли не показывают вероятность отказа оборудования.",
        "The number of training examples in the leaf was not saved. The shares do not measure the probability of equipment failure.",
    ),
    (
        "Жапырақтағы үлесі",
        "Доля в листе",
        "Share in leaf",
    ),
    (
        "Жоспарға енгізілді",
        "Включено в план",
        "Included in plan",
    ),
    (
        "Кейінге қалдырылды",
        "Отложено",
        "Deferred",
    ),
    (
        "Осы салыстырудағы ЖИ бағасының негізі",
        "Как получена оценка ИИ для этого сравнения",
        "How the AI score was calculated for this comparison",
    ),
    (
        "шарт орындалды",
        "условие выполнено",
        "condition met",
    ),
    (
        "Ағаштың түбірі — жапырақ; жеке шек тексерілген жоқ.",
        "Корень дерева является листом. Пороговые значения не проверялись.",
        "The root of the tree is a leaf. No thresholds were tested.",
    ),
    (
        "Бұл ескі нәтижеде шешім жолы сақталмаған. Ағымдағы деректермен жаңа талдау жасауға болады.",
        "В старом результате путь решения не сохранился. Чтобы увидеть путь, повторите анализ по текущим данным.",
        "The decision path was not saved with this older result. Run the analysis again with current data to see the path.",
    ),
    (
        "Дерек сапасын тексеріңіз",
        "Проверьте качество данных",
        "Check data quality",
    ),
    (
        "Бұрын сақталған түсіндірме",
        "Сохранённое ранее объяснение",
        "Previously saved explanation",
    ),
    (
        "Жоғары мән басым",
        "Чем выше значение, тем выше приоритет",
        "Higher values have priority",
    ),
    (
        "Төмен баға тиімді",
        "Чем ниже стоимость, тем лучше",
        "Lower cost is preferred",
    ),
    (
        "Енгізілмеген",
        "Не указано",
        "Not provided",
    ),
    (
        "таңдалды",
        "выбрано",
        "selected",
    ),
    (
        "AI басымдығы",
        "Приоритет ИИ",
        "AI priority",
    ),
    (
        "Бос тұру, сағат",
        "Простой, часы",
        "Downtime, hours",
    ),
    (
        "12 айдағы жөндеу",
        "Ремонты за 12 месяцев",
        "Repairs in 12 months",
    ),
    (
        "Бұл модель жасанды оқу деректерімен үйретілген; нақты кәсіпорында тексерілмеген. Сенімділік — осы жапырақтағы оқу мысалдарының үлесі, ақаудың нақты ықтималдығы емес.",
        "Модель обучена на синтетических учебных данных и не проверялась на действующем предприятии. Уверенность означает долю обучающих примеров выбранного класса в этом листе. Она не показывает вероятность отказа оборудования.",
        "This model was trained on synthetic data and has not been validated in an operational setting. Confidence is the share of training examples in this leaf that belong to the selected class. It does not measure the probability of equipment failure.",
    ),
    (
        "Оқу жиынының медианасы",
        "Медиана обучающей выборки",
        "Training-set median",
    ),
    (
        "Сатып алу күнінен есептелді",
        "Вычислено по дате покупки",
        "Calculated from the purchase date",
    ),
    (
        "Жабдық карточкасынан",
        "Из карточки оборудования",
        "From the equipment record",
    ),
    (
        "Ауыстыру бағасы енгізілмеген",
        "Не указана стоимость замены",
        "Replacement cost missing",
    ),
    (
        "Бағалау күні қате: қолданбаның бағалау күні пайдаланылды.",
        "Дата оценки некорректна. Использована дата оценки приложения.",
        "The assessment date is invalid. The application's assessment date was used.",
    ),
    (
        "Сатып алу күні болашақта: жасы 0 жыл деп алынды.",
        "Дата покупки указана в будущем. Возраст принят равным нулю.",
        "The purchase date is in the future. The age was set to zero.",
    ),
    (
        "Бюджет шектелмеген: жабдық жоспарға енгізілді.",
        "Ограничение бюджета не задано. Оборудование включено в план.",
        "No budget limit was set. This item was included in the plan.",
    ),
    (
        "Жаңа жабдықтар",
        "Новое оборудование",
        "New equipment",
    ),
    (
        "Аралас жабдықтар",
        "Смешанный парк оборудования",
        "Mixed equipment",
    ),
    (
        "Тозған жабдықтар",
        "Изношенное оборудование",
        "Worn equipment",
    ),
    (
        "0 жазба",
        "Нет записей",
        "No records",
    ),
    (
        "TOPSIS әр жабдықты балама ретінде салыстырады. AI басымдығы, бос тұру, жөндеу және маңыздылық жоғары болған сайын басымдық артады; ауыстыру құны төмен болғаны тиімді. Бағандар векторлық әдіспен нормаланады, салмақтар қосындысы 1-ге келтіріледі. Ұпай осы баламалар жиынына тәуелді; ол ақау ықтималдығы емес. AI моделі жасанды оқу деректерімен үйретілген. AI өзі бос тұру, жөндеу және маңыздылықты пайдаланады: критерийлер өзара байланысты, сондықтан әсері қайталануы мүмкін; салмақтар — өзгертуге болатын оқу жорамалы. Ауыстыру бағасы 0 немесе бос болса, ол белгісіз баға деп есептеліп, жабдық рейтинг пен бюджет таңдауынан шығарылады; тегін ауыстыру деп қабылданбайды. Бюджет жоспары рейтинг ретімен қолжетімді жабдықтарды таңдайды, сыймағанын өткізіп жібереді. Бұл ашкөз әдіс, бюджеттің жаһандық оңтайлы шешімі емес. Бірдей баламаларға 0.5 беріледі; тең ұпайда инвентарлық нөмір таңдау ретін анықтайды.",
        "TOPSIS сравнивает единицы оборудования как альтернативы. Более высокие значения приоритета ИИ, времени простоя, количества ремонтов и критичности повышают приоритет. Более низкая стоимость замены предпочтительна. Столбцы нормируются по векторной длине. Веса приводятся к сумме 1. Балл зависит от набора альтернатив и не оценивает вероятность отказа. Модель ИИ обучена на синтетических данных и уже учитывает простой, ремонты и критичность. Поэтому влияние этих критериев может учитываться повторно. Веса задаются в учебных целях и могут быть изменены. Нулевая или пустая стоимость замены считается неизвестной. Такое оборудование исключается из рейтинга и бюджетного плана. Позиции рассматриваются по порядку рейтинга. Доступные по цене включаются в план, остальные пропускаются. Это жадный алгоритм, который не гарантирует оптимального использования всего бюджета. Одинаковые альтернативы получают балл 0,5. При равных баллах порядок выбора определяется инвентарным номером.",
        "TOPSIS compares each item of equipment as an alternative. Higher AI priority, downtime, repair count and criticality increase priority. Lower replacement costs are preferred. Each column is normalized by its vector length, and the weights are scaled to sum to 1. The score depends on the alternatives being compared and does not measure the probability of failure. The AI model was trained on synthetic data. It already uses downtime, repairs and criticality, so their effects may be counted twice. The weights are adjustable assumptions for this exercise. A missing or zero replacement cost is treated as unknown, and the item is excluded from both the ranking and the budget plan. The plan considers items in rank order, includes those it can afford and skips the rest. This greedy method does not guarantee the best use of the total budget. Identical alternatives receive a score of 0.5. Inventory number determines the selection order when scores are tied.",
    ),
)

_PATTERNS = (
    (
        "Неге «{label}» ұсынылды?",
        "Почему модель рекомендует «{label}»?",
        "Why did the model recommend “{label}”?",
    ),
    (
        "Осы шарттарға сәйкес келген {support} оқу мысалының {count}-і «{label}» санатына жатады. Модель ең көп кездескен санатты ұсыныс ретінде таңдады.",
        "Из {support} обучающих примеров, удовлетворяющих этим условиям, {count} относятся к категории «{label}». Модель выбрала самую частую категорию.",
        "Of the {support} training examples that met these conditions, {count} fell into the “{label}” class. The model recommended the most frequent class.",
    ),
    (
        "Үлестері тең санаттар бар: {labels}. Тең түскенде модельдегі санаттар реті қолданылады.",
        "У нескольких категорий одинаковая доля: {labels}. При равенстве долей модель использует порядок категорий.",
        "These classes have equal shares: {labels}. The model breaks ties using its class order.",
    ),
    (
        "Әдіс: оқытылған шешім ағашы · Нұсқа: {version}.<br>Оқыту: {train} мысал; бөлек тексеру: {test} мысал.<br>Оқу жиыны: {dataset}.",
        "Метод: обученное дерево решений · Версия: {version}.<br>Обучение: {train} примеров. Отдельная проверочная выборка: {test} примеров.<br>Набор данных: {dataset}.",
        "Method: trained decision tree · Version: {version}.<br>Training examples: {train}. Held-out test examples: {test}.<br>Dataset: {dataset}.",
    ),
    (
        "Соңғы жапырақта <b>{count} оқу мысалы</b> бар. Төмендегі үлестер осы мысалдардан есептелген; олар нақты ақау ықтималдығы емес.",
        "В конечном листе <b>обучающих примеров: {count}</b>. Доли ниже рассчитаны по этим примерам и не показывают вероятность отказа оборудования.",
        "The final leaf contains <b>{count} training examples</b>. The shares below come from these examples and do not measure the probability of equipment failure.",
    ),
    (
        "Сатып алу күні белгісіз/қате: нақты жас анықталмады; оқу жиынының медианасы {age} жыл қолданылды.",
        "Дата покупки отсутствует или некорректна. Возраст заменён медианой обучающей выборки ({age} года).",
        "The purchase date is missing or invalid. The training-set median of {age} years was used for age.",
    ),
    (
        "Кезек келгенде қалған бюджет {remaining} ₸; ауыстыру құны {cost} ₸. Қаражат жеткілікті, жоспарға енгізілді.",
        "При рассмотрении этой позиции оставалось {remaining} ₸, стоимость замены составляла {cost} ₸. Средств хватило, оборудование включено в план.",
        "When this item was considered, {remaining} ₸ remained and replacement cost {cost} ₸. The available budget covered it, so it was included.",
    ),
    (
        "Кезек келгенде қалған бюджет {remaining} ₸; ауыстыру құны {cost} ₸. Қаражат жетпейді, бұл жол өткізіліп жіберілді.",
        "При рассмотрении этой позиции оставалось {remaining} ₸, стоимость замены составляла {cost} ₸. Средств не хватило, позиция пропущена.",
        "When this item was considered, {remaining} ₸ remained and replacement cost {cost} ₸. The available budget did not cover it, so it was skipped.",
    ),
    (
        "{matched}/{total} мысал күтілген оқу белгісіне сәйкес. Бұл шағын жасанды сценарий, өндірістік валидация емес.",
        "Совпадений с ожидаемой учебной меткой: {matched}/{total}. Это небольшой синтетический сценарий для обучения.",
        "{matched}/{total} examples matched the expected training label. This is a small synthetic scenario for teaching.",
    ),
)

_FEATURES = (
    (
        "Жасы (жыл)",
        "Возраст (годы)",
        "Age (years)",
    ),
    (
        "Техникалық күйі (100 = жақсы)",
        "Техническое состояние (100 = хорошее)",
        "Condition score (100 = good)",
    ),
    (
        "12 айдағы жөндеу саны",
        "Число ремонтов за 12 месяцев",
        "Repairs in the last 12 months",
    ),
    (
        "Бос тұруы (сағат)",
        "Простой (часы)",
        "Downtime (hours)",
    ),
    (
        "Маңыздылығы (1–5)",
        "Критичность (1–5)",
        "Criticality (1–5)",
    ),
)

RU = {source: russian for source, russian, english in (*_MESSAGES, *_FEATURES)}
EN = {source: english for source, russian, english in (*_MESSAGES, *_FEATURES)}
TEMPLATES = {source: russian for source, russian, english in _PATTERNS}
EN_TEMPLATES = {source: english for source, russian, english in _PATTERNS}

# Expand only the model's fixed feature names. User input inside a value stays untouched.
_FEATURE_WARNINGS = (
    (
        "{feature} мәні жоқ/қате: оқу медианасы {value} қолданылды.",
        "{feature}: значение отсутствует или некорректно. Использована медиана обучающей выборки ({value}).",
        "{feature} is missing or invalid. The training-set median of {value} was used.",
    ),
    (
        "{feature} рұқсат етілген аралықтан шықты; {value} мәнімен шектелді.",
        "{feature}: значение вне допустимого диапазона. Использовано предельное значение {value}.",
        "{feature} is outside the permitted range. It was limited to {value}.",
    ),
    (
        "{feature} оқу деректерінің [{low}; {high}] аралығынан тыс.",
        "{feature}: значение вне диапазона обучающей выборки [{low}; {high}].",
        "{feature} is outside the training-data range [{low}, {high}].",
    ),
)
for _feature, _ru_feature, _en_feature in _FEATURES:
    for _source, _ru, _en in _FEATURE_WARNINGS:
        _pattern = _source.replace("{feature}", _feature)
        TEMPLATES[_pattern] = _ru.replace("{feature}", _ru_feature)
        EN_TEMPLATES[_pattern] = _en.replace("{feature}", _en_feature)

