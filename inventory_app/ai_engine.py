"""Inference for a fitted maintenance decision tree, without sklearn at runtime.

The JSON file contains splits learned by sklearn from explicitly synthetic
educational data. It contains data only: no pickle, executable code, or eval.
"""

from __future__ import annotations

import csv
import json
import math
import struct
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from typing import Any, Mapping

FEATURE_NAMES = (
    "age_years",
    "condition_score",
    "repairs_12m",
    "downtime_hours",
    "criticality",
)
FEATURE_LABELS = {
    "age_years": "Жасы (жыл)",
    "condition_score": "Техникалық күйі (100 = жақсы)",
    "repairs_12m": "12 айдағы жөндеу саны",
    "downtime_hours": "Бос тұруы (сағат)",
    "criticality": "Маңыздылығы (1–5)",
}
FEATURE_LIMITS = {
    "age_years": (0.0, 100.0),
    "condition_score": (0.0, 100.0),
    "repairs_12m": (0.0, 100.0),
    "downtime_hours": (0.0, 8760.0),
    "criticality": (1.0, 5.0),
}
RETIRED_STATUSES = frozenset(
    {"retired", "списано", "есептен шығарылды", "есептен шығарылған"}
)
EDUCATIONAL_WARNING = (
    "Бұл модель жасанды оқу деректерімен үйретілген; нақты кәсіпорында тексерілмеген. "
    "Сенімділік — осы жапырақтағы оқу мысалдарының үлесі, ақаудың нақты ықтималдығы емес."
)


def is_retired(asset: Mapping[str, Any]) -> bool:
    """Recognize the application's exact status plus common import variants."""
    return str(asset.get("status", "")).strip().casefold() in RETIRED_STATUSES


def _finite_number(value: Any) -> float:
    if isinstance(value, bool):
        raise ValueError("Boolean is not a numeric measurement")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Measurement must be finite")
    return number


def _date_value(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value).strip())


def _float32(value: float) -> float:
    """Match sklearn's float32 conversion before decision-tree comparison."""
    return struct.unpack("!f", struct.pack("!f", value))[0]


class AIEngine:
    """Load the included trained tree and explain every prediction.

    ``as_of`` is optional for reproducible demonstrations. Real application
    assets use today's date; scenario rows carry their own assessment_date.
    Missing measurements use training medians and are explicitly disclosed.
    """

    def __init__(self, model_path: str | Path | None = None, as_of: Any = None):
        self.model_path = (
            Path(model_path)
            if model_path is not None
            else Path(__file__).resolve().parents[1]
            / "models"
            / "maintenance_tree.json"
        )
        if not self.model_path.is_file():
            raise FileNotFoundError(
                f"Оқытылған модель табылмады: {self.model_path}. "
                "Жобада python tools/train_model.py командасын орындаңыз."
            )
        self._model = json.loads(self.model_path.read_text(encoding="utf-8"))
        self._fixed_as_of = _date_value(as_of) if as_of is not None else None
        self._validate_model()

    def _validate_model(self) -> None:
        model = self._model
        if model.get("schema_version") != 1:
            raise ValueError("Unsupported maintenance model schema")
        if tuple(model.get("feature_names", ())) != FEATURE_NAMES:
            raise ValueError("Model features do not match the application")
        classes = model.get("classes", [])
        nodes = model.get("nodes", [])
        if len(classes) != 3 or not nodes:
            raise ValueError("Model must contain three classes and a learned tree")
        if len({c.get("label") for c in classes}) != len(classes):
            raise ValueError("Model class labels must be unique")
        for c in classes:
            if not 0 <= _finite_number(c.get("priority")) <= 100:
                raise ValueError("Invalid class priority")
        for name in FEATURE_NAMES:
            _finite_number(model["feature_defaults"][name])
        visited: set[int] = set()
        active: set[int] = set()

        def visit(index: int) -> None:
            if (
                not isinstance(index, int)
                or isinstance(index, bool)
                or not 0 <= index < len(nodes)
            ):
                raise ValueError("Invalid tree node reference")
            if index in active:
                raise ValueError("Model tree contains a cycle")
            if index in visited:
                raise ValueError("Model tree contains shared child nodes")
            active.add(index)
            node = nodes[index]
            counts = node.get("class_counts", [])
            if (
                len(counts) != len(classes)
                or any(
                    not isinstance(n, int) or isinstance(n, bool) or n < 0
                    for n in counts
                )
                or sum(counts) <= 0
                or sum(counts) != node.get("samples")
            ):
                raise ValueError("Invalid training support in model node")
            if node.get("feature") is not None:
                if node["feature"] not in FEATURE_NAMES:
                    raise ValueError("Unknown tree feature")
                _finite_number(node["threshold"])
                visit(node.get("left"))
                visit(node.get("right"))
            active.remove(index)
            visited.add(index)

        visit(0)
        if len(visited) != len(nodes):
            raise ValueError("Model contains unreachable nodes")

    @property
    def as_of(self) -> date:
        # A window may remain open overnight: do not freeze equipment age at startup.
        return self._fixed_as_of or date.today()

    def _prepare_features(self, asset: Mapping[str, Any]) -> dict[str, Any]:
        features: dict[str, float] = {}
        warnings: list[str] = []
        details: dict[str, dict[str, Any]] = {}
        defaults = self._model["feature_defaults"]
        as_of = self.as_of
        if asset.get("assessment_date"):
            try:
                as_of = _date_value(asset["assessment_date"])
            except (ValueError, TypeError):
                warnings.append(
                    "Бағалау күні қате: қолданбаның бағалау күні пайдаланылды."
                )
        details["age_years"] = {
            "feature": "age_years", "label": FEATURE_LABELS["age_years"],
            "raw_value": str(asset.get("purchase_date") or ""),
            "source": "calculated", "source_label": "Сатып алу күнінен есептелді",
            "adjustments": [],
        }
        try:
            purchased = _date_value(asset.get("purchase_date", ""))
            if purchased > as_of:
                warnings.append("Сатып алу күні болашақта: жасы 0 жыл деп алынды.")
                details["age_years"]["adjustments"].append(warnings[-1])
            features["age_years"] = round(max(0, (as_of - purchased).days) / 365.25, 4)
        except (ValueError, TypeError):
            features["age_years"] = float(defaults["age_years"])
            warnings.append(
                "Сатып алу күні белгісіз/қате: нақты жас анықталмады; "
                f"оқу жиынының медианасы {features['age_years']:.2f} жыл қолданылды."
            )
            details["age_years"].update(
                source="training_median", source_label="Оқу жиынының медианасы"
            )
            details["age_years"]["adjustments"].append(warnings[-1])
        for name in FEATURE_NAMES[1:]:
            details[name] = {
                "feature": name, "label": FEATURE_LABELS[name],
                "raw_value": "" if asset.get(name) is None else str(asset[name]),
                "source": "entered", "source_label": "Жабдық карточкасынан",
                "adjustments": [],
            }
            try:
                features[name] = _finite_number(asset.get(name))
            except (ValueError, TypeError, OverflowError):
                features[name] = float(defaults[name])
                warnings.append(
                    f"{FEATURE_LABELS[name]} мәні жоқ/қате: оқу медианасы "
                    f"{features[name]:g} қолданылды."
                )
                details[name].update(
                    source="training_median", source_label="Оқу жиынының медианасы"
                )
                details[name]["adjustments"].append(warnings[-1])
        for name, value in tuple(features.items()):
            minimum, maximum = FEATURE_LIMITS[name]
            clipped = min(maximum, max(minimum, value))
            if clipped != value:
                features[name] = clipped
                warnings.append(
                    f"{FEATURE_LABELS[name]} рұқсат етілген аралықтан шықты; "
                    f"{clipped:g} мәнімен шектелді."
                )
                details[name]["adjustments"].append(warnings[-1])
            trained = self._model.get("training_ranges", {}).get(name)
            if trained and not trained[0] <= features[name] <= trained[1]:
                warnings.append(
                    f"{FEATURE_LABELS[name]} оқу деректерінің "
                    f"[{trained[0]:g}; {trained[1]:g}] аралығынан тыс."
                )
                details[name]["adjustments"].append(warnings[-1])
            details[name]["value"] = features[name]
            details[name]["training_range"] = list(trained) if trained else None
        return {
            "features": features, "input_warnings": warnings,
            "input_details": list(details.values()), "assessment_date": as_of.isoformat(),
        }

    def _features(self, asset: Mapping[str, Any]) -> tuple[dict[str, float], list[str]]:
        prepared = self._prepare_features(asset)
        return prepared["features"], prepared["input_warnings"]

    def predict(self, asset: Mapping[str, Any]) -> dict[str, Any]:
        prepared = self._prepare_features(asset)
        features, input_warnings = prepared["features"], prepared["input_warnings"]
        node_index = 0
        path: list[dict[str, Any]] = []
        nodes = self._model["nodes"]
        while nodes[node_index]["feature"] is not None:
            node = nodes[node_index]
            feature = node["feature"]
            value = _float32(features[feature])
            goes_left = value <= node["threshold"]
            path.append(
                {
                    "feature": feature,
                    "value": features[feature],
                    "comparison_value": value,
                    "threshold": node["threshold"],
                    "operator": "<=" if goes_left else ">",
                    "branch": "left" if goes_left else "right",
                    "node_id": node_index,
                    "next_node_id": node["left"] if goes_left else node["right"],
                }
            )
            node_index = node["left"] if goes_left else node["right"]
        leaf = nodes[node_index]
        counts = leaf["class_counts"]
        support = sum(counts)
        fractions = [count / support for count in counts]
        best = max(range(len(counts)), key=lambda index: counts[index])
        classes = self._model["classes"]
        prediction = classes[best]
        tied_labels = [
            c["label"] for index, c in enumerate(classes)
            if counts[index] == counts[best]
        ]
        tie_note = (
            " Үлестері тең санаттар бар: " + ", ".join(tied_labels)
            + ". Тең түскенде модельдегі санаттар реті қолданылады."
            if len(tied_labels) > 1 else ""
        )
        probabilities = {
            c["label"]: fractions[index] for index, c in enumerate(classes)
        }
        priority = sum(
            c["priority"] * fractions[index] for index, c in enumerate(classes)
        )
        distribution = [
            {
                "label": c["label"], "code": c["code"], "count": counts[index],
                "share": fractions[index], "priority_weight": c["priority"],
                "priority_contribution": fractions[index] * c["priority"],
                "selected": index == best,
            }
            for index, c in enumerate(classes)
        ]
        priority_formula = " + ".join(
            f"({item['count']}/{support} × {item['priority_weight']:g})"
            for item in distribution
        ) + f" = {priority:.2f}/100"
        used_features = {step["feature"] for step in path}
        for detail in prepared["input_details"]:
            detail["used_in_path"] = detail["feature"] in used_features
        decisions = (
            " → ".join(
                f"{FEATURE_LABELS[step['feature']]} {step['comparison_value']:.9g} "
                f"{step['operator']} {step['threshold']:.9g}"
                for step in path
            )
            or "Түбір жапырақ"
        )
        explanation = (
            f"Үйретілген ағаштың шешімі: {prediction['label']}.\n"
            f"Шешім жолы: {decisions}.\n"
            f"Жапырақтағы {support} оқу мысалының {counts[best]}-і осы класқа жатады "
            f"({fractions[best]:.1%}). Бұл нақты ақау ықтималдығы емес.\n"
            "Басымдық = сынып үлестерінің оқу ұпайларымен "
            f"салмақталған орташа мәні: {priority_formula}."
        )
        if input_warnings:
            explanation += "\nДерек ескертулері: " + " ".join(input_warnings)
        return {
            "label": prediction["label"],
            "label_code": prediction["code"],
            "priority_score": round(priority, 2),
            "confidence": fractions[best],
            "explanation": explanation,
            "features": features,
            "assessment_date": prepared["assessment_date"],
            "input_details": prepared["input_details"],
            "input_warnings": input_warnings,
            "class_distribution": distribution,
            "priority_calculation": priority_formula,
            "decision_summary": (
                f"Осы шарттарға сәйкес келген {support} оқу мысалының "
                f"{counts[best]}-і «{prediction['label']}» санатына жатады. "
                "Модель ең көп кездескен санатты ұсыныс ретінде таңдады." + tie_note
            ),
            "tied_labels": tied_labels if len(tied_labels) > 1 else [],
            "model_info": {
                "algorithm": self._model["algorithm"],
                "version": self._model["model_version"],
                "train_rows": self._model["training"]["train_rows"],
                "holdout_rows": self._model["training"]["holdout_rows"],
                "synthetic": bool(self._model["provenance"].get("synthetic")),
                "dataset": self._model["provenance"].get("dataset", ""),
                "label_rule": self._model["provenance"].get("label_rule", ""),
            },
            "warning": " ".join([EDUCATIONAL_WARNING, *input_warnings]),
            "probabilities": probabilities,
            "decision_path": path,
            "leaf_id": node_index,
            "leaf_samples": support,
            "leaf_class_count": counts[best],
            "model_version": self._model["model_version"],
        }

    def predict_many(self, assets: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for asset in assets:
            if is_retired(asset):
                continue
            results.append(
                {
                    "id": asset.get("id"),
                    "inventory_no": asset.get("inventory_no", ""),
                    "name": asset.get("name", ""),
                    "status": asset.get("status", ""),
                    **self.predict(asset),
                }
            )
        return results

    def metadata(self) -> dict[str, Any]:
        model = self._model
        metrics = model["holdout_metrics"]
        return {
            "model_version": model["model_version"],
            "algorithm": model["algorithm"],
            "feature_names": list(FEATURE_NAMES),
            "feature_labels": dict(FEATURE_LABELS),
            "classes": [dict(item) for item in model["classes"]],
            "dataset_type": "synthetic_educational",
            "synthetic": True,
            "provenance": model["provenance"],
            "training": dict(model["training"]),
            "train_rows": model["training"]["train_rows"],
            "test_rows": model["training"]["holdout_rows"],
            "holdout_accuracy": metrics["accuracy"],
            "holdout_macro_f1": metrics["macro_f1"],
            "metrics": dict(metrics),
            "node_count": len(model["nodes"]),
            "model_path": str(self.model_path),
            "warning": EDUCATIONAL_WARNING,
            "confidence_definition": "Leaf training-class share; not calibrated failure probability",
        }

    def run_scenarios(self) -> list[dict[str, Any]]:
        """Run three hand-authored synthetic demonstration fleets, never cached predictions."""
        directory = self.model_path.parent.parent / "data" / "ai_scenarios"
        scenarios = (
            ("new_fleet", "Жаңа жабдықтар"),
            ("mixed_fleet", "Аралас жабдықтар"),
            ("worn_fleet", "Тозған жабдықтар"),
        )
        labels = [item["label"] for item in self._model["classes"]]
        summaries: list[dict[str, Any]] = []
        for filename, title in scenarios:
            with (directory / f"{filename}.csv").open(
                encoding="utf-8-sig", newline=""
            ) as handle:
                records = list(csv.DictReader(handle))
            rows = []
            for asset in records:
                prediction = self.predict(asset)
                expected = asset["expected_label"]
                rows.append(
                    {
                        "inventory_no": asset["inventory_no"],
                        "name": asset["name"],
                        "expected": expected,
                        "predicted": prediction["label"],
                        "passed": prediction["label"] == expected,
                        "priority_score": prediction["priority_score"],
                        "confidence": prediction["confidence"],
                        "leaf_samples": prediction["leaf_samples"],
                        "warning": prediction["warning"],
                    }
                )
            expected_counts = Counter(row["expected"] for row in rows)
            predicted_counts = Counter(row["predicted"] for row in rows)

            def counts_text(counts: Counter) -> str:
                return (
                    "; ".join(
                        f"{label}: {counts[label]}" for label in labels if counts[label]
                    )
                    or "0 жазба"
                )

            matched = sum(row["passed"] for row in rows)
            summaries.append(
                {
                    "dataset": filename,
                    "label": title,
                    "expected": counts_text(expected_counts),
                    "predicted": counts_text(predicted_counts),
                    "passed": bool(rows) and matched == len(rows),
                    "detail": (
                        f"{matched}/{len(rows)} мысал күтілген оқу белгісіне сәйкес. "
                        "Бұл шағын жасанды сценарий, өндірістік валидация емес."
                    ),
                    "row_count": len(rows),
                    "matches": matched,
                    "rows": rows,
                }
            )
        return summaries
