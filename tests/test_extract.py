import csv
import json
from pathlib import Path
from typing import get_args, get_origin
from unittest.mock import Mock

import pytest

from copilot import extract
from copilot.ingest import ingest_file


ROOT = Path(__file__).resolve().parents[1]


def _chunks(filename):
    path = ROOT / "data" / "raw" / filename
    if not path.is_file():
        pytest.skip(f"Local challenge document unavailable: {filename}")
    return ingest_file(filename, path.read_bytes())


def _fact(chunks, quote, value, **overrides):
    source = next(chunk for chunk in chunks if quote in chunk["text"])
    return {
        "value": value,
        "source_doc": source["doc"],
        "source_section": source["section"],
        "quote": quote,
        "confidence": "high",
        "status": "stated",
        "follow_up_question": None,
    } | overrides


def _mock_model(monkeypatch, **overrides):
    missing = {
        "value": None,
        "source_doc": None,
        "source_section": None,
        "quote": None,
        "confidence": None,
        "status": "missing",
        "follow_up_question": None,
        "alternatives": [],
    }
    data = {
        name: [] if get_origin(field.annotation) is list else missing
        for name, field in extract.OpportunityEvidence.model_fields.items()
    }
    evidence = extract.OpportunityEvidence.model_validate_json(json.dumps(data | overrides))
    model = Mock(return_value=evidence)
    monkeypatch.setattr(extract, "generate_structured", model)
    return model


@pytest.mark.parametrize("earlier_quote, premium", [
    ("Your previous budgetary rate was €1.60 per parcel, 60% higher than our incumbent.", 60),
    ("The prior quote was €1.605 per parcel, 60.5% above the incumbent.", 60.5),
    ("", None),
])
def test_extracts_the_explicit_previous_premium_without_using_a_required_discount(monkeypatch, earlier_quote, premium):
    demand = "Any new bid must be 25% cheaper than the incumbent."
    chunks = ingest_file("account.txt", f"{earlier_quote} {demand}".encode())
    _mock_model(monkeypatch)
    observed = extract.extract_profile(chunks).price_vs_incumbent_pct
    assert observed.value == premium
    if premium is not None:
        assert observed.source_doc == "account.txt"
        assert observed.quote in earlier_quote
        assert demand not in observed.quote


def test_tecnomania_annual_volume_and_weight_table(monkeypatch):
    chunks = _chunks("Opportunity1_Tecnomania.docx")
    forecast = _fact(chunks, 'Total annual parcels (forecast),"2,920,000"', {
        "point": 2920000, "low": None, "high": None, "scale": "units",
        "period": "year", "context": "2027 forecast",
    })
    expected = _fact(chunks, "Approx. 2.92 million (FY2025 expected)", {
        "point": 2.92, "low": None, "high": None, "scale": "million",
        "period": "year", "context": "FY2025 expected",
    })
    weight = _fact(chunks, "20 - 30 kg,4%", {"label": "20 - 30 kg", "share_pct": 4})
    model = _mock_model(
        monkeypatch, declared_volume=forecast | {"alternatives": [expected]}, weight_mix=[weight]
    )

    profile = extract.extract_profile(chunks)

    model.assert_called_once()
    assert model.call_args.args[2] is extract.OpportunityEvidence
    assert json.loads(model.call_args.args[1]) == chunks
    assert profile.daily_volume_total.value.point == pytest.approx(2920000 / 365)
    assert "divide by 365 days" in profile.daily_volume_total.value.conversion
    assert profile.declared_volume.alternatives[0].value.context == "FY2025 expected"
    assert profile.weight_mix[0].value.share_pct == 4
    issue, = profile.table_issues
    assert issue.value.total_pct == 110
    assert issue.source_section.startswith("5.4")
    assert issue.follow_up_question in profile.follow_up_questions


def test_pink_papaya_preserves_daily_range_dates_and_open_returns(monkeypatch):
    chunks = _chunks("Opportunity2_PinkPapaya.docx")
    reported = _fact(chunks, "about 3,800 parcels a day", {
        "point": 3800, "low": None, "high": None, "scale": "units", "period": "day", "context": None,
    })
    earlier = _fact(chunks, "around 3,500-4,000 parcels a day", {
        "point": None, "low": 3500, "high": 4000, "scale": "units", "period": "day", "context": None,
    })
    date_fact = _fact(chunks, "Saturday, 13 June 2026, 10:22", {
        "event": "Email response", "date_text": "13 June 2026", "iso_date": "2026-06-13",
    }, status="derived")
    peak = _fact(chunks, "roughly six times a normal day", 6)
    _mock_model(
        monkeypatch, declared_volume=reported | {"alternatives": [earlier]},
        dates=[date_fact], peak_multiplier=peak | {"alternatives": []},
    )

    profile = extract.extract_profile(chunks)
    assert profile.daily_volume_total.value.point == 3800
    alternate = profile.daily_volume_total.alternatives[0].value
    assert (alternate.point, alternate.low, alternate.high) == (None, 3500, 4000)
    assert profile.dates[0].value.iso_date.isoformat() == "2026-06-13"
    assert profile.peak_multiplier.value == 6
    assert profile.needs_weekend.status == "assumption"
    assert profile.needs_weekend.value == "likely"
    assert "our sales spike Thursday to Sunday" in profile.needs_weekend.quote
    assert profile.needs_weekend.follow_up_question in profile.follow_up_questions
    assert profile.needs_returns.value is None
    assert profile.needs_returns.follow_up_question in profile.follow_up_questions


def test_invalid_citation_and_invented_number_become_missing(monkeypatch):
    chunks = ingest_file("notes.txt", b"Retailer reports 10% returns.")
    fake_company = _fact(chunks, "Retailer", "Invented", source_section="fictional")
    inflated = _fact(chunks, "10% returns", 20)
    assumption = _fact(
        chunks, "Retailer", 4, status="assumption",
        follow_up_question="Is there any business-address volume?",
    )
    _mock_model(
        monkeypatch,
        company=fake_company | {"alternatives": []},
        returns_share=inflated | {"alternatives": []},
        b2b_share=assumption | {"alternatives": []},
    )

    profile = extract.extract_profile(chunks)
    assert profile.unverified_citations == 2
    assert profile.company.status == profile.returns_share.status == "missing"
    assert profile.company.value is profile.returns_share.value is None
    assert profile.b2b_share.status == "assumption" and profile.b2b_share.value is None
    assert profile.b2b_share.follow_up_question in profile.follow_up_questions


def test_taxonomies_match_historical_data():
    with (ROOT / "data" / "historical_clean.csv").open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))
    assert set(get_args(extract.Industry)) == {row["industry"] for row in rows}
    assert set(get_args(extract.PainCategory)) == {row["pain"] for row in rows}
