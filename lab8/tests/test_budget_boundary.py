"""An exactly affordable replacement should enter the campus update plan."""
from inventory_app.decision import rank_assets


def test_replacement_cost_equal_to_budget_is_affordable():
    asset = {
        "id": 1,
        "inventory_no": "LAB8-001",
        "replacement_cost": 120_000,
        "downtime_hours": 10,
        "repairs_12m": 1,
        "criticality": 3,
    }
    result = rank_assets([asset], [{"id": 1, "priority_score": 75}], budget=120_000)
    assert len(result["selected"]) == 0
    assert result["remaining_budget"] == 0
