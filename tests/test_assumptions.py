import pytest

from copilot import assumptions, extract, feasibility, pricing, win_model
from test_extract import _mock_model


def test_bd_values_reprice_and_update_win_without_rewriting_evidence(monkeypatch):
    chunks = [{"doc": "bid.txt", "section": "Title", "text": "Opportunity notes", "date_if_any": None}]
    _mock_model(monkeypatch)
    original = extract.extract_profile(chunks)
    values = {
        "daily_volume_total": 3500,
        "geo_split": [{"label": "Spanish Peninsula", "share_pct": 80}, {"label": "France", "share_pct": 20}],
        "weight_mix": [{"label": "0.75–1kg", "share_pct": 100}],
        "dimension_mix": [{"label": "Standard cartons", "dimensions": "30 × 20 × 10 cm", "share_pct": 100}],
        "b2b_share": 0, "needs_returns": False, "price_vs_incumbent_pct": 18,
    }
    revised = assumptions.apply_overrides(original, values)
    scope = feasibility.assess_profile(revised)
    quote = pricing.price_opportunity(scope, chunks)
    win = win_model.assess_win(revised, scope)
    assert original.daily_volume_total.value is None
    assert revised.daily_volume_total.status == "assumption"
    assert revised.daily_volume_total.follow_up_question
    assert scope["serviceable"] == {"low": 2800, "high": 2800}
    assert quote["tier"] == "2001-3000"
    assert win["premium"] == 18 and win["premium_is_assumption"] and win["premium_warning"]
    assert assumptions.provisional_verdict(scope, quote, {"rules": []}) == "GO PARTIAL"
    assert assumptions.apply_overrides(original, {}) == original


@pytest.mark.parametrize("field,value", [
    ("daily_volume_total", {"low": 10, "high": 9}),
    ("geo_split", [{"label": "Spain", "share_pct": 101}]),
    ("b2b_share", 101), ("fx", 0), ("needs_returns", "false"),
])
def test_invalid_assumptions_are_rejected(monkeypatch, field, value):
    _mock_model(monkeypatch)
    profile = extract.extract_profile([{"doc": "bid.txt", "section": "Title", "text": "Notes", "date_if_any": None}])
    with pytest.raises(ValueError):
        assumptions.apply_overrides(profile, {field: value})
