from io import BytesIO

import pdfplumber
from pptx import Presentation

from copilot.deck import ACADEMIC_FOOTER, client_deck, client_deck_pdf, proposal_slides
from copilot import extract, feasibility, pricing
from test_extract import _fact, _mock_model
from test_step7 import _reported


def test_deck_has_client_quote_exclusions_pricing_and_pdf_parity(monkeypatch):
    quote = "Our carrier struggled during the holiday rush."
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
    prices["risk_score"] = "INTERNAL-SECRET"
    slides = proposal_slides(profile=profile, scope=scope, pricing=prices)
    pptx = Presentation(BytesIO(client_deck(slides=slides)))
    contents = []
    for slide in pptx.slides:
        contents.extend(shape.text for shape in slide.shapes if shape.has_text_frame)
        for shape in slide.shapes:
            if shape.has_table:
                contents.extend(cell.text for row in shape.table.rows for cell in row.cells)
        contents.append(slide.notes_slide.notes_text_frame.text)
    text = "\n".join(contents)
    for expected in (quote, "France", "second carrier", "98.7%", "3,800 parcels/day", "2,850 parcels/day", "after approval", "Pilot", "Indicative rate card"):
        assert expected in text
    assert all(term not in text.casefold() for term in ("internal-secret", "risk score", "win probability", "contribution margin"))
    assert f"€{next(row['price_eur'] for row in prices['rate_card'] if row['status'] == 'served' and row['region'] == 'Spanish Peninsula'):.2f}" in text
    with pdfplumber.open(BytesIO(client_deck_pdf(slides))) as pdf:
        assert len(pdf.pages) == len(pptx.slides)
        assert all(ACADEMIC_FOOTER in page.extract_text() for page in pdf.pages)


def test_unqualified_opportunity_has_no_numeric_quote():
    pptx = Presentation(BytesIO(client_deck()))
    text = "\n".join(shape.text for slide in pptx.slides for shape in slide.shapes if shape.has_text_frame)
    assert "Confirm the destination and parcel mix before quoting." in text
    assert "Confirm the eligible volume before sizing the pilot" in text
