from types import SimpleNamespace

from copilot.manager_view import manager_sentences


def test_manager_summary_uses_the_shown_prices_odds_scope_and_next_step():
    scope = {"offer": {"lot": "Spanish Peninsula home delivery"}, "base_case": {"serviceable": 2_830}}
    pricing = {
        "base_case": {"indicative": True, "scenarios": {"balanced": {"price_eur": 1.39}}},
        "export_hold": "Confirm the parcel mix",
    }
    draft = SimpleNamespace(recommended_scenario="balanced", follow_ups=[])
    win = {"base_probability": .556}
    risk = {"rules": [{"base_points": 100, "name": "Peak multiplier"}]}
    sentences = manager_sentences("GO", draft, scope, pricing, win, risk)
    assert len(sentences) == 5
    for text, expected in zip(sentences, ("Spanish Peninsula", "€1.39 per parcel for internal planning only",
                                         "55.6%", "busiest days", "confirm the parcel mix")):
        assert expected in text
    partial = manager_sentences("GO PARTIAL", draft, scope, pricing, win, risk, deadline=True)
    assert partial[0].startswith("Bid only") and partial[-1] == "Next, confirm the tender is still open."


def test_manager_summary_for_blocked_and_unqualified_cases():
    blocker = "Buyer requires a single award for all lots."
    no_bid = manager_sentences("NO-GO", None, {}, {"bid_blocker": {"reason": blocker}}, {}, {})
    assert no_bid[0].startswith("Do not bid") and no_bid[1] == blocker
    discovery = manager_sentences("NURTURE", None, {"missing_core": ["weights", "geography"]}, {}, {}, {})
    assert discovery[0].startswith("Ask for more information")
    assert "parcel weights" in discovery[1] and "delivery destinations" in discovery[1]
