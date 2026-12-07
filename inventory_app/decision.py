"""Transparent TOPSIS ranking and a stated greedy budget illustration.

Assets are alternatives. Scores express relative preference within the current
set, not failure probabilities. The runtime needs only Python's standard library.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from .ai_engine import is_retired

CRITERIA = (
    {"key": "ai_priority", "label": "AI басымдығы", "direction": "benefit"},
    {"key": "downtime_hours", "label": "Бос тұру, сағат", "direction": "benefit"},
    {"key": "repairs_12m", "label": "12 айдағы жөндеу", "direction": "benefit"},
    {"key": "criticality", "label": "Маңыздылық", "direction": "benefit"},
    {"key": "replacement_cost", "label": "Ауыстыру құны, ₸", "direction": "cost"},
)
DEFAULT_WEIGHTS = {
    "ai_priority": 0.35,
    "downtime_hours": 0.20,
    "repairs_12m": 0.15,
    "criticality": 0.20,
    "replacement_cost": 0.10,
}
FORMULA = (
    "r_ij = x_ij / sqrt(sum_i(x_ij²)); v_ij = w_j × r_ij; "
    "A+ = max(v) for benefit / min(v) for cost; "
    "A− = min(v) for benefit / max(v) for cost; "
    "d_i± = sqrt(sum_j((v_ij − A_j±)²)); "
    "C_i = d_i− / (d_i+ + d_i−)."
)


def _number(value: Any, description: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{description}: сан керек")
    try:
        result = float(value)
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError(f"{description}: сан керек") from exc
    if not math.isfinite(result) or result < 0:
        raise ValueError(f"{description}: ақырлы, теріс емес сан керек")
    return result


def _weights(weights: Mapping | Sequence | None) -> dict[str, float]:
    keys = [criterion["key"] for criterion in CRITERIA]
    if weights is None:
        raw = dict(DEFAULT_WEIGHTS)
    elif isinstance(weights, Mapping):
        unknown = set(weights) - set(keys)
        if unknown:
            raise ValueError(
                f"Белгісіз критерий: {', '.join(sorted(map(str, unknown)))}"
            )
        raw = {key: _number(weights.get(key, 0), f"{key} салмағы") for key in keys}
    elif isinstance(weights, Sequence) and not isinstance(weights, (str, bytes)):
        if len(weights) != len(keys):
            raise ValueError("TOPSIS үшін 5 салмақ қажет")
        raw = {
            key: _number(value, f"{key} салмағы") for key, value in zip(keys, weights)
        }
    else:
        raise ValueError("Салмақтар сөздік немесе 5 элементті тізім болуы керек")
    total = sum(raw.values())
    if total <= 0 or not math.isfinite(total):
        raise ValueError("Кемінде бір критерий салмағы нөлден үлкен болуы керек")
    return {key: value / total for key, value in raw.items()}


def rank_assets(
    assets: list[Mapping[str, Any]],
    ai_results: list[Mapping[str, Any]],
    weights: Mapping | Sequence | None = None,
    budget: float | None = None,
) -> dict[str, Any]:
    """Rank active assets by TOPSIS and greedily mark an affordable subset.

    Mapping weights may contain a subset of keys; omitted keys have zero weight.
    A zero column contributes zero. One alternative or identical alternatives
    receive neutral 0.5 scores. Equal scores share a competition rank (1,1,3),
    with inventory number then id providing deterministic display/budget order.
    """
    normalized_weights = _weights(weights)
    budget_value = _number(budget, "Бюджет") if budget is not None else None
    active_assets = []
    excluded: list[dict[str, Any]] = []
    retired_count = 0
    unknown_cost_count = 0
    for asset in assets:
        reason = None
        if is_retired(asset):
            reason = "Есептен шығарылған"
            retired_count += 1
        elif (
            asset.get("replacement_cost") in (None, "")
            or _number(asset.get("replacement_cost"), "replacement_cost") == 0
        ):
            # This application's zero means unknown, not a free replacement.
            reason = "Ауыстыру бағасы енгізілмеген"
            unknown_cost_count += 1
        if reason is not None:
            excluded.append(
                {
                    "id": asset.get("id"),
                    "inventory_no": asset.get("inventory_no", ""),
                    "name": asset.get("name", ""),
                    "reason": reason,
                }
            )
        else:
            active_assets.append(asset)
    keys = [criterion["key"] for criterion in CRITERIA]
    by_id: dict[str, Mapping] = {}
    by_inventory: dict[str, Mapping] = {}
    for result in ai_results:
        if result.get("id") is not None:
            by_id[str(result["id"])] = result
        if result.get("inventory_no"):
            by_inventory[str(result["inventory_no"])] = result
    rows: list[dict[str, Any]] = []
    for asset in active_assets:
        prediction = by_id.get(str(asset.get("id"))) or by_inventory.get(
            str(asset.get("inventory_no", ""))
        )
        if prediction is None:
            raise ValueError(
                f"Алдымен AI талдауын орындаңыз: {asset.get('inventory_no', asset.get('id', '?'))}"
            )
        priority = _number(prediction.get("priority_score"), "AI басымдығы")
        if priority > 100:
            raise ValueError("AI басымдығы 0–100 аралығында болуы керек")
        raw = {"ai_priority": priority}
        for key in keys[1:]:
            raw[key] = _number(asset.get(key), key)
        rows.append(
            {
                "id": asset.get("id"),
                "name": asset.get("name", ""),
                "inventory_no": asset.get("inventory_no", ""),
                "ai_priority": priority,
                "ai_label": prediction.get("label", ""),
                "ai_prediction": dict(prediction),
                "cost": raw["replacement_cost"],
                "raw": raw,
            }
        )
    denominators = {
        key: math.sqrt(sum(row["raw"][key] ** 2 for row in rows)) for key in keys
    }
    for row in rows:
        row["normalized"] = {
            key: row["raw"][key] / denominators[key] if denominators[key] else 0.0
            for key in keys
        }
        row["weighted"] = {
            key: row["normalized"][key] * normalized_weights[key] for key in keys
        }
    best: dict[str, float] = {}
    worst: dict[str, float] = {}
    for criterion in CRITERIA:
        key = criterion["key"]
        values = [row["weighted"][key] for row in rows] or [0.0]
        if criterion["direction"] == "benefit":
            best[key], worst[key] = max(values), min(values)
        else:
            best[key], worst[key] = min(values), max(values)
    for row in rows:
        distance_best = math.sqrt(
            sum((row["weighted"][key] - best[key]) ** 2 for key in keys)
        )
        distance_worst = math.sqrt(
            sum((row["weighted"][key] - worst[key]) ** 2 for key in keys)
        )
        distance_sum = distance_best + distance_worst
        row.update(
            distance_best=distance_best,
            distance_worst=distance_worst,
            score=distance_worst / distance_sum if distance_sum > 1e-12 else 0.5,
        )
        row["score_percent"] = row["score"] * 100
    rows.sort(key=lambda row: (-row["score"], str(row["inventory_no"]), str(row["id"])))
    previous_score: float | None = None
    rank = 0
    spent = 0.0
    selected: list[dict[str, Any]] = []
    for index, row in enumerate(rows, 1):
        if previous_score is None or not math.isclose(
            row["score"], previous_score, rel_tol=0, abs_tol=1e-12
        ):
            rank = index
        row["rank"] = rank
        previous_score = row["score"]
        affordable = budget_value is None or row["cost"] <= budget_value - spent + 1e-8
        row["selected"] = affordable
        row["budget_before"] = (
            round(max(0.0, budget_value - spent), 2)
            if budget_value is not None else None
        )
        if budget_value is None:
            row["budget_reason"] = "Бюджет шектелмеген: жабдық жоспарға енгізілді."
        elif affordable:
            row["budget_reason"] = (
                f"Кезек келгенде қалған бюджет {row['budget_before']:,.2f} ₸; "
                f"ауыстыру құны {row['cost']:,.2f} ₸. Қаражат жеткілікті, жоспарға енгізілді."
            )
        else:
            row["budget_reason"] = (
                f"Кезек келгенде қалған бюджет {row['budget_before']:,.2f} ₸; "
                f"ауыстыру құны {row['cost']:,.2f} ₸. Қаражат жетпейді, бұл жол өткізіліп жіберілді."
            )
        if affordable:
            spent += row["cost"]
            selected.append(row)
    explanation = (
        "TOPSIS әр жабдықты балама ретінде салыстырады. AI басымдығы, бос тұру, жөндеу "
        "және маңыздылық жоғары болған сайын басымдық артады; ауыстыру құны төмен болғаны "
        "тиімді. Бағандар векторлық әдіспен нормаланады, салмақтар қосындысы 1-ге келтіріледі. "
        "Ұпай осы баламалар жиынына тәуелді; ол ақау ықтималдығы емес. "
        "AI моделі жасанды оқу деректерімен үйретілген. AI өзі бос тұру, жөндеу және "
        "маңыздылықты пайдаланады: критерийлер өзара байланысты, сондықтан әсері қайталануы "
        "мүмкін; салмақтар — өзгертуге болатын оқу жорамалы. "
        "Ауыстыру бағасы 0 немесе бос болса, ол белгісіз баға деп есептеліп, жабдық "
        "рейтинг пен бюджет таңдауынан шығарылады; тегін ауыстыру деп қабылданбайды. "
        "Бюджет жоспары рейтинг ретімен қолжетімді жабдықтарды таңдайды, сыймағанын өткізіп "
        "жібереді. Бұл ашкөз әдіс, бюджеттің жаһандық оңтайлы шешімі емес. "
        "Бірдей баламаларға 0.5 беріледі; тең ұпайда инвентарлық нөмір таңдау ретін анықтайды."
    )
    return {
        "method": "TOPSIS",
        "ranking": rows,
        "normalized_weights": normalized_weights,
        "criteria": [dict(criterion) for criterion in CRITERIA],
        "formula": FORMULA,
        "explanation": explanation,
        "normalization_denominators": denominators,
        "ideal_best": best,
        "ideal_worst": worst,
        "selected": selected,
        "total_cost": round(spent, 2),
        "budget": budget_value,
        "remaining_budget": (
            round(max(0.0, budget_value - spent), 2)
            if budget_value is not None
            else None
        ),
        "alternatives_count": len(rows),
        "excluded": excluded,
        "excluded_retired": retired_count,
        "excluded_unknown_cost": unknown_cost_count,
    }
