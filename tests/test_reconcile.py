import json
from datetime import date
from pathlib import Path
from typing import get_origin
from unittest.mock import Mock

import pytest

from copilot import extract, reconcile
from copilot.ingest import ingest_file


AS_OF = date(2026, 12, 2)
RAW = Path(__file__).resolve().parents[1] / "data" / "raw"


def _chunks(filename):
    path = RAW / filename
    if not path.is_file():
        pytest.skip(f"Local challenge document unavailable: {filename}")
    return ingest_file(filename, path.read_bytes())


def _statement(chunks, who, what, quote):
    chunk = next(chunk for chunk in chunks if quote in chunk["text"])
    return dict(who=who, what=what, source_doc=chunk["doc"], source_section=chunk["section"], quote=quote)


def _profile(monkeypatch, chunks, **overrides):
    missing = dict(value=None, source_doc=None, source_section=None, quote=None,
                   confidence=None, status="missing", follow_up_question=None, alternatives=[])
    evidence = {
        name: [] if get_origin(field.annotation) is list else missing
        for name, field in extract.OpportunityEvidence.model_fields.items()
    }
    monkeypatch.setattr(extract, "generate_structured", Mock(
        return_value=extract.OpportunityEvidence.model_validate_json(json.dumps(evidence | overrides))
    ))
    return extract.extract_profile(chunks)


def test_rfqs_check_table_totals_peak_figures_and_passed_deadlines():
    chunks = _chunks("Opportunity1_Tecnomania.docx")
    checks = reconcile.run_checks(chunks, as_of=AS_OF)
    weight, = checks.table_issues
    assert weight.value.total_pct == 110 and weight.source_section.startswith("5.4")
    overdue = {finding.date: finding for finding in checks.date_findings if finding.status == "passed"}
    assert "submission" in overdue[date(2026, 9, 11)].event.lower()
    assert "award" in overdue[date(2026, 11, 6)].event.lower()
    assert any(finding.date == date(2027, 1, 1) and finding.status == "upcoming"
               for finding in checks.date_findings)
    assert any(finding.date == date(2026, 6, 22) and finding.status == "past"
               for finding in checks.date_findings)
    peak, = checks.figure_issues
    assert peak.reported_value == 6 and peak.implied_value == pytest.approx(5 * 7 * 64 / 273)
    assert "Q1–Q3" in peak.calculation and peak.assumption and len(peak.sources) == 12
    assert peak.follow_up_question


def test_growth_conflict_keeps_baseline_forecast_and_growth_sources(monkeypatch):
    chunks = _chunks("Opportunity1_Tecnomania.docx")
    baseline = _statement(chunks, "Company snapshot", "FY2025 expected annual volume",
                          "Annual parcels shipped,Approx. 2.92 million (FY2025 expected)")
    forecast = _statement(chunks, "Tender forecast", "2027 projected annual volume",
                          'Total annual parcels (forecast),"2,920,000"')
    growth = _statement(chunks, "Tender forecast", "Forecast assumes growth from FY2025",
                        "Forecasts are based on FY2025 actuals plus our 27% projected growth")

    def volume(statement, point, scale, context):
        return dict(
            source_doc=statement["source_doc"], source_section=statement["source_section"],
            quote=statement["quote"], confidence="high", status="stated", follow_up_question=None,
            value=dict(point=point, low=None, high=None, scale=scale, period="year", context=context),
        )

    profile = _profile(
        monkeypatch, chunks, declared_volume=volume(forecast, 2920000, "units", "2027 forecast") | {
            "alternatives": [volume(baseline, 2.92, "million", "FY2025 expected")]
        },
    )
    model = Mock(return_value=reconcile.ContradictionPass.model_validate({
        "contradictions": [{
            "topic": "FY2025 vs 2027 volume", "statements": [baseline, forecast, growth],
            "preferred_index": 1, "reason": "The forecast table is specific to the tender year.",
            "follow_up_question": "Which FY2025 baseline and 2027 forecast should the bid use?",
        }],
    }))
    monkeypatch.setattr(reconcile, "generate_structured", model)
    result = reconcile.reconcile_profile(profile, chunks, as_of=AS_OF)

    model.assert_called_once()
    conflict, = result.contradictions
    assert len(conflict.statements) == 3 and conflict.statements[conflict.preferred_index].quote == forecast["quote"]
    assert conflict.follow_up_question in result.follow_up_questions
    issue = next(issue for issue in result.checks.figure_issues if issue.kind == "volume_growth")
    assert issue.reported_value == 27 and issue.implied_value == 0
    assert len(issue.sources) == 3


def test_france_disagreement_pairs_attributed_quotes_and_dates(monkeypatch):
    chunks = _chunks("Opportunity2_PinkPapaya.docx")
    lucia = _statement(chunks, "Lucía Ferrán", "Can launch in Spain first if France has a real plan",
                       "operationally we could live with launching the new carrier on Spain first")
    marta = _statement(chunks, "Marta Liaño", "Requires a concrete France timeline even if phased",
                       "I need to know France is real and coming, with a timeline.")
    invented = marta | {"source_section": "Invented email"}
    contract = {"topic": "France launch", "statements": [lucia, marta], "preferred_index": 0,
                "reason": "Use Spain-first as a conditional planning basis and confirm whether France is mandatory.",
                "follow_up_question": "Would both decision makers accept a Spain-only award with another carrier for France?"}
    profile = _profile(monkeypatch, chunks)
    model = Mock(return_value=reconcile.ContradictionPass.model_validate({
        "contradictions": [contract, contract | {"statements": [lucia, invented]}],
    }))
    monkeypatch.setattr(reconcile, "generate_structured", model)
    result = reconcile.reconcile_profile(profile, chunks, as_of=AS_OF)

    model.assert_called_once()
    conflict, = result.contradictions
    assert conflict.statements[0].who == "Lucía Ferrán"
    assert conflict.statements[1].who == "Marta Liaño"
    assert [statement.source_date for statement in conflict.statements] == ["2026-06-12", "2026-06-13"]
    assert conflict.reason and conflict.follow_up_question in result.follow_up_questions
    assert result.unverified_contradictions == 1


def test_deadlines_close_to_today_are_distinct_from_historical_dates():
    chunks = ingest_file(
        "tender.csv",
        b'Milestone,Date\nRFQ issued,2026-10-01\nSubmission deadline,2026-12-02\nAward decision,"December 16, 2026"',
    )
    checks = reconcile.run_checks(chunks, as_of=AS_OF)
    statuses = {finding.event: finding.status for finding in checks.date_findings}
    assert statuses == {"RFQ issued": "past", "Submission deadline": "due_today", "Award decision": "due_soon"}
