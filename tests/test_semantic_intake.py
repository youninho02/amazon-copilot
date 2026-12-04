from pathlib import Path

import pytest

from copilot import extract, pricing
from copilot.assumptions import provisional_verdict
from copilot.audit import dangerous_goods_export_hold
from copilot.feasibility import assess_profile
from copilot.ingest import ingest_file
from test_extract import _fact, _mock_model

SAMPLES = Path(__file__).resolve().parents[1] / "data" / "samples"


def _chunks(name):
    p = SAMPLES / name
    return ingest_file(p.name, p.read_bytes())


def _shipping_inputs(chunks, headline, daily, lanes, bands, b2b=0):
    return {
        "declared_volume": _fact(chunks, headline, {
            "point": daily, "low": None, "high": None, "scale": "units", "period": "day", "context": None,
        }) | {"alternatives": []},
        "geo_split": [_fact(chunks, quote, {"label": region, "share_pct": share}) for region, share, quote in lanes],
        "weight_mix": [_fact(chunks, quote, {"label": label, "share_pct": share}) for label, share, quote in bands],
        "b2b_share": _fact(chunks, "B2B: 0%" if b2b == 0 else "35% of shipments", b2b) | {"alternatives": []},
    }


def test_weekly_count_tables_supply_both_distributions(monkeypatch):
    chunks = _chunks("opportunity11_lince_weekly.md")
    _mock_model(monkeypatch, b2b_share=_fact(chunks, "B2B: 0%", 0) | {"alternatives": []})
    scope = assess_profile(extract.extract_profile(chunks), chunks=chunks)
    assert scope["declared"]["low"] == 2500
    assert scope["serviceable"]["low"] == 2082
    assert "17,500" in scope["conversion"]
    assert scope["offer"]["regions"] == ["Spanish Peninsula"]
    assert pricing.price_opportunity(scope, chunks)["tier"] == "2001-3000"
    assert scope["weekly_dispatch"]["volume"] == 2429


@pytest.mark.parametrize("filename, headline, daily, lanes, bands, expected, verdict", [
    ("opportunity10_brisa_es.txt", "1.700 paquetes al día", 1700,
     [("Península", 88, "Península 88%"), ("Baleares", 3, "Baleares 3%"), ("Canarias", 9, "Canarias 9%")],
     [("0–0,5 kg", 50, "0–0,5 kg: 50%"), ("0,5–1 kg", 30, "0,5–1 kg: 30%"), ("1–2 kg", 20, "1–2 kg: 20%")],
     1547, "GO PARTIAL"),
    ("opportunity12_cumbre_dg.txt", "1,000 parcels a day", 1000,
     [("Spanish Peninsula", 100, "100% to the Spanish Peninsula")],
     [("0–2 kg", 60, "0–2 kg: 60%"), ("2–5 kg", 30, "2–5 kg: 30%"), ("5–10 kg", 10, "5–10 kg: 10%")],
     820, "GO PARTIAL"),
    ("opportunity13_lumen_target.eml", "4,500 parcels a day", 4500,
     [("Spanish Peninsula", 100, "100% to the Spanish Peninsula")],
     [("0-0.5 kg", 70, "0-0.5 kg: 70%"), ("0.5-1 kg", 30, "0.5-1 kg: 30%")],
     4500, "GO"),
])
def test_source_scope_is_normalized_before_pricing(monkeypatch, filename, headline, daily, lanes, bands, expected, verdict):
    chunks = _chunks(filename)
    _mock_model(monkeypatch, **_shipping_inputs(chunks, headline, daily, lanes, bands))
    scope = assess_profile(extract.extract_profile(chunks), chunks=chunks)
    price = pricing.price_opportunity(scope, chunks)
    assert scope["base_case"]["serviceable"] == expected
    assert provisional_verdict(scope, price, {"rules": []}) == verdict
    assert scope["offer"]["lot"]
    if "lumen" in filename:
        assert price["soft_target_gap"]["gap_eur"] == pytest.approx(.06, abs=.004)
        assert not price.get("bid_blocker")
    if "cumbre" in filename:
        assert scope["hazard_partition"]["excluded_share_pct"] == 18
    assert not price.get("export_hold")


def test_partition_cannot_clear_another_forbidden_flow():
    chunks = ingest_file("facts.txt", b"UN2037 gas cartridges. Other ADR class 2 products require a specialist carrier.")
    first = chunks[0]
    scoped = {"excluded_sources": [[first["doc"], first["section"], "UN2037 gas cartridges."]]}
    assert dangerous_goods_export_hold(chunks, partition=scoped)


def test_legacy_demo_profile_gets_defaults_with_new_schema():
    import json
    snapshot = SAMPLES.parent / "cache" / "demo-tecnomania.json"
    payload = json.loads(snapshot.read_text(encoding="utf-8"))["profile"]
    payload.pop("scope_observations", None)
    payload.pop("extraction_notice", None)
    profile = extract.OpportunityProfile.model_validate(payload)
    assert profile.extraction_notice is None
    assert profile.scope_observations == []


def test_word_extraction_retries_once_on_the_same_click(monkeypatch):
    chunks = _chunks("Opportunity4_UmbralLiving.docx")
    response = _mock_model(monkeypatch)
    good = response.return_value
    response.side_effect = [RuntimeError("Transient extraction error"), good]
    profile = extract.extract_profile(chunks)
    assert response.call_count == 2
    assert profile.extraction_notice is None


def test_session_discards_previous_build_without_breaking_offline_demo():
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_file(str(SAMPLES.parents[1] / "app.py"), default_timeout=45)
    app.session_state.analysis_build = "stale-build"
    app.session_state.saved_analyses = {"old": {"opportunity_profile": {"legacy": True}}}
    app.run()
    assert "old" not in app.session_state.saved_analyses
    next(b for b in app.button if b.label == "Load demo: Pink Papaya").click().run()
    decision = next(tab for tab in app.tabs if tab.label == "Decision")
    assert any(item.value == "GO" for item in decision.subheader)
    assert any(metric.label == "Recommended pricing option" and metric.value == "Balanced" for metric in decision.metric)


def test_classified_region_uses_verified_original_label(monkeypatch):
    source = "2,000 parcels a day. Իսպանական թերակղզի 100%. 0–1 kg at 100%. B2B: 0%. All cartons are within 40 x 30 x 20 cm."
    chunks = ingest_file("facts.txt", source.encode())
    label = "Իսպանական թերակղզի"
    _mock_model(
        monkeypatch, **_shipping_inputs(chunks, "2,000 parcels a day", 2000, [(label, 100, label + " 100%")],
                                       [("0–1 kg", 100, "0–1 kg at 100%")]),
        scope_observations=[_fact(chunks, label + " 100%", {
            "label": label, "category": "Spanish Peninsula", "share_pct": 100,
        })],
    )
    scope = assess_profile(extract.extract_profile(chunks), chunks=chunks)
    assert scope["offer"]["regions"] == ["Spanish Peninsula"]
    assert scope["serviceable"]["low"] == 2000
