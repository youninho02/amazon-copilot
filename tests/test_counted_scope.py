from io import BytesIO
from pathlib import Path
from unittest.mock import Mock

import pytest
from docx import Document
from PIL import Image, ImageDraw
from streamlit.testing.v1 import AppTest

from copilot import extract, feasibility, pricing, reconcile, strategist
from copilot.assumptions import provisional_verdict
from copilot.audit import dangerous_goods_export_hold, source_trap_flags
from copilot.ingest import ingest_file
from copilot.win_model import assess_win
from test_extract import _fact, _mock_model


def _bundled_tender(group, excluded_profile, procurement):
    doc = Document()
    doc.add_heading("Delivery tender", level=1)
    doc.add_paragraph("The annual parcel forecast is 150,000 for 2027.")
    table = doc.add_table(rows=0, cols=3)
    for fields in (
        (group, "Delivery and packed profile", "Annual parcels"),
        ("A", "Peninsular Spain home delivery, 3 kg, 36 × 28 × 20 cm. No returns.", "108,000"),
        ("B", excluded_profile, "12,000"),
        ("C", "Balearics home delivery, 3 kg, 36 × 28 × 20 cm. No ADR class 2 goods.", "30,000"),
    ):
        for cell, value in zip(table.add_row().cells, fields):
            cell.text = value
    doc.add_heading("Procurement reply", level=1)
    doc.add_paragraph(procurement)
    buffer = BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


@pytest.mark.parametrize("group, excluded_profile, procurement", [
    ("Lot", "Peninsular Spain home delivery, 2 kg, 30 × 23 × 18 cm. Dangerous Goods Category 2.",
     "The three lots form a single bundled award."),
    ("Flow", "Peninsular Spain parcel lockers, 2 kg, 30 × 23 × 18 cm.",
     "Procurement requires one carrier for all flows."),
])
def test_ineligible_mandatory_group_blocks_the_whole_bid(monkeypatch, group, excluded_profile, procurement):
    chunks = ingest_file("tender.docx", _bundled_tender(group, excluded_profile, procurement))
    _mock_model(monkeypatch)
    profile = extract.extract_profile(chunks)
    scope = feasibility.assess_profile(profile, chunks=chunks)
    quote = pricing.price_opportunity(scope, chunks)
    assert provisional_verdict(scope, quote, {"rules": []}) == "NO-GO"
    assert scope["offer"]["lot"] is None
    assert scope["count_evidence"]["serviceable_count"] == {"low": 138000, "high": 138000}
    assert "Outside scope" in scope["count_evidence"]["rows"][1]["status"]
    assert not quote["scenarios"] and not quote.get("base_case") and quote["export_hold"]
    assert assess_win(profile, scope)["probability"] is None


def test_optional_or_negated_requirements_do_not_block_a_counted_tender(monkeypatch):
    _mock_model(monkeypatch)
    data = _bundled_tender("Lot", "Peninsular Spain home delivery, 2 kg, 30 × 23 × 18 cm. No ADR class 2 goods.",
                           "The three lots form a single bundled award.")
    chunks = ingest_file("tender.docx", data)
    scope = feasibility.assess_profile(extract.extract_profile(chunks), chunks=chunks)
    assert not scope.get("bid_blocker")


def test_mandatory_dangerous_goods_tender_shows_revised_scope_and_holds(monkeypatch):
    root = Path(__file__).resolve().parents[1]
    failing = Mock(side_effect=RuntimeError("Structured response unavailable"))
    for module in (extract, reconcile, strategist):
        monkeypatch.setattr(module, "generate_structured", failing)
    data = _bundled_tender("Lot", "Peninsular Spain home delivery, 2 kg, 30 × 23 × 18 cm. Dangerous Goods Category 2.",
                           "The three lots form a single bundled award.")
    app = AppTest.from_file(str(root / "app.py"), default_timeout=45).run()
    app.file_uploader[0].set_value([("tender.docx", data, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")]).run()
    next(button for button in app.button if button.label == "Analyse opportunity").click().run()
    assert not app.exception
    tabs = {tab.label: tab for tab in app.tabs}
    assert any(item.value == "NO-GO" for item in tabs["Decision"].subheader)
    assert any(metric.label == "Win probability" and metric.value == "Held" for metric in tabs["Decision"].metric)
    assert any("Lots A and C" in item.value and "138,000" in item.value for item in tabs["Feasibility"].caption)
    lots = next(item.value for item in tabs["Feasibility"].dataframe if "Eligibility" in item.value)
    assert "Outside scope" in lots.set_index("Group").loc["Lot B", "Eligibility"]
    assert not tabs["Pricing"].get("download_button")
    assert any("Win probability is on hold" in item.value for item in tabs["Win Probability"].info)


@pytest.mark.parametrize("filename, verdict, volume, period_count", [
    ("Opportunity3_BrumaAtelier.docx", "GO", (1329, 1329), 444000),
    ("Opportunity4_UmbralLiving.docx", "GO PARTIAL", (1836, 1836), 670000),
    ("Opportunity5_NubeYHilo.docx", "GO PARTIAL", (335, 355), 10200),
    ("Opportunity6_OrillaClub.docx", "NO-GO", (526, 526), 48000),
])
def test_counted_scope_uses_cited_counts_without_model_arithmetic(monkeypatch, filename, verdict, volume, period_count):
    sample = Path(__file__).resolve().parents[1] / "data" / "samples" / filename
    chunks = ingest_file(filename, sample.read_bytes())
    _mock_model(monkeypatch)
    scope = feasibility.assess_profile(extract.extract_profile(chunks), chunks=chunks)
    quote = pricing.price_opportunity(scope, chunks)
    assert provisional_verdict(scope, quote, {"rules": []}) == verdict
    assert tuple(scope["serviceable"].values()) == volume
    assert scope["count_evidence"]["serviceable_count"]["low"] == period_count
    if "Bruma" in filename:
        assert quote["tier_comparison"]["normal"]["tier"] == "901-1200"
        assert quote["tier_comparison"]["planning"]["tier"] == "1201-1500"
    elif "Umbral" in filename:
        assert "Lots A and B" in scope["offer"]["lot"]
        fees = quote["premium_comparison"]
        assert fees["fees_per_parcel"] == pytest.approx((125000 * .35 + 45000 * .10) / 670000)
        assert fees["target_eur"] == 3.05
        assert fees["with_fees_eur"]["aggressive"] > fees["target_eur"]
        assert not quote.get("export_hold")
        assert all(flag.trap.id != "T35" for flag in source_trap_flags(chunks))
    elif "Nube" in filename:
        assert scope["offer"]["regions"] == ["Spanish Peninsula"]
        assert quote["pilot_comparison"]["floor_eur"] > 2.70
    else:
        assert scope["declared"]["low"] == 789
        assert scope["offer"]["lot"] is None
        assert quote["bid_blocker"]


def test_scanned_page_requires_a_readable_copy_and_sets_nurture():
    page = Image.new("RGB", (200, 200), "white")
    ImageDraw.Draw(page).text((10, 10), "Image-only tender", fill="black")
    output = BytesIO()
    page.save(output, format="PDF")
    chunks = ingest_file("scan.pdf", output.getvalue())
    scope = feasibility.assess_profile(extract.extract_profile(chunks), chunks=chunks)
    quote = pricing.price_opportunity(scope, chunks)
    assert scope["declared"] is None and scope["offer"]["lot"] is None
    assert "scan.pdf, Page 1" in scope["read_questions"][0]
    assert not quote["scenarios"]
    assert provisional_verdict(scope, quote, {"rules": []}) == "NURTURE"


@pytest.mark.parametrize("clearance", ["No dangerous goods.", "The parcels are non-dangerous.", "No restricted contents."])
def test_scope_wide_dangerous_goods_clearance_removes_the_hold(clearance):
    chunks = ingest_file("tender.txt", f"Shipments include aerosols. {clearance}".encode())
    assert dangerous_goods_export_hold(chunks) is None
    assert all(flag.trap.id != "T35" for flag in source_trap_flags(chunks))


def test_word_profile_can_recover_verified_counts_if_provider_fails(monkeypatch):
    sample = Path(__file__).resolve().parents[1] / "data/samples/Opportunity4_UmbralLiving.docx"
    chunks = ingest_file(sample.name, sample.read_bytes())
    model = _mock_model(monkeypatch)
    model.side_effect = RuntimeError("Structured response incomplete")
    profile = extract.extract_profile(chunks)
    scope = feasibility.assess_profile(profile, chunks=chunks)
    assert profile.extraction_notice
    assert scope["count_evidence"]["serviceable_count"]["low"] == 670000


@pytest.mark.parametrize("unit", ["cm", ""])
def test_stated_maximum_qualifies_and_unitless_dimensions_hold_pricing(monkeypatch, unit):
    source = f"1,000 parcels/day. Peninsular Spain 100%. B2B 0%. Maximum packed weight 4 kg. Maximum dimensions 45 × 35 × 25 {unit}."
    chunks = ingest_file("tender.txt", source.encode())
    _mock_model(
        monkeypatch,
        declared_volume=_fact(chunks, "1,000 parcels/day", {
            "point": 1000, "low": None, "high": None, "scale": "units", "period": "day", "context": None,
        }) | {"alternatives": []},
        geo_split=[_fact(chunks, "Peninsular Spain 100%", {"label": "Peninsular Spain", "share_pct": 100})],
        b2b_share=_fact(chunks, "B2B 0%", 0) | {"alternatives": []},
    )
    scope = feasibility.assess_profile(extract.extract_profile(chunks), chunks=chunks)
    quote = pricing.price_opportunity(scope, chunks)
    assert not quote["scenarios"]
    if unit:
        assert scope["serviceable"] == {"low": 1000, "high": 1000}
        assert quote["base_case"]["indicative"]
        assert provisional_verdict(scope, quote, {"rules": []}) == "GO"
    else:
        assert scope["serviceable"] is None
        assert "45 × 35 × 25" in scope["read_questions"][0]
        assert provisional_verdict(scope, quote, {"rules": []}) == "NURTURE"


@pytest.mark.parametrize("filename, verdict", [
    ("Opportunity4_UmbralLiving.docx", "GO PARTIAL"),
    ("Opportunity5_NubeYHilo.docx", "GO PARTIAL"),
    ("Opportunity6_OrillaClub.docx", "NO-GO"),
])
def test_word_upload_reaches_a_cited_decision_on_first_click_if_provider_fails(monkeypatch, filename, verdict):
    root = Path(__file__).resolve().parents[1]
    sample = root / "data" / "samples" / filename
    failing = Mock(side_effect=RuntimeError("Structured response unavailable"))
    monkeypatch.setattr(extract, "generate_structured", failing)
    monkeypatch.setattr(reconcile, "generate_structured", failing)
    monkeypatch.setattr(strategist, "generate_structured", failing)
    app = AppTest.from_file(str(root / "app.py"), default_timeout=45).run()
    app.file_uploader[0].set_value([(sample.name, sample.read_bytes(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")]).run()
    next(button for button in app.button if button.label == "Analyse opportunity").click().run()
    assert not app.exception
    decision = next(tab for tab in app.tabs if tab.label == "Decision")
    assert any(item.value == verdict for item in decision.subheader)
    assert any("Only facts recoverable" in item.value for item in decision.warning)
    if "Nube" in filename:
        follow_ups = next(tab for tab in app.tabs if tab.label == "Strategy & Follow-ups")
        email = "\n".join(item.value for item in follow_ups.code)
        assert all(text in email for text in ("frames by destination lane", "biggest dispatch day", "API implementation date"))
