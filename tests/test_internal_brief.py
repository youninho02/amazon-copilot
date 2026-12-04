from io import BytesIO
from types import SimpleNamespace

import pdfplumber
import pytest

from copilot.internal_brief import internal_summary_pdf


@pytest.mark.parametrize(("verdict", "expected"), [
    ("GO", ["Spanish Peninsula", "2,830 parcels/day", "€1.33", "€1.39", "€1.47", "55.6%", "75.0% similar"]),
    ("GO PARTIAL", ["Spanish Peninsula", "2,830 parcels/day", "€1.33", "€1.39", "€1.47", "55.6%", "75.0% similar"]),
    ("NURTURE", ["Information needed", "parcel weights", "Not enough data"]),
    ("NO-GO", ["Why we should not bid", "Single award required", "Lots A and C, 138,000 parcels/year", "On hold"]),
])
def test_internal_summary_is_one_page_and_adapts_to_the_verdict(verdict, expected):
    scope = {
        "offer": {"lot": "Spanish Peninsula home delivery"},
        "base_case": {"serviceable": 2_830},
        "sources": [{"field": "Geography", "document": "Tender.docx", "section": "Geography"}],
    }
    scenarios = {name: {"price_eur": price} for name, price in (("aggressive", 1.33), ("balanced", 1.39), ("conservative", 1.47))}
    pricing = {"base_case": {"indicative": True, "scenarios": scenarios}}
    win = {"base_probability": .556}
    if verdict == "NURTURE":
        scope["missing_core"] = ["weights"]
    if verdict == "NO-GO":
        scope["count_evidence"] = {"revised_scope": "Lots A and C", "serviceable_count": {"low": 138_000, "high": 138_000}, "period": "year"}
        pricing["bid_blocker"] = {"reason": "Single award required.", "source": {"document": "Tender.docx", "section": "Award"}}
        win = {"hold": "Win probability is on hold"}
    risks = {"rules": [{"name": "Peak multiplier", "base_points": 100}]}
    comparable = {"id": "OPP-42", "industry": "Fashion", "vol_serv": 2_664, "geo_fit": .75, "pain": "Low delivery quality", "similarity": .75}
    draft = SimpleNamespace(recommended_scenario="balanced", reasons=[], follow_ups=[SimpleNamespace(question="Can you share your postcode file?")])
    output = internal_summary_pdf("Example team", verdict, scope, pricing, win, risks, draft, [comparable], {})
    with pdfplumber.open(BytesIO(output)) as pdf:
        assert len(pdf.pages) == 1
        text = pdf.pages[0].extract_text()
    assert all(value in text for value in ("Internal - Amazon Shipping", verdict, "busiest days", "Next steps",
                                           "Can you share your postcode file?", "Tender.docx", *expected))
    if verdict in ("NO-GO", "NURTURE"):
        assert "€" not in text and "OPP-42" not in text
