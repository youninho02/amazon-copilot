from unittest.mock import Mock

import pytest

from copilot import extract, feasibility, pricing, reconcile, risk
from test_extract import _chunks, _fact, _mock_model
from test_reconcile import AS_OF, _statement
from test_step7 import _distribution, _reported


def _rules(report):
    return {rule["id"]: rule for rule in report["rules"]}


def test_tecnomania_risk_tracks_tender_deadlines_payment_liability_and_peak(monkeypatch):
    chunks = _chunks("Opportunity1_Tecnomania.docx")
    liability = "minimum compensation level equivalent to the declared commercial value"
    _mock_model(
        monkeypatch,
        declared_volume=_reported(chunks, 'Total annual parcels (forecast),"2,920,000"', {
            "point": 2920000, "low": None, "high": None, "period": "year", "scale": "units", "context": "2027 forecast",
        }),
        geo_split=_distribution(chunks, "5.3"),
        weight_mix=_distribution(chunks, "5.4"),
        dimension_mix=_distribution(chunks, "5.5", dimensions=True),
        b2b_share=_reported(chunks, "currently represents approximately 6%", 6),
        returns_share=_reported(chunks, "Approx. 8.5% of forward shipments", 8.5),
        peak_multiplier=_reported(chunks, "Black Friday week,Approx. 5.0x", 5),
        payment_terms=_reported(chunks, "60 calendar days from invoice receipt", "60 calendar days"),
        liability_terms=_reported(chunks, liability, liability),
    )
    profile = extract.extract_profile(chunks)
    scope = feasibility.assess_profile(profile)
    report = risk.assess_risk(profile, scope, pricing.price_opportunity(scope, chunks),
                              reconcile.run_checks(chunks, profile, as_of=AS_OF))
    rules = _rules(report)

    assert rules["out_of_scope"]["value"]["low"] > .30
    assert rules["oversized"]["value"]["low"] == pytest.approx(.10)
    assert rules["peak"]["value"] == 5
    assert rules["capacity"]["status"] == "Evidence gap"
    assert rules["payment"]["value"] == 60 and rules["payment"]["points"]["low"] == 100
    assert rules["liability"]["points"]["low"] == 100 and "Legal" in rules["liability"]["follow_up"]
    assert rules["deadlines"]["value"] > 0
    assert any("11 September 2026" in citation["quote"] for citation in rules["deadlines"]["sources"])
    assert rules["margin"]["value"] >= .13 and not report["auto_no_go"]
    assert len(rules) == 14 and all(rule["reason"] and rule["sources"] for rule in rules.values())


def test_pink_papaya_risk_keeps_cash_signal_and_stakeholder_disagreement_cited(monkeypatch):
    chunks = _chunks("Opportunity2_PinkPapaya.docx")
    lucia = "operationally we could live with launching the new carrier on Spain first"
    marta = "I need to know France is real and coming, with a timeline."
    cash = "With our cash position that genuinely hurts."
    _mock_model(
        monkeypatch,
        peak_multiplier=_reported(chunks, "roughly six times a normal day", 6),
        client_cash_risk=_reported(chunks, cash, True),
        decision_makers=[
            _fact(chunks, lucia, {"name": "Lucía Ferrán", "role": "COO", "position": "Start in Spain"}),
            _fact(chunks, marta, {"name": "Marta Liaño", "role": "Co-founder", "position": "Requires a France timeline"}),
        ],
    )
    profile = extract.extract_profile(chunks)
    monkeypatch.setattr(reconcile, "generate_structured", Mock(
        return_value=reconcile.ContradictionPass.model_validate({"contradictions": [{
            "topic": "France", "statements": [
                _statement(chunks, "Lucía", "Accepts a Spain launch", lucia),
                _statement(chunks, "Marta Liaño", "Needs a France timeline", marta),
            ],
            "preferred_index": 0, "reason": "A Spain-first scope is feasible.",
            "follow_up_question": "Can another carrier handle France?",
        }]})
    ))
    reconciled = reconcile.reconcile_profile(profile, chunks, as_of=AS_OF)
    scope = feasibility.assess_profile(profile, reconciled)
    report = risk.assess_risk(profile, scope, pricing.price_opportunity(scope, chunks), reconciled.checks, reconciled)
    rules = _rules(report)

    assert rules["cash"]["value"] is True and rules["cash"]["points"]["low"] == 100
    assert any(item["quote"] == cash for item in rules["cash"]["sources"])
    assert rules["stakeholders"]["value"] is True and rules["contradictions"]["value"] == 1
    assert rules["peak"]["value"] == 6 and rules["assumptions"]["value"] > 0
    for key in ("margin", "payment", "premium", "deadlines"):
        assert rules[key]["status"] == "Unconfirmed"
        assert rules[key]["points"] == {"low": 0, "high": 100}
    assert 0 <= report["score"]["low"] < report["score"]["high"] <= 100


@pytest.mark.parametrize(("margin", "guardrail", "auto_no_go", "points"), [
    (.085, "AUTO NO-GO", True, 100), (.09, "VP APPROVAL REQUIRED", False, 100),
    (.12, "VP APPROVAL REQUIRED", False, 62.5), (.13, "OK (below target)", False, 50),
    (.21, "OK (at or above target)", False, 0),
])
def test_risk_keeps_financial_guardrails_distinct(monkeypatch, margin, guardrail, auto_no_go, points):
    chunks = [{"doc": "bid.txt", "section": "Title", "text": "Opportunity notes", "date_if_any": None}]
    _mock_model(monkeypatch)
    profile = extract.extract_profile(chunks)
    scope = feasibility.assess_profile(profile)
    quote = {"scenarios": {"balanced": {"price_eur": 1}}, "cost": {"cost_blended": 1 - margin}}
    report = risk.assess_risk(profile, scope, quote, reconcile.run_checks(chunks, profile, as_of=AS_OF))
    rule = _rules(report)["margin"]
    assert rule["guardrail"] == guardrail
    assert rule["points"] == pytest.approx({"low": points, "high": points})
    assert report["auto_no_go"] is auto_no_go
