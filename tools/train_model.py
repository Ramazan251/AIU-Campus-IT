#!/usr/bin/env python3
"""Rebuild the real fitted tree and its reproducible SYNTHETIC teaching data.

Install requirements-training.txt to run this optional development command.
The delivered application uses the exported JSON tree and needs no sklearn.
No real asset-history observations are claimed by this demonstration.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from inventory_app.ai_engine import AIEngine, FEATURE_NAMES  # noqa: E402

REFERENCE_DATE = date(2026, 11, 11)
CLASS_INFO = (
    {"id": 0, "code": "healthy", "label": "Қалыпты", "priority": 15},
    {"id": 1, "code": "inspect", "label": "Тексеру қажет", "priority": 55},
    {"id": 2, "code": "replace", "label": "Ауыстыру ұсынылады", "priority": 90},
)
SCENARIO_FIELDS = (
    "id",
    "inventory_no",
    "name",
    "status",
    "purchase_date",
    "assessment_date",
    "condition_score",
    "repairs_12m",
    "downtime_hours",
    "criticality",
    "purchase_price",
    "replacement_cost",
    "expected_label",
    "synthetic",
)


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def generate_rows(seed: int, count: int) -> list[dict]:
    """Generate correlated measurements plus a disclosed, noisy teaching label."""
    rng = random.Random(seed)
    rows = []
    for index in range(count):
        age_days = rng.randint(30, 12 * 365)
        age = round(age_days / 365.25, 4)
        repairs = min(9, max(0, int(round(rng.gauss(age * 0.37, 1.45)))))
        condition = min(
            100, max(5, int(round(98 - age * 4.5 - repairs * 2.3 + rng.gauss(0, 13))))
        )
        downtime = round(
            min(180, max(0, repairs * rng.uniform(2.5, 13.5) + rng.gauss(0, 8))), 1
        )
        criticality = rng.randint(1, 5)
        # This is a fictional label generator, not a real maintenance standard.
        latent = (
            (100 - condition) * 0.48
            + age * 3.0
            + repairs * 3.5
            + downtime * 0.16
            + max(criticality - 3, 0) * 1.5
            + rng.gauss(0, 4.0)
        )
        target = 0 if latent < 38 else 1 if latent < 72 else 2
        rows.append(
            {
                "asset_id": f"SYN-{index + 1:04d}",
                "purchase_date": (
                    REFERENCE_DATE - timedelta(days=age_days)
                ).isoformat(),
                "assessment_date": REFERENCE_DATE.isoformat(),
                "age_years": age,
                "condition_score": condition,
                "repairs_12m": repairs,
                "downtime_hours": downtime,
                "criticality": criticality,
                "target_code": target,
                "target_label": CLASS_INFO[target]["label"],
                "synthetic": "true",
            }
        )
    return rows


def scenario_rows(kind: str) -> list[dict]:
    """Hand-authored examples whose expected labels are fixed before inference."""
    # age, condition, repairs, downtime, criticality, expected class
    specifications = {
        "new_fleet": [
            (0.2, 99, 0, 0, 2, 0),
            (0.5, 97, 0, 0, 4, 0),
            (0.8, 95, 0, 1, 3, 0),
            (1.0, 94, 0, 0, 5, 0),
            (1.2, 92, 0, 2, 2, 0),
            (1.4, 90, 0, 0, 4, 0),
        ],
        "mixed_fleet": [
            (1.0, 96, 0, 0, 3, 0),
            (3.0, 85, 1, 4, 2, 0),
            (5.0, 58, 3, 25, 3, 1),
            (6.0, 52, 3, 35, 4, 1),
            (9.0, 25, 6, 90, 5, 2),
            (10.5, 20, 7, 100, 4, 2),
        ],
        "worn_fleet": [
            (8.5, 28, 5, 75, 4, 2),
            (9.0, 20, 6, 90, 5, 2),
            (10.0, 15, 6, 110, 3, 2),
            (10.5, 18, 7, 120, 4, 2),
            (11.0, 10, 8, 140, 5, 2),
            (11.8, 8, 9, 160, 4, 2),
        ],
    }
    names = (
        "Ноутбук",
        "Жұмыс станциясы",
        "Принтер",
        "Монитор",
        "Сервер",
        "Желі құрылғысы",
    )
    rows = []
    for index, (age, condition, repairs, downtime, criticality, target) in enumerate(
        specifications[kind], 1
    ):
        rows.append(
            {
                "id": index,
                "inventory_no": f"{kind.upper()}-{index:02d}",
                "name": f"{names[index - 1]} — жасанды мысал {index}",
                "status": "Қолданыста",
                "purchase_date": (
                    REFERENCE_DATE - timedelta(days=round(age * 365.25))
                ).isoformat(),
                "assessment_date": REFERENCE_DATE.isoformat(),
                "condition_score": condition,
                "repairs_12m": repairs,
                "downtime_hours": downtime,
                "criticality": criticality,
                "purchase_price": 180000 + index * 50000,
                "replacement_cost": 200000 + index * 55000,
                "expected_label": CLASS_INFO[target]["label"],
                "synthetic": "true",
            }
        )
    return rows


def train(output_root: Path, seed: int = 42, sample_count: int = 3000) -> dict:
    try:
        import numpy as np
        import sklearn
        from sklearn.metrics import (
            accuracy_score,
            balanced_accuracy_score,
            classification_report,
            confusion_matrix,
            f1_score,
        )
        from sklearn.model_selection import train_test_split
        from sklearn.tree import DecisionTreeClassifier
    except ImportError as exc:
        raise SystemExit(
            "Оқыту кітапханалары жоқ. Орнатыңыз: python -m pip install -r requirements-training.txt"
        ) from exc
    if sample_count < 120:
        raise ValueError("Use at least 120 synthetic rows for a stratified holdout")
    rows = generate_rows(seed, sample_count)
    x = np.asarray(
        [[row[name] for name in FEATURE_NAMES] for row in rows], dtype=np.float64
    )
    y = np.asarray([row["target_code"] for row in rows], dtype=np.int64)
    indices = np.arange(len(rows))
    # The split happens BEFORE training. The held-out 25% is never passed to fit.
    train_indices, test_indices = train_test_split(
        indices, test_size=0.25, random_state=seed, stratify=y
    )
    parameters = {
        "max_depth": 6,
        "min_samples_leaf": 18,
        "random_state": seed,
        "criterion": "gini",
    }
    classifier = DecisionTreeClassifier(**parameters)
    classifier.fit(x[train_indices], y[train_indices])
    predicted = classifier.predict(x[test_indices])
    train_set = set(int(index) for index in train_indices)
    for index, row in enumerate(rows):
        row["split"] = "train" if index in train_set else "holdout"
    data_dir = output_root / "data"
    models_dir = output_root / "models"
    data_dir.mkdir(parents=True, exist_ok=True)
    models_dir.mkdir(parents=True, exist_ok=True)
    csv_path = data_dir / "training_assets.csv"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    dataset_hash = hashlib.sha256(csv_path.read_bytes()).hexdigest()
    labels = [item["label"] for item in CLASS_INFO]
    majority = Counter(int(value) for value in y[train_indices]).most_common(1)[0][0]
    holdout_metrics = {
        "accuracy": float(accuracy_score(y[test_indices], predicted)),
        "balanced_accuracy": float(balanced_accuracy_score(y[test_indices], predicted)),
        "macro_f1": float(
            f1_score(y[test_indices], predicted, average="macro", zero_division=0)
        ),
        "confusion_matrix": confusion_matrix(
            y[test_indices], predicted, labels=[0, 1, 2]
        ).tolist(),
        "confusion_matrix_class_order": labels,
        "classification_report": classification_report(
            y[test_indices],
            predicted,
            labels=[0, 1, 2],
            target_names=labels,
            output_dict=True,
            zero_division=0,
        ),
        "majority_baseline_accuracy": float(
            accuracy_score(y[test_indices], np.full_like(y[test_indices], majority))
        ),
        "evaluated_rows": len(test_indices),
        "synthetic_only": True,
        "note": "25% synthetic holdout; labels are generated teaching assumptions, not observed failures.",
    }
    tree = classifier.tree_
    # Count actual unweighted training observations in each sklearn node. This
    # makes 'confidence' an auditable leaf class share across sklearn versions.
    membership = classifier.decision_path(x[train_indices]).toarray().astype(bool)
    nodes = []
    for index in range(tree.node_count):
        counts = (
            np.bincount(y[train_indices][membership[:, index]], minlength=3)
            .astype(int)
            .tolist()
        )
        assert sum(counts) == int(tree.n_node_samples[index])
        feature_index = int(tree.feature[index])
        is_leaf = feature_index < 0
        nodes.append(
            {
                "feature": None if is_leaf else FEATURE_NAMES[feature_index],
                "threshold": None if is_leaf else float(tree.threshold[index]),
                "left": None if is_leaf else int(tree.children_left[index]),
                "right": None if is_leaf else int(tree.children_right[index]),
                "samples": sum(counts),
                "class_counts": counts,
            }
        )
    model = {
        "schema_version": 1,
        "model_version": "maintenance-tree-synthetic-v1",
        "algorithm": "sklearn.tree.DecisionTreeClassifier",
        "serialization": "safe JSON of learned tree; stdlib float32-compatible inference",
        "feature_names": list(FEATURE_NAMES),
        "classes": list(CLASS_INFO),
        "feature_defaults": {
            name: float(np.median(x[train_indices, index]))
            for index, name in enumerate(FEATURE_NAMES)
        },
        "training_ranges": {
            name: [
                float(x[train_indices, index].min()),
                float(x[train_indices, index].max()),
            ]
            for index, name in enumerate(FEATURE_NAMES)
        },
        "provenance": {
            "dataset": "data/training_assets.csv",
            "dataset_sha256": dataset_hash,
            "synthetic": True,
            "reference_date": REFERENCE_DATE.isoformat(),
            "source": "Reproducible generated teaching data; no real enterprise observations.",
            "label_rule": (
                "latent = 0.48*(100-condition) + 3*age + 3.5*repairs + "
                "0.16*downtime + 1.5*max(criticality-3,0) + N(0,4); "
                "healthy if latent<38, inspect if latent<72, otherwise replace"
            ),
            "limitations": (
                "Measurements and labels are synthetic and correlated. The holdout measures "
                "recovery of a fictional labeling rule, not real-world predictive reliability. "
                "Leaf class shares are not calibrated failure probabilities. Real deployment "
                "requires representative historical observations and independent validation."
            ),
        },
        "training": {
            "random_seed": seed,
            "total_rows": len(rows),
            "train_rows": len(train_indices),
            "holdout_rows": len(test_indices),
            "holdout_fraction": 0.25,
            "split_method": "stratified train_test_split before fit",
            "holdout_used_in_fit": False,
            "hyperparameters": parameters,
            "sklearn_version": sklearn.__version__,
            "numpy_version": np.__version__,
            "tree_depth": int(classifier.get_depth()),
            "leaf_count": int(classifier.get_n_leaves()),
            "train_accuracy": float(
                classifier.score(x[train_indices], y[train_indices])
            ),
        },
        "holdout_metrics": holdout_metrics,
        "nodes": nodes,
    }
    model_path = models_dir / "maintenance_tree.json"
    write_json(model_path, model)
    write_json(
        models_dir / "metrics.json",
        {
            "dataset_type": "SYNTHETIC educational data",
            "dataset_sha256": dataset_hash,
            "training": model["training"],
            "holdout": holdout_metrics,
            "holdout_asset_ids": [
                rows[int(index)]["asset_id"] for index in test_indices
            ],
            "limitations": model["provenance"]["limitations"],
        },
    )
    scenario_dir = data_dir / "ai_scenarios"
    scenario_dir.mkdir(parents=True, exist_ok=True)
    for name in ("new_fleet", "mixed_fleet", "worn_fleet"):
        with (scenario_dir / f"{name}.csv").open(
            "w", encoding="utf-8-sig", newline=""
        ) as handle:
            writer = csv.DictWriter(handle, fieldnames=SCENARIO_FIELDS)
            writer.writeheader()
            writer.writerows(scenario_rows(name))
    engine = AIEngine(model_path=model_path, as_of=REFERENCE_DATE)
    summaries = engine.run_scenarios()
    write_json(
        scenario_dir / "results.json",
        {
            "synthetic": True,
            "model_version": model["model_version"],
            "assessment_date": REFERENCE_DATE.isoformat(),
            "purpose": "Three hand-authored demonstration fleets, not independent empirical validation.",
            "results": summaries,
        },
    )
    return {
        "model": str(model_path),
        "synthetic_rows": len(rows),
        "train_rows": len(train_indices),
        "holdout_rows": len(test_indices),
        "holdout_accuracy": holdout_metrics["accuracy"],
        "holdout_macro_f1": holdout_metrics["macro_f1"],
        "scenario_results": [
            {
                "dataset": row["dataset"],
                "matches": row["matches"],
                "rows": row["row_count"],
            }
            for row in summaries
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--samples", type=int, default=3000)
    arguments = parser.parse_args()
    result = train(arguments.output_dir.resolve(), arguments.seed, arguments.samples)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
