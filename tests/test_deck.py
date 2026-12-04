from io import BytesIO

import pdfplumber
from pptx import Presentation

from copilot.deck import ACADEMIC_FOOTER, client_deck, client_deck_pdf, proposal_slides
from copilot.display import euro_price
from copilot import extract, feasibility, pricing
from test_extract import _fact, _mock_model
from test_step7 import _reported


def test_deck_has_client_priorities_exclusions_one_price_and_pdf_parity(monkeypatch):
    quote = "Competitor BlueParcel struggled during the holiday rush and charged €99.71 per parcel."
    chunks = [dict(doc="Tender.txt", section="Shipping requirements", date_if_any=None,
                   text=f"Acme demands 3,800 parcels per day. Mainland Spain is 75%. France is 25%. Weight 0–1 kg is 100%. "
                   f"Cartons 30 × 20 × 10 cm 100%. B2B 0%. {quote}")]
    _mock_model(monkeypatch,
        company=_reported(chunks, "Acme", "Acme"),
        declared_volume=_reported(chunks, "3,800 parcels per day", dict(point=3800, low=None, high=None, period="day", scale="units", context=None)),
        geo_split=[_fact(chunks, f"{region} is {share}%", dict(label=region, share_pct=share))
                   for region, share in (("Mainland Spain", 75), ("France", 25))],
        weight_mix=[_fact(chunks, "Weight 0–1 kg is 100%", dict(label="0–1 kg", share_pct=100))],
        dimension_mix=[_fact(chunks, "Cartons 30 × 20 × 10 cm 100%", dict(label="Cartons", dimensions="30 × 20 × 10 cm", share_pct=100))],
        b2b_share=_reported(chunks, "B2B 0%", 0),
        pain_points=[_fact(chunks, quote, dict(category="Peak collapse", details="Holiday rush", severity=None))],
    )
    profile = extract.extract_profile(chunks)
    scope = feasibility.assess_profile(profile)
    prices = pricing.price_opportunity(scope, chunks)
    prices.update(risk_score="INTERNAL-SECRET", history="PRIVATE-PAST-CLIENT", warning="INTERNAL-WARNING")
    slides = proposal_slides(profile=profile, scope=scope, pricing=prices, verdict="GO PARTIAL", recommended="balanced")
    pptx = Presentation(BytesIO(client_deck(slides=slides)))
    contents = []
    for slide in pptx.slides:
        contents.extend(shape.text for shape in slide.shapes if shape.has_text_frame)
        for shape in slide.shapes:
            if shape.has_table:
                contents.extend(cell.text for row in shape.table.rows for cell in row.cells)
        contents.append(slide.notes_slide.notes_text_frame.text)
    text = "\n".join(contents)
    for expected in ("Peak readiness", "France", "second carrier", "98.7%", "3,800 parcels/day",
                     "2,850 parcels/day", "after approval", "Pilot", "Rate card for the proposed service"):
        assert expected in text
    private = ("internal-secret", "private-past-client", "internal-warning", "risk score", "win probability",
               "contribution margin", "guardrail", "pricing workbook", "tender.txt", "blueparcel", "incumbent",
               "aggressive", "balanced", "conservative", "go partial", "no-go", "nurture", "€99.71")
    assert all(term not in text.casefold() for term in private)
    price_boxes = [shape.text for slide in pptx.slides for shape in slide.shapes if shape.name == "Proposed unit price"]
    assert price_boxes == [f"{euro_price(prices['scenarios']['balanced']['price_eur'])} per parcel"]
    assert f"€{next(row['price_eur'] for row in prices['rate_card'] if row['status'] == 'served' and row['region'] == 'Spanish Peninsula'):.2f}" in text
    with pdfplumber.open(BytesIO(client_deck_pdf(slides))) as pdf:
        assert len(pdf.pages) == len(pptx.slides)
        assert all(ACADEMIC_FOOTER in page.extract_text() for page in pdf.pages)
        assert all(term not in "\n".join(page.extract_text() for page in pdf.pages).casefold() for term in private)
    aggressive = proposal_slides(profile=profile, scope=scope, pricing=prices, verdict="GO PARTIAL", recommended="aggressive")
    presentation = Presentation(BytesIO(client_deck(slides=aggressive)))
    assert [shape.text for slide in presentation.slides for shape in slide.shapes if shape.name == "Proposed unit price"] == [
        f"{euro_price(prices['scenarios']['aggressive']['price_eur'])} per parcel"
    ]
    assert not any(shape.has_table and "Weight band" in shape.table.cell(0, 0).text
                   for slide in presentation.slides for shape in slide.shapes)


def test_unqualified_opportunity_has_no_numeric_quote():
    pptx = Presentation(BytesIO(client_deck()))
    text = "\n".join(shape.text for slide in pptx.slides for shape in slide.shapes if shape.has_text_frame)
    assert "Confirm the destination and parcel mix before quoting." in text
    assert "Confirm the eligible volume before sizing the pilot" in text


def test_discovery_deck_lists_missing_inputs_and_no_go_suppresses_the_deck():
    scope = {"missing_core": ["volume", "weights", "geography"]}
    pricing = {"scenarios": {"balanced": {"price_eur": 99.71}}}
    slides = proposal_slides("Example account", scope=scope, pricing=pricing, verdict="NURTURE")
    pptx = Presentation(BytesIO(client_deck(slides=slides)))
    assert len(pptx.slides) == 2
    text = " ".join(shape.text for slide in pptx.slides for shape in slide.shapes if shape.has_text_frame)
    assert all(word in text for word in ("typical day", "postcodes", "packed weight"))
    assert "€" not in text and "NURTURE" not in text
    assert proposal_slides("Example account", scope=scope, pricing=pricing, verdict="NO-GO") == []
