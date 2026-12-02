import json
from unittest.mock import Mock

import pytest

from copilot import strategist


def _input(*, margin=.17):
    scope = {
        "offer": {"lot": "Spanish Peninsula B2C home delivery"},
        "serviceable": {"low": 2800, "high": 3150},
        "sources": [{"document": "Tender.txt", "section": "Scope", "quote": "Peninsula deliveries at 2,800 parcels per day."}],
    }
    pricing = {
        "scenarios": {"balanced": {"price_eur": 1.41, "actual_margin": margin}},
        "walk_away_eur": 1.35,
        "guardrails": {"minimum_margin": "13%", "auto_no_go_below": "9%"},
    }
    return strategist.build_strategy_input({}, {}, scope, pricing, {"probability": {"low": .58, "high": .70}},
                                           {"score": None, "margin": margin}, {"auto_no_go": False, "level": "Medium"})


def _draft(**changes):
    def claim(text):
        return {"text": text, "evidence_ids": ["E1"]}

    return strategist.Strategy.model_validate({
        "verdict": "GO PARTIAL", "lot": "Spanish Peninsula B2C home delivery", "recommended_scenario": "balanced",
        "reasons": [claim("The documented lane covers 2,800 parcels per day."), claim("Keep the bid to home delivery."),
                    claim("Confirm the parcel mix before committing.")],
        "executive_summary": [claim("Advance a limited bid."), claim("The win estimate starts at 58%.")],
        "risk_assessment": claim("The package mix remains an open question."),
        "commercial_strategy": claim("Position home delivery as a dedicated lot."),
        "negotiation": [{"scenario": "balanced", "when_to_use": claim("Open on the verified lane."),
                         "concessions": claim("Offer phased onboarding."), "walk_away": claim("Walk away below €1.350.")}],
        "follow_ups": [{"action": "Confirm the mix", "owner": "Business Development",
                        "question": "Could you confirm the parcel mix?", "evidence_ids": ["E1"]}],
        "client_email": {"subject": "Confirming the parcel mix",
                         "body": "Hello,\n\nCould you confirm the parcel mix?\n\nThanks,\nAmazon Shipping"},
        **changes,
    })


def test_regenerates_unsupported_numbers_with_same_pipeline_json(monkeypatch):
    inputs = _input()
    good = _draft()
    bad = good.model_copy(update={"client_email": good.client_email.model_copy(update={"body": "Could you confirm the 8,000 parcels?"})})
    model = Mock(side_effect=[bad, good])
    monkeypatch.setattr(strategist, "generate_structured", model)

    assert strategist.generate_strategy(inputs) == good
    requests = [call.args for call in model.call_args_list]
    assert len(requests) == 2
    assert json.loads(requests[0][1]) == json.loads(requests[1][1]) == inputs
    assert requests[0][0] != requests[1][0]
    assert "8,000" not in requests[1][0]


@pytest.mark.parametrize("text", ["58.5%", "3.8k", "nine hundred", "2800%", "2,801", "2 801", "-2800", "2026-03-11", ".9", "½"])
def test_rejects_unsupported_numeric_claims_in_nested_negotiation_text(monkeypatch, text):
    draft = _draft()
    draft.negotiation[0].walk_away.text = f"The threshold is {text}."
    model = Mock(return_value=draft)
    monkeypatch.setattr(strategist, "generate_structured", model)

    with pytest.raises(strategist.StrategyValidationError, match="numbers"):
        strategist.generate_strategy(_input())
    assert model.call_count == 3


def test_actual_margin_forces_no_go_but_wrong_tier_counterfactual_does_not(monkeypatch):
    valid = _draft(verdict="NO-GO", lot=None, recommended_scenario=None, negotiation=[])
    model = Mock(side_effect=[_draft(), valid])
    monkeypatch.setattr(strategist, "generate_structured", model)
    low = _input(margin=.085)
    assert low["pricing"]["strategy_constraints"]["required_verdict"] == "NO-GO"
    assert strategist.generate_strategy(low).verdict == "NO-GO"

    normal = _input(margin=.09)
    normal["pricing"]["margin_at_risk"] = {"balanced": {"real_margin": .08, "guardrail": "AUTO NO-GO"}}
    assert normal["pricing"]["strategy_constraints"]["required_verdict"] is None
    assert normal["pricing"]["strategy_constraints"]["available_scenarios"] == []


@pytest.mark.parametrize("change", [
    {"lot": "Mainland Spain and France"},
    {"recommended_scenario": "aggressive"},
    {"executive_summary": []},
    {"reasons": []},
    {"negotiation": []},
    {"client_email": {"subject": "Our win probability", "body": "Could you confirm the mix?"}},
    {"client_email": {"subject": "Preparing the bid", "body": "Could you clarify the 58%?"}},
])
def test_regenerates_invalid_grounding_and_output_shape(monkeypatch, change):
    model = Mock(side_effect=[_draft(**change), _draft()])
    monkeypatch.setattr(strategist, "generate_structured", model)
    assert strategist.generate_strategy(_input()) == _draft()
    assert model.call_count == 2
