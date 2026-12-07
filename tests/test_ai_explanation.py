"""Explanations must disclose the actual data and calculations used."""

from __future__ import annotations

import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from inventory_app.ai_engine import AIEngine, FEATURE_NAMES
from inventory_app.ai_explanation import prediction_html, ranking_html
from inventory_app.decision import rank_assets

ROOT = Path(__file__).resolve().parents[1]


def equipment(**changes):
    result = {
        "id": 1, "inventory_no": "IT-001", "name": "Тексеру компьютері",
        "purchase_date": "2022-01-01", "condition_score": 55,
        "repairs_12m": 3, "downtime_hours": 20, "criticality": 4,
        "replacement_cost": 1000, "status": "Қолданыста",
    }
    result.update(changes)
    return result


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.engine = AIEngine(as_of="2026-11-19")

    def test_every_input_reports_source_and_only_actual_path_features_are_marked(self):
        prediction = self.engine.predict(equipment())
        details = {item["feature"]: item for item in prediction["input_details"]}
        self.assertEqual(set(details), set(FEATURE_NAMES))
        self.assertEqual(prediction["assessment_date"], "2026-11-19")
        self.assertEqual(details["age_years"]["source"], "calculated")
        self.assertEqual(details["age_years"]["raw_value"], "2022-01-01")
        self.assertAlmostEqual(details["age_years"]["value"], (date(2026, 11, 19) - date(2022, 1, 1)).days / 365.25, places=4)
        used = {step["feature"] for step in prediction["decision_path"]}
        self.assertEqual({item["feature"] for item in details.values() if item["used_in_path"]}, used)
        for name in FEATURE_NAMES[1:]:
            self.assertEqual(details[name]["source"], "entered")
            self.assertEqual(details[name]["value"], equipment()[name])

    def test_missing_bad_and_clipped_inputs_are_distinguishable_from_measurements(self):
        prediction = self.engine.predict(equipment(purchase_date="", condition_score=float("nan"), downtime_hours=9000))
        details = {item["feature"]: item for item in prediction["input_details"]}
        self.assertEqual(details["age_years"]["source"], "training_median")
        self.assertEqual(details["condition_score"]["source"], "training_median")
        self.assertEqual(details["downtime_hours"]["raw_value"], "9000")
        self.assertEqual(details["downtime_hours"]["value"], 8760)
        self.assertIn("шектелді", " ".join(details["downtime_hours"]["adjustments"]))
        html = prediction_html(prediction)
        self.assertIn("Оқу жиынының медианасы", html)
        self.assertIn("Дерек сапасын тексеріңіз", html)
        self.assertIn("9000", html)
        self.assertIn("8760", html)

    def test_explicit_assessment_date_and_bad_date_fallback_are_disclosed(self):
        result = self.engine.predict(equipment(assessment_date="2025-01-01"))
        self.assertEqual(result["assessment_date"], "2025-01-01")
        bad = self.engine.predict(equipment(assessment_date="bad"))
        self.assertEqual(bad["assessment_date"], "2026-11-19")
        self.assertIn("Бағалау күні қате", " ".join(bad["input_warnings"]))

    def test_long_running_engine_uses_current_date_unless_date_was_fixed(self):
        engine = AIEngine()

        class Tomorrow(date):
            @classmethod
            def today(cls):
                return cls(2026, 11, 20)

        with patch("inventory_app.ai_engine.date", Tomorrow):
            self.assertEqual(engine.predict(equipment())["assessment_date"], "2026-11-20")
            self.assertEqual(self.engine.predict(equipment())["assessment_date"], "2026-11-19")

    def test_exposed_path_reaches_same_leaf_using_true_comparison_values(self):
        model = self.engine._model
        prediction = self.engine.predict(equipment(downtime_hours=17.123456789))
        node_id = 0
        for step in prediction["decision_path"]:
            self.assertEqual(step["node_id"], node_id)
            node = model["nodes"][node_id]
            left = step["comparison_value"] <= node["threshold"]
            self.assertEqual(step["operator"], "<=" if left else ">")
            self.assertEqual(step["next_node_id"], node["left"] if left else node["right"])
            node_id = step["next_node_id"]
        self.assertEqual(node_id, prediction["leaf_id"])
        self.assertEqual(sum(item["count"] for item in prediction["class_distribution"]), prediction["leaf_samples"])
        self.assertAlmostEqual(sum(item["priority_contribution"] for item in prediction["class_distribution"]), prediction["priority_score"], places=2)

    def test_priority_explanation_uses_loaded_model_weights_not_old_constants(self):
        model = json.loads(json.dumps(self.engine._model))
        for item, priority in zip(model["classes"], (7, 44, 88)):
            item["priority"] = priority
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "tree.json"
            path.write_text(json.dumps(model), encoding="utf-8")
            prediction = AIEngine(path, as_of="2026-11-19").predict(equipment())
        self.assertEqual([item["priority_weight"] for item in prediction["class_distribution"]], [7, 44, 88])
        for priority in (7, 44, 88):
            self.assertIn(f"× {priority})", prediction["priority_calculation"])
        self.assertNotIn("15 / 55 / 90", prediction["explanation"])

    def test_rich_text_escapes_asset_and_input_text(self):
        asset = equipment(name='<img src="https://example.invalid/track">', purchase_date="<script>alert(1)</script>")
        html = prediction_html(self.engine.predict(asset), asset)
        self.assertNotIn("<img", html)
        self.assertNotIn("<script", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertIn("&lt;img", html)

    def test_zero_measurement_is_not_reported_as_missing(self):
        result = self.engine.predict(equipment(repairs_12m=0, downtime_hours=0))
        # Both numeric values in old snapshots and current string values are valid.
        for detail in result["input_details"]:
            if detail["feature"] in ("repairs_12m", "downtime_hours"):
                detail["raw_value"] = 0
        html = prediction_html(result)
        self.assertNotIn("Енгізілмеген", html)
        self.assertGreaterEqual(html.count("0<br>→ <b>0</b>"), 2)

    def test_old_snapshot_does_not_invent_root_leaf_or_support_counts(self):
        result = {"label": "Қалыпты", "priority_score": 15, "features": {"repairs_12m": 0},
                  "explanation": "Бұрынғы есеп", "warning": "Оқу үлгісі"}
        html = prediction_html(result)
        self.assertIn("шешім жолы сақталмаған", html)
        self.assertIn("мысалдарының саны сақталмаған", html)
        self.assertNotIn("Ағаштың түбірі — жапырақ", html)
        self.assertNotIn("0 оқу мысалы", html)
        self.assertEqual(html.count("Бұрынғы есеп"), 1)

    def test_rank_budget_reason_reports_budget_at_that_turn(self):
        assets = [equipment(id=1, replacement_cost=700), equipment(id=2, replacement_cost=600), equipment(id=3, replacement_cost=300)]
        predictions = [{"id": i, "priority_score": priority, "label": "Тексеру қажет"} for i, priority in ((1, 100), (2, 80), (3, 60))]
        result = rank_assets(assets, predictions, weights={"ai_priority": 1}, budget=1000)
        rows = result["ranking"]
        self.assertEqual([row["budget_before"] for row in rows], [1000, 300, 300])
        self.assertEqual([row["selected"] for row in rows], [True, False, True])
        self.assertIn("Қаражат жетпейді", rows[1]["budget_reason"])
        self.assertIn("600.00", ranking_html(result, rows[1]))
        self.assertIn("300.00", ranking_html(result, rows[1]))

    def test_rank_keeps_ai_evidence_and_normalized_weights_for_explanation(self):
        assets = [equipment()]
        predictions = self.engine.predict_many(assets)
        result = rank_assets(assets, predictions, weights={"ai_priority": 3, "replacement_cost": 1})
        html = ranking_html(result)
        self.assertIn("75.0%", html)
        self.assertIn("25.0%", html)
        self.assertIn("бейтарап", html)
        self.assertIn("Бюджет шектелмеген", html)
        self.assertIn("Модель қандай шарттарды тексерді?", html)
        self.assertEqual(result["ranking"][0]["ai_prediction"]["decision_path"], predictions[0]["decision_path"])

    def test_empty_ranking_explains_unknown_prices(self):
        result = rank_assets([equipment(replacement_cost=0)], [])
        html = ranking_html(result)
        self.assertIn("Бағалауға жарамды жабдық жоқ", html)
        self.assertIn("Ауыстыру бағасы енгізілмеген", html)


if __name__ == "__main__":
    unittest.main()
