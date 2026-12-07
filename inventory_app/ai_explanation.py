"""Escaped rich-text explanations for the desktop and exported equipment passports."""

from __future__ import annotations

from html import escape
from typing import Any, Mapping

from .ai_engine import EDUCATIONAL_WARNING, FEATURE_LABELS


def _text(value: Any) -> str:
    return escape(str(value if value is not None else "—"))


def _number(value: Any) -> str:
    return f"{float(value):.9g}"


def _table(headers, rows, translate):
    head = "".join(f'<th align="left">{_text(translate(item))}</th>' for item in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>"
        for row in rows
    )
    return (
        '<table width="100%" border="1" cellspacing="0" cellpadding="7" '
        'style="border-color: #a8b4c4; border-collapse: collapse;">'
        f"<tr>{head}</tr>{body}</table>"
    )


def prediction_html(
    result: Mapping[str, Any], asset: Mapping[str, Any] | None = None, *, translate=str
) -> str:
    """Render inputs, the actual branch path, and supporting training counts."""
    t = translate
    asset = asset or result
    identity = " · ".join(_text(asset[key]) for key in ("inventory_no", "name") if asset.get(key))
    title = t("Неге «{label}» ұсынылды?").format(label=t(result["label"]))
    summary = result.get("decision_summary", "Сақталған ұсыныстың қолжетімді есеп деректері төменде берілген.")
    if "leaf_class_count" in result and "leaf_samples" in result and "decision_summary" in result:
        summary = t("Осы шарттарға сәйкес келген {support} оқу мысалының {count}-і «{label}» санатына жатады. Модель ең көп кездескен санатты ұсыныс ретінде таңдады.").format(
            support=result["leaf_samples"], count=result["leaf_class_count"], label=t(result["label"])
        )
        if result.get("tied_labels"):
            summary += " " + t("Үлестері тең санаттар бар: {labels}. Тең түскенде модельдегі санаттар реті қолданылады.").format(
                labels=", ".join(t(label) for label in result["tied_labels"])
            )
    else:
        summary = t(summary)
    parts = [
        f"<h2>{_text(title)}</h2>",
        f"<p><b>{identity}</b></p>" if identity else "",
        f"<p><b>{t('Басымдық')}: {float(result['priority_score']):.2f}/100</b> · "
        f"{t('Бағалау күні')}: {_text(result.get('assessment_date', '—'))}</p>",
        f"<p>{_text(summary)}</p>",
        f"<p>{t('Бұл — техникалық маман тексеретін ұсыныс. Жабдықтың күйі немесе бюджет осы талдаудан автоматты өзгермейді.')}</p>",
        f"<h3>1. {t('Қандай деректер қолданылды?')}</h3>",
        f"<p>{t('Кіріс — жабдық карточкасына енгізілген деректер. Бұл талдау құрылғыдан автоматты өлшем алмайды. Жас сатып алу күні мен бағалау күнінің айырмасынан (күн / 365,25) есептеледі.')}</p>",
    ]
    details = result.get("input_details", [])
    rows = []
    for item in details:
        source = _text(t(item["source_label"]))
        source += "<br><i>" + t("Шартта қолданылды" if item.get("used_in_path") else "Осы жолда шарт болған жоқ") + "</i>"
        if item.get("adjustments"):
            source += "<br><b>" + t("Ескерту") + ":</b> " + " ".join(_text(t(w)) for w in item["adjustments"])
        raw = item.get("raw_value")
        rows.append([
            _text(t(item["label"])),
            _text(t("Енгізілмеген") if raw is None or raw == "" else raw)
            + "<br>→ <b>" + _number(item["value"]) + "</b>", source,
        ])
    if not rows:
        rows = [
            [_text(t(FEATURE_LABELS.get(key, key))), _number(value), t("Бастапқы мәні мен дерек көзі сақталмаған")]
            for key, value in result.get("features", {}).items()
        ]
    parts.append(_table(["Көрсеткіш", "Бастапқы → қолданылған", "Дерек көзі және әсері"], rows, t))
    if result.get("input_warnings"):
        parts.append("<p><b>" + t("Дерек сапасын тексеріңіз") + ":</b><br>" + "<br>".join(
            _text(t(warning)) for warning in result["input_warnings"]
        ) + "</p>")
    parts.append(f"<h3>2. {t('Модель қандай шарттарды тексерді?')}</h3>")
    path = result.get("decision_path", [])
    if path:
        parts.append("<p>" + t("Төмендегі шарттар ретімен орындалып, бір шешім жапырағына жеткізді. Бұлар модель оқыту кезінде тапқан шектер; қолданушы бекіткен норматив емес.") + "</p><ol>")
        for step in path:
            comparison = step.get("comparison_value", step["value"])
            parts.append(
                f"<li><b>{_text(t(FEATURE_LABELS.get(step['feature'], step['feature'])))}</b>: "
                f"{_number(comparison)} {_text(step['operator'])} {_number(step['threshold'])} "
                f"— {t('шарт орындалды')}.</li>"
            )
        parts.append("</ol>")
    elif "decision_path" in result:
        parts.append("<p>" + t("Ағаштың түбірі — жапырақ; жеке шек тексерілген жоқ.") + "</p>")
    else:
        parts.append("<p>" + t("Бұл ескі нәтижеде шешім жолы сақталмаған. Ағымдағы деректермен жаңа талдау жасауға болады.") + "</p>")
    parts.append(f"<h3>3. {t('Ұсыныс неліктен осы санатқа түсті?')}</h3>")
    if "leaf_samples" in result:
        parts.append("<p>" + t("Соңғы жапырақта <b>{count} оқу мысалы</b> бар. Төмендегі үлестер осы мысалдардан есептелген; олар нақты ақау ықтималдығы емес.").format(count=int(result["leaf_samples"])) + "</p>")
    else:
        parts.append("<p>" + t("Жапырақтағы оқу мысалдарының саны сақталмаған. Үлестер нақты ақау ықтималдығы емес.") + "</p>")
    distribution = result.get("class_distribution", [])
    if distribution:
        parts.append(_table(["Оқу санаты", "Мысал саны / үлесі", "Оқу ұпайы"], [
            [
                ("<b>" + _text(t(item["label"])) + " · " + t("таңдалды") + "</b>")
                if item.get("selected") else _text(t(item["label"])),
                f"{item['count']} / {item['share']:.1%}", _number(item["priority_weight"]),
            ]
            for item in distribution
        ], t))
    elif result.get("probabilities"):
        parts.append(_table(["Оқу санаты", "Жапырақтағы үлесі"], [
            [_text(t(label)), f"{share:.1%}"] for label, share in result["probabilities"].items()
        ], t))
    parts.append(f"<h3>4. {t('Басымдық ұпайы қалай есептелді?')}</h3>")
    parts.append("<p>" + t("Әр санаттың жапырақтағы үлесі оның оқу ұпайына көбейтіліп, нәтижелер қосылады.") + "</p>")
    calculation = result.get("priority_calculation", "Есептің санат ұпайлары мен көбейтінділері бұл нәтижеде сақталмаған.")
    parts.append(f"<p><b>{_text(t(calculation))}</b></p>")
    parts.append("<p>" + t("Бұл ұпай TOPSIS салыстыруына кіріс болады. TOPSIS орны мен бюджетке енуі бөлек есептеледі.") + "</p>")
    model = result.get("model_info", {})
    parts.append(f"<h3>5. {t('Модель қайдан алынған?')}</h3>")
    parts.append("<p>" + t("Әдіс: оқытылған шешім ағашы · Нұсқа: {version}.<br>Оқыту: {train} мысал; бөлек тексеру: {test} мысал.<br>Оқу жиыны: {dataset}.").format(
        version=_text(result.get("model_version", "—")), train=_text(model.get("train_rows", "—")),
        test=_text(model.get("holdout_rows", "—")), dataset=_text(model.get("dataset", "—")),
    ) + "</p>")
    warning = result.get("warning", "")
    if warning == " ".join([EDUCATIONAL_WARNING, *result.get("input_warnings", [])]):
        warning = " ".join(t(w) for w in [EDUCATIONAL_WARNING, *result.get("input_warnings", [])])
    else:
        warning = t(warning)
    parts.append(f"<p><b>{t('Модельдің шектеуі')}:</b> {_text(warning)}</p>")
    if not details and result.get("explanation"):
        parts.append("<h3>" + t("Бұрын сақталған түсіндірме") + "</h3><p>" +
                     _text(result["explanation"]).replace("\n", "<br>") + "</p>")
    return "".join(parts)


def ranking_html(
    result: Mapping[str, Any], row: Mapping[str, Any] | None = None, *, translate=str
) -> str:
    """Explain one alternative's comparison and actual greedy budget decision."""
    t = translate
    if row is None:
        ranking = result.get("ranking", [])
        row = ranking[0] if ranking else None
    if row is None:
        return "<h3>" + t("Бағалауға жарамды жабдық жоқ") + "</h3><p>" + _text(t(result.get("explanation", ""))) + "</p>" + _table(
            ["Жабдық", "Неге есепке кірмеді?"], [
                [_text(item.get("inventory_no", "")), _text(t(item["reason"]))]
                for item in result.get("excluded", [])
            ], t
        )
    parts = [
        f"<h2>{_text(row.get('inventory_no', ''))} · {_text(row.get('name', ''))}</h2>",
        f"<p><b>{t('TOPSIS орны')}: {row['rank']} · {t('Ұпайы')}: {row['score']:.4f}/1</b></p>",
        "<p>" + t("TOPSIS осы тізімдегі жабдықтарды салыстырады. Ұпай ақау ықтималдығын көрсетпейді; тізім немесе салмақ өзгерсе, орын да өзгеруі мүмкін.") + "</p>",
        f"<h3>1. {t('Қандай критерийлер мен салмақтар қолданылды?')}</h3>",
    ]
    parts.append(_table(["Критерий / бағыты", "Нақты мән", "Салмақ", "Нормалау → салмақтау"], [
        [
            _text(t(criterion["label"])) + "<br><i>" +
            t("Жоғары мән басым" if criterion["direction"] == "benefit" else "Төмен баға тиімді") + "</i>",
            _number(row["raw"][criterion["key"]]),
            f"{result['normalized_weights'][criterion['key']]:.1%}",
            f"{row['normalized'][criterion['key']]:.5f}<br>→ {row['weighted'][criterion['key']]:.5f}",
        ]
        for criterion in result["criteria"]
    ], t))
    parts.append(f"<h3>2. {t('Орын қалай анықталды?')}</h3>")
    parts.append(f"<p>{t('Жақсы идеалға қашықтық')}: {row['distance_best']:.6f}; {t('нашар идеалға қашықтық')}: {row['distance_worst']:.6f}.<br>")
    if row["distance_best"] + row["distance_worst"] > 1e-12:
        parts.append(
            f"{t('Ұпай')} = {row['distance_worst']:.6f} / "
            f"({row['distance_best']:.6f} + {row['distance_worst']:.6f}) "
            f"= <b>{row['score']:.4f}</b>.</p>"
        )
    else:
        parts.append(t("Салыстырылатын айырмашылық жоқ: бейтарап <b>0,5</b> ұпайы берілді.") + "</p>")
    parts.append(f"<h3>3. {t('Неге бюджет жоспарына енді немесе енбеді?')}</h3>")
    parts.append(f"<p><b>{t('Жоспарға енгізілді' if row['selected'] else 'Кейінге қалдырылды')}</b>. "
                 f"{_text(t(row.get('budget_reason', '')))}</p>")
    parts.append(f"<p>{_text(t(result.get('explanation', '')))}</p>")
    prediction = row.get("ai_prediction", {})
    if prediction.get("decision_path") is not None:
        parts.append("<hr><h3>" + t("Осы салыстырудағы ЖИ бағасының негізі") + "</h3>")
        parts.append(prediction_html(prediction, row, translate=t))
    return "".join(parts)
