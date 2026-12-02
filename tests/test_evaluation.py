import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from copilot import extract, feasibility, pricing, strategist
from copilot.ingest import ingest_file
from test_extract import _fact, _mock_model
from test_step7 import _reported


ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(("outside", "terms", "blocked"), [
    (True, "We will not accept a partial offer or split award.", True),
    (True, "We can accept a partial offer.", False),
    (False, "We will not accept a partial offer or split award.", False),
    (False, "The incumbent rate is €1.00 per parcel. Any bid must be 25% cheaper than the incumbent.", True),
    (False, "The incumbent rate is €1.00 per parcel. We would like a bid 25% cheaper than the incumbent.", False),
])
def test_confirmed_incompatible_deal_terms_block_bids_without_changing_internal_prices(
    monkeypatch, outside, terms, blocked
):
    share = 60 if outside else 100
    domestic = f"Spanish Peninsula: {share}%."
    international = "France: 40%." if outside else ""
    chunks = ingest_file("account.txt", (
        f"1,000 parcels/day. {domestic} {international} 0–1 kg: 100%. "
        f"30 × 20 × 10 cm: 100%. B2B: 0%. {terms}"
    ).encode())
    geo = [_fact(chunks, domestic, {"label": "Spanish Peninsula", "share_pct": share})]
    if outside:
        geo.append(_fact(chunks, international, {"label": "France", "share_pct": 40}))
    _mock_model(
        monkeypatch,
        declared_volume=_reported(chunks, "1,000 parcels/day", {
            "point": 1000, "low": None, "high": None, "period": "day", "scale": "units", "context": None,
        }),
        geo_split=geo,
        weight_mix=[_fact(chunks, "0–1 kg: 100%", {"label": "0–1 kg", "share_pct": 100})],
        dimension_mix=[_fact(chunks, "30 × 20 × 10 cm: 100%", {
            "label": "Standard carton", "dimensions": "30 × 20 × 10 cm", "share_pct": 100,
        })],
        b2b_share=_reported(chunks, "B2B: 0%", 0),
    )
    profile = extract.extract_profile(chunks)
    scope = feasibility.assess_profile(profile, chunks=chunks)
    report = pricing.price_opportunity(scope, chunks)
    decision = strategist.build_strategy_input(
        profile, {}, scope, report, {"probability": {"low": .2, "high": .4}}, {}, {"auto_no_go": False},
    )["pricing"]["strategy_constraints"]
    assert decision["required_verdict"] == ("NO-GO" if blocked else None)
    assert bool(decision["available_scenarios"]) != blocked
    assert bool(report.get("export_hold")) == blocked
    assert len(report["scenarios"]) == 3
    assert all(quote["actual_margin"] >= pricing.GUARDRAILS["minimum"] for quote in report["scenarios"].values())
    if blocked:
        assert report["bid_blocker"]["source"]["quote"] in terms


def test_backtest_and_project_document_display_the_same_live_evaluation():
    rows = json.loads((ROOT / "data/evaluation.json").read_text(encoding="utf-8"))["rows"]
    assert len(rows) == 5
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=45).run()
    backtest = next(tab for tab in app.tabs if tab.label == "Backtest & EDA")
    assert any(item.value == "Evaluation" for item in backtest.subheader)
    table = next(item.value for item in backtest.dataframe if "Pass/fail" in item.value)
    assert table.to_dict(orient="records") == rows
    document = (ROOT / "docs/PROJECT_DOCUMENT.md").read_text(encoding="utf-8")
    assert all("| " + " | ".join(row.values()) + " |" in document for row in rows)
