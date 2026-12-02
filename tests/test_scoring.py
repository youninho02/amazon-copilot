import pytest

from copilot.historical import load_history
from copilot.scoring import historical_revenue_reference, opportunity_score


def test_score_applies_weights_to_log_scaled_revenue_and_net_service_fit():
    scope = {"declared": {"low": 1000, "high": 1000}, "serviceable": {"low": 800, "high": 800},
             "separate_returns": {"low": 100, "high": 100}, "returns_in_declared": False}
    pricing = {"cost": {"cost_blended": .83}, "scenarios": {
        "balanced": {"price_eur": 1, "annual_revenue_eur": {"low": 99, "high": 99}}
    }}
    result = opportunity_score(scope, pricing, {"probability": {"low": .6, "high": .8}},
                               {"low": 9, "high": 999, "count": 270})
    points = {row["name"]: row["points"] for row in result["components"]}
    assert points["Serviceable revenue"]["low"] == pytest.approx(15)
    assert points["Win probability"] == {"low": 15, "high": 20}
    assert points["Margin headroom"]["low"] == pytest.approx(12.5)
    assert points["Service fit"]["low"] == pytest.approx(20 * 800 / 1100)
    assert result["score"]["high"] - result["score"]["low"] == pytest.approx(5, abs=.02)


def test_score_leaves_missing_components_pending_and_excludes_flagged_history():
    reference = historical_revenue_reference(load_history())
    assert reference["count"] == 270 and 0 < reference["low"] < reference["high"]
    result = opportunity_score({"declared": None, "serviceable": None}, {"cost": None, "scenarios": {}},
                               {"probability": {"low": .2, "high": .6}}, reference)
    assert result["score"] is None
    assert [row["points"] is not None for row in result["components"]] == [False, True, False, False]
