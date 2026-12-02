import json
from unittest.mock import Mock

import pytest

from copilot import strategist


def _input(*, margin=.17):
    scope = {
        "offer": {"lot": "Spanish Peninsula B2C home delivery", "sources": [
            {"document": "CONTEXT.md", "section": "Service", "quote": "Limits: max 15 kg, max 80x80x60 cm."},
        ]},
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
    assert json.loads(requests[0][1]) == inputs
    retry = json.loads(requests[1][1])
    assert {"text": "Could you confirm the 8,000 parcels?", "reason": "unsupported numbers"} in retry.pop("rejected_draft_feedback")
    assert retry == inputs
    assert requests[0][0] != requests[1][0]
    assert "8,000" not in requests[1][0]
    assert "Keep all prose qualitative." in requests[1][0]
    assert "Use the literal keys of the evidence object as evidence_ids." in requests[1][0]


def test_exhausted_validation_uses_template_without_changing_code_verdict(monkeypatch):
    inputs = _input(margin=.085)
    model = Mock(return_value=_draft())
    monkeypatch.setattr(strategist, "generate_structured", model)
    result, used_template = strategist.resolve_strategy(inputs)
    assert model.call_count == 3
    assert used_template and result.verdict == "NO-GO" and result.lot is None
    assert result.executive_summary and result.client_email.body
    assert strategist.validate_strategy(result, inputs)


@pytest.mark.parametrize("claim", ["The shipment weighs 2,800 kg.", "We can also serve France."])
def test_rejects_the_two_status_audit_probes(claim):
    draft = _draft()
    draft.reasons[0].text = claim
    assert not strategist.validate_strategy(draft, _input())


@pytest.mark.parametrize("claim", [
    "We deliver to Portugal and Italy.", "Canary Islands, Ceuta and Melilla are covered.",
    "Lockers and PUDO are included.", "We will handle returns.", "We accept B2B pallets.",
    "We can handle packages over 15 kg.", "We offer delivery over 80x80x60 cm.",
    "We can carry 20 kg parcels.", "Shipments of 80 x 80 x 61 cm are eligible.",
    "We cannot deliver to Portugal, but we can serve France.",
    "We cannot deliver to Portugal and can deliver to France.",
    "We can serve not only the Peninsula but also France.",
    "France is supported, even if Portugal is excluded.",
    "We serve France without lockers.",
    "We plan to serve France after we confirm eligibility.",
])
def test_rejects_service_promises_despite_other_qualifiers(claim):
    draft = _draft()
    draft.client_email.body = f"Hello,\n{claim}\nCould you confirm the parcel mix?"
    assert not strategist.validate_strategy(draft, _input())


@pytest.mark.parametrize("claim", [
    "We cannot serve France, Italy or Portugal.", "Parcels over 15 kg are excluded.",
    "France and Portugal cannot be served.", "Lockers and returns are outside scope.",
    "We offer Peninsula home delivery without PUDO.", "France would stay with a separate carrier.",
    "Could you confirm how returns should be handled?", "We serve the Peninsula, excluding France and Italy.",
    "We serve the Peninsula, but not France.", "France isn't supported.", "France is not a supported destination.",
])
def test_accepts_explicit_exclusions_and_non_offer_discussion(claim):
    draft = _draft()
    draft.reasons[1].text = claim
    assert strategist.validate_strategy(draft, _input())


def test_number_keeps_its_entity_and_source_even_with_the_same_unit():
    inputs = _input()
    inputs["evidence"]["E1"]["quote"] += " France is 18% of volume, and Italy is 5% of volume."
    draft = _draft()
    draft.reasons[1].text = "France accounts for 18% of volume."
    assert strategist.validate_strategy(draft, inputs)
    draft.reasons[1].text = "Italy accounts for 18% of volume."
    assert not strategist.validate_strategy(draft, inputs)
    draft.executive_summary[1].text = "The contribution margin starts at 58%."
    draft.reasons[1].text = "France accounts for 18% of volume."
    assert not strategist.validate_strategy(draft, inputs)


def test_price_preserves_its_basis_and_daily_volume_preserves_its_period():
    draft = _draft()
    draft.negotiation[0].walk_away.text = "Walk away below €1.350 per parcel."
    assert strategist.validate_strategy(draft, _input())
    draft.negotiation[0].walk_away.text = "Walk away below €1.350 per kg."
    assert not strategist.validate_strategy(draft, _input())
    draft = _draft()
    draft.reasons[0].text = "The documented lane covers 2,800 parcels per week."
    assert not strategist.validate_strategy(draft, _input())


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
