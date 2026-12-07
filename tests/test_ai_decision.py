"""Behavioral tests for learned inference, synthetic provenance, and TOPSIS."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import tempfile
import unittest
from pathlib import Path

from inventory_app.ai_engine import AIEngine, FEATURE_NAMES
from inventory_app.decision import DEFAULT_WEIGHTS, rank_assets

ROOT = Path(__file__).resolve().parents[1]


def asset(
    identifier: int, *, priority: float = 50, cost: float = 1000, **changes
) -> dict:
    value = {
        "id": identifier,
        "inventory_no": f"INV-{identifier:03d}",
        "name": f"Asset {identifier}",
        "status": "Қолданыста",
        "purchase_date": "2022-11-11",
        "condition_score": 70,
        "repairs_12m": 2,
        "downtime_hours": 12,
        "criticality": 3,
        "purchase_price": cost,
        "replacement_cost": cost,
        "_priority": priority,
    }
    value.update(changes)
    return value


def predictions(assets: list[dict]) -> list[dict]:
    return [
        {
            "id": item["id"],
            "inventory_no": item["inventory_no"],
            "priority_score": item["_priority"],
            "label": "test",
        }
        for item in assets
    ]


class LearnedInferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = AIEngine(as_of="2026-11-11")
        cls.model = json.loads(
            (ROOT / "models" / "maintenance_tree.json").read_text(encoding="utf-8")
        )

    def test_three_scenario_fleets_are_really_predicted(self):
        results = self.engine.run_scenarios()
        self.assertEqual(
            [item["dataset"] for item in results],
            ["new_fleet", "mixed_fleet", "worn_fleet"],
        )
        self.assertTrue(all(item["row_count"] == 6 for item in results))
        self.assertTrue(all(item["passed"] for item in results))
        self.assertEqual(
            {row["predicted"] for row in results[1]["rows"]},
            {"Қалыпты", "Тексеру қажет", "Ауыстыру ұсынылады"},
        )
        saved = json.loads(
            (ROOT / "data" / "ai_scenarios" / "results.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(saved["results"], results)

    def test_prediction_exposes_learned_path_and_actual_leaf_support(self):
        result = self.engine.predict(asset(1))
        leaf = self.model["nodes"][result["leaf_id"]]
        self.assertTrue(result["decision_path"])
        self.assertEqual(result["leaf_samples"], leaf["samples"])
        self.assertAlmostEqual(
            result["confidence"], max(leaf["class_counts"]) / leaf["samples"]
        )
        self.assertAlmostEqual(sum(result["probabilities"].values()), 1.0)
        expected_priority = sum(
            c["priority"] * result["probabilities"][c["label"]]
            for c in self.model["classes"]
        )
        self.assertAlmostEqual(result["priority_score"], expected_priority, places=2)
        self.assertIn("Шешім жолы", result["explanation"])
        self.assertIn("нақты ақау ықтималдығы емес", result["explanation"])
        self.assertIn("жасанды", result["warning"])
        self.assertEqual(set(result["features"]), set(FEATURE_NAMES))

    def test_unknown_date_is_explicitly_imputed_not_assumed_new(self):
        result = self.engine.predict(asset(1, purchase_date=""))
        self.assertEqual(
            result["features"]["age_years"], self.model["feature_defaults"]["age_years"]
        )
        self.assertIn("нақты жас анықталмады", result["warning"])
        self.assertIn("медианасы", result["explanation"])

    def test_future_date_and_invalid_measurement_are_disclosed(self):
        result = self.engine.predict(
            asset(
                1,
                purchase_date="2099-01-01",
                condition_score=float("nan"),
                downtime_hours=9000,
            )
        )
        self.assertEqual(result["features"]["age_years"], 0)
        self.assertEqual(
            result["features"]["condition_score"],
            self.model["feature_defaults"]["condition_score"],
        )
        self.assertEqual(result["features"]["downtime_hours"], 8760)
        self.assertIn("болашақта", result["warning"])
        self.assertIn("шектелді", result["warning"])
        self.assertTrue(
            all(math.isfinite(value) for value in result["features"].values())
        )

    def test_retired_assets_are_excluded_from_batch_inference(self):
        results = self.engine.predict_many(
            [asset(1), asset(2, status="Есептен шығарылған")]
        )
        self.assertEqual([row["id"] for row in results], [1])

    def test_train_holdout_split_and_dataset_fingerprint_are_auditable(self):
        path = ROOT / "data" / "training_assets.csv"
        with path.open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        train_ids = {row["asset_id"] for row in rows if row["split"] == "train"}
        test_ids = {row["asset_id"] for row in rows if row["split"] == "holdout"}
        self.assertFalse(train_ids & test_ids)
        self.assertEqual(len(train_ids), self.model["training"]["train_rows"])
        self.assertEqual(len(test_ids), self.model["training"]["holdout_rows"])
        self.assertEqual(len(train_ids), self.model["nodes"][0]["samples"])
        self.assertFalse(self.model["training"]["holdout_used_in_fit"])
        self.assertTrue(all(row["synthetic"] == "true" for row in rows))
        self.assertEqual(
            hashlib.sha256(path.read_bytes()).hexdigest(),
            self.model["provenance"]["dataset_sha256"],
        )

    def test_invalid_json_tree_cycle_is_rejected(self):
        model = json.loads(json.dumps(self.model))
        model["nodes"][0]["left"] = 0
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bad_tree.json"
            path.write_text(json.dumps(model), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "cycle"):
                AIEngine(path)

    def test_json_inference_matches_sklearn_on_all_750_holdout_rows(self):
        try:
            import numpy as np
            from sklearn.metrics import accuracy_score
            from sklearn.model_selection import train_test_split
            from sklearn.tree import DecisionTreeClassifier
        except ImportError:
            self.skipTest("Optional sklearn training dependencies are not installed")
        with (ROOT / "data" / "training_assets.csv").open(
            encoding="utf-8-sig", newline=""
        ) as handle:
            records = list(csv.DictReader(handle))
        x = np.asarray(
            [[float(row[name]) for name in FEATURE_NAMES] for row in records]
        )
        y = np.asarray([int(row["target_code"]) for row in records])
        train_indices, test_indices = train_test_split(
            np.arange(len(records)),
            test_size=self.model["training"]["holdout_fraction"],
            random_state=self.model["training"]["random_seed"],
            stratify=y,
        )
        self.assertTrue(
            all(records[int(index)]["split"] == "holdout" for index in test_indices)
        )
        classifier = DecisionTreeClassifier(**self.model["training"]["hyperparameters"])
        classifier.fit(x[train_indices], y[train_indices])
        sklearn_labels = classifier.predict(x[test_indices])
        sklearn_probabilities = classifier.predict_proba(x[test_indices])
        class_labels = [entry["label"] for entry in self.model["classes"]]
        exported_labels = []
        for position, index in enumerate(test_indices):
            result = self.engine.predict(records[int(index)])
            exported_labels.append(class_labels.index(result["label"]))
            self.assertEqual(
                result["label"], class_labels[int(sklearn_labels[position])]
            )
            for class_index, label in enumerate(class_labels):
                self.assertAlmostEqual(
                    result["probabilities"][label],
                    sklearn_probabilities[position, class_index],
                    places=12,
                )
        self.assertAlmostEqual(
            accuracy_score(y[test_indices], exported_labels),
            self.model["holdout_metrics"]["accuracy"],
            places=12,
        )


class TopsisTests(unittest.TestCase):
    def test_known_two_criterion_case_includes_vector_normalization(self):
        # A=(100,1000), B=(50,500), C=(100,500), equal AI/cost weights.
        # AI norm=150; cost norm=sqrt(1,500,000). C is ideal. The remaining
        # scores derive from distances 1/6 and 1/sqrt(24), not arbitrary scores.
        values = [
            asset(1, priority=100, cost=1000),
            asset(2, priority=50, cost=500),
            asset(3, priority=100, cost=500),
        ]
        result = rank_assets(
            values, predictions(values), {"ai_priority": 1, "replacement_cost": 1}
        )
        by_id = {row["id"]: row for row in result["ranking"]}
        self.assertEqual([row["id"] for row in result["ranking"]], [3, 2, 1])
        self.assertAlmostEqual(by_id[3]["score"], 1)
        self.assertAlmostEqual(by_id[2]["score"], 0.5505102572168219)
        self.assertAlmostEqual(by_id[1]["score"], 0.4494897427831781)
        self.assertAlmostEqual(result["normalization_denominators"]["ai_priority"], 150)
        self.assertAlmostEqual(sum(result["normalized_weights"].values()), 1)

    def test_dominating_alternative_beats_dominated_alternative(self):
        values = [
            asset(
                1,
                priority=90,
                cost=500,
                downtime_hours=40,
                repairs_12m=5,
                criticality=5,
            ),
            asset(
                2, priority=20, cost=700, downtime_hours=1, repairs_12m=0, criticality=1
            ),
        ]
        result = rank_assets(values, predictions(values))
        self.assertEqual(result["ranking"][0]["id"], 1)
        self.assertAlmostEqual(result["ranking"][0]["score"], 1)
        self.assertAlmostEqual(result["ranking"][1]["score"], 0)

    def test_unknown_price_and_retired_are_not_treated_as_free(self):
        values = [
            asset(1, cost=0),
            asset(2, cost=500, status="Есептен шығарылған"),
            asset(3, cost=300),
        ]
        result = rank_assets(values, predictions(values), budget=300)
        self.assertEqual([row["id"] for row in result["ranking"]], [3])
        self.assertEqual([row["id"] for row in result["selected"]], [3])
        self.assertEqual(result["excluded_unknown_cost"], 1)
        self.assertEqual(result["excluded_retired"], 1)
        self.assertEqual(
            result["excluded"][0]["reason"], "Ауыстыру бағасы енгізілмеген"
        )

    def test_empty_and_all_unknown_price_return_explainable_empty_result(self):
        for values in ([], [asset(1, cost=0)]):
            result = rank_assets(values, [], budget=100)
            self.assertEqual(result["ranking"], [])
            self.assertEqual(result["selected"], [])
            self.assertEqual(result["total_cost"], 0)
            self.assertIn("белгісіз баға", result["explanation"])

    def test_one_row_and_identical_rows_are_neutral_and_tied(self):
        one = [asset(1)]
        self.assertEqual(rank_assets(one, predictions(one))["ranking"][0]["score"], 0.5)
        values = [asset(2), asset(1)]
        rows = rank_assets(values, predictions(values))["ranking"]
        self.assertEqual([row["id"] for row in rows], [1, 2])
        self.assertEqual([row["score"] for row in rows], [0.5, 0.5])
        self.assertEqual([row["rank"] for row in rows], [1, 1])

    def test_zero_columns_are_safe(self):
        values = [
            asset(1, priority=10, repairs_12m=0, downtime_hours=0),
            asset(2, priority=90, repairs_12m=0, downtime_hours=0),
        ]
        result = rank_assets(values, predictions(values))
        self.assertEqual(result["normalization_denominators"]["repairs_12m"], 0)
        self.assertTrue(all(math.isfinite(row["score"]) for row in result["ranking"]))
        self.assertEqual(result["ranking"][0]["id"], 2)

    def test_budget_skips_unaffordable_rows_and_selects_later_affordable_row(self):
        values = [
            asset(1, priority=100, cost=700),
            asset(2, priority=80, cost=600),
            asset(3, priority=60, cost=300),
        ]
        result = rank_assets(
            values, predictions(values), {"ai_priority": 1}, budget=1000
        )
        self.assertEqual([row["id"] for row in result["selected"]], [1, 3])
        self.assertEqual(result["total_cost"], 1000)
        self.assertEqual(result["remaining_budget"], 0)
        self.assertIn("жаһандық оңтайлы шешімі емес", result["explanation"])
        result = rank_assets(values, predictions(values), budget=0)
        self.assertFalse(result["selected"])

    def test_invalid_weights_and_budget_raise_useful_errors(self):
        values = [asset(1)]
        invalid_weights = (
            {key: 0 for key in DEFAULT_WEIGHTS},
            {"ai_priority": -1},
            {"ai_priority": math.nan},
            {"wrong": 1},
            [1, 2],
        )
        for weights in invalid_weights:
            with self.subTest(weights=weights), self.assertRaises(ValueError):
                rank_assets(values, predictions(values), weights)
        for budget in (-1, math.inf, "not a budget"):
            with self.subTest(budget=budget), self.assertRaises(ValueError):
                rank_assets(values, predictions(values), budget=budget)

    def test_missing_ai_result_is_not_silently_zeroed(self):
        with self.assertRaisesRegex(ValueError, "AI талдауын"):
            rank_assets([asset(1)], [])


if __name__ == "__main__":
    unittest.main()
