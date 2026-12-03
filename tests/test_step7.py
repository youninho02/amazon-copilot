import csv

import pytest

from copilot import extract, feasibility, pricing
from copilot.assumptions import provisional_verdict
from copilot.ingest import ingest_file
from test_extract import _chunks, _fact, _mock_model


def _distribution(chunks, section, dimensions=False):
    chunk = next(item for item in chunks if item["section"].startswith(section) and "/ Table " in item["section"])
    evidence = []
    for line in chunk["text"].splitlines()[1:]:
        row = next(csv.reader([line]))
        if row[0] == "Total":
            continue
        value = {"label": row[0], "share_pct": float(row[1].removesuffix("%"))}
        if dimensions:
            value["dimensions"] = row[2]
        evidence.append(_fact(chunks, line, value))
    return evidence


def _reported(chunks, quote, value):
    return _fact(chunks, quote, value) | {"alternatives": []}


@pytest.mark.parametrize("remainder_stated", [True, False])
def test_linked_cartons_and_weights_exclude_the_same_parcels_once(monkeypatch, remainder_stated):
    source = (
        "Warehouse actuals: 2,600 parcels/day. Spanish Peninsula 82%, Balearic Islands 8%, "
        "Canary Islands 6%, Portugal 4%. B2B: 0%. "
        "Packed weights: 0-1 kg: 30%, 1-3 kg: 40%, 3-8 kg: 20%, 18-25 kg: 10%. "
        "The 18-25 kg parcels are our large garden planters, packed in 90 x 60 x 50 cm boxes."
    )
    remainder = "Everything else ships in our standard 40 x 30 x 30 cm carton."
    chunks = ingest_file("account.txt", (source + (" " + remainder if remainder_stated else "")).encode())
    _mock_model(
        monkeypatch,
        declared_volume=_reported(chunks, "2,600 parcels/day", {
            "point": 2600, "low": None, "high": None, "scale": "units", "period": "day", "context": None,
        }),
        geo_split=[_fact(chunks, f"{label} {share}%", {"label": label, "share_pct": share}) for label, share in
                   (("Spanish Peninsula", 82), ("Balearic Islands", 8), ("Canary Islands", 6), ("Portugal", 4))],
        weight_mix=[_fact(chunks, f"{band}: {share}%", {"label": band, "share_pct": share}) for band, share in
                    (("0-1 kg", 30), ("1-3 kg", 40), ("3-8 kg", 20), ("18-25 kg", 10))],
        b2b_share=_reported(chunks, "B2B: 0%", 0),
    )
    scope = feasibility.assess_profile(extract.extract_profile(chunks), chunks=chunks)
    if not remainder_stated:
        assert scope["serviceable"] == {"low": 2106, "high": 2106}
        assert scope["base_case"]["serviceable"] == 2106
        assert scope["provisional_sizing"]
        report = pricing.price_opportunity(scope, chunks)
        assert report["scenarios"] == {}
        assert report["base_case"]["indicative"]
        assert provisional_verdict(scope, report, {"rules": []}) == "GO PARTIAL"
        return
    assert scope["serviceable"] == {"low": 2106, "high": 2106}
    assert scope["base_case"]["serviceable"] == 2106
    assert scope["tier_basis_daily"] == 2106
    assert scope["oversized_share"] == {"low": .1, "high": .1}
    assert scope["stages"][2]["remaining"] == scope["stages"][3]["remaining"] == scope["serviceable"]
    assert any("90 x 60 x 50 cm" in row["quote"] and remainder in row["quote"] for row in scope["sources"])
    report = pricing.price_opportunity(scope, chunks)
    assert report["tier"] == "2001-3000" and len(report["scenarios"]) == 3


def test_rfqs_scope_and_rate_card_exclude_out_of_scope_cells(monkeypatch):
    chunks = _chunks("Opportunity1_Tecnomania.docx")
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
        needs_pudo=_reported(chunks, "redirection to a pickup point / parcel locker", True),
        contract_length=_reported(chunks, "over the next 24 months", {
            "amount": 24, "unit": "month", "details": "24 months",
        }),
    )
    scope = feasibility.assess_profile(extract.extract_profile(chunks))
    report = pricing.price_opportunity(scope, chunks)

    assert scope["geo_fit"] == {"low": .84, "high": .84}
    assert scope["serviceable"] == {"low": 5111, "high": 5685}
    assert scope["separate_returns"] == {"low": 680, "high": 680}
    assert scope["stages"][-2]["remaining"] == scope["stages"][-1]["remaining"]
    assert any("110%" in item for item in scope["follow_ups"])
    assert any("overlap" in item.lower() for item in scope["assumptions"])
    assert report["tier"] == "4000+"
    assert report["scenarios"]["balanced"]["contract_value_eur"]["low"] == pytest.approx(
        2 * report["scenarios"]["balanced"]["annual_revenue_eur"]["low"], abs=1
    )
    assert any(cell["band"] == "0.5-0.75kg" and cell["status"] == "served" for cell in report["rate_card"])
    assert any(cell["band"] == "15-18kg" and cell["status"] == "not served" for cell in report["rate_card"])
    assert any("Portugal" in cell["region"] and cell["status"] == "not served" for cell in report["rate_card"])
    assert any(cell["band"] == "Client returns" and cell["status"] == "not served" for cell in report["rate_card"])
    peninsula, balearics = [
        cell["cost_eur"] for cell in report["rate_card"] if cell["band"] == "0.5-0.75kg" and cell["status"] == "served"
    ]
    assert balearics == pytest.approx(peninsula * 1.35)


def test_unknown_spanish_split_and_parcel_mix_block_firm_pricing(monkeypatch):
    chunks = _chunks("Opportunity2_PinkPapaya.docx")
    quote = "Spain was about 76% of parcels, France about 18%, Italy about 5%, Portugal the remaining 1%"
    _mock_model(
        monkeypatch,
        declared_volume=_reported(chunks, "about 3,800 parcels a day", {
            "point": 3800, "low": None, "high": None, "period": "day", "scale": "units", "context": None,
        }),
        geo_split=[
            _fact(chunks, quote, {"label": label, "share_pct": share})
            for label, share in (("Spain", 76), ("France", 18), ("Italy", 5), ("Portugal", 1))
        ],
    )
    profile = extract.extract_profile(chunks)
    renamed_chunks = [{**chunk, "doc": "new-fashion-opportunity.docx"} for chunk in chunks]
    scope = feasibility.assess_profile(profile, chunks=renamed_chunks)
    report = pricing.price_opportunity(scope, chunks)
    assert scope["geo_fit"] == {"low": 0, "high": .76}
    assert scope["serviceable"] == {"low": 2830, "high": 2888}
    assert report["tier"] is None and not report["scenarios"]
    assert any("weight" in step.lower() for step in scope["follow_ups"])
    assert any(cell["status"] == "pending" for cell in report["rate_card"])
    assert any(cell["region"] == "France" and cell["status"] == "not served" for cell in report["rate_card"])
    base = report["base_case"]
    assert base["indicative"] and base["tier"] == "2001-3000" and base["serviceable"] == 2830
    assert base["cost"]["cost_blended"] == pytest.approx(1.1568965517)
    assert [row["price_eur"] for row in base["scenarios"].values()] == [1.330, 1.394, 1.465]
    assert [row["base_annual_revenue_eur"] for row in base["scenarios"].values()] == [1373824, 1439932, 1513272]
    assert scope["base_case"]["weight_mix"] == [(0, 1, .80), (1, 2, .10), (2, 15, .10)]
    weight_source = next(item for item in scope["sources"] if item["field"] == "Base-case parcel profile")
    assert weight_source["document"] == "new-fashion-opportunity.docx"
    assert "most of it well under 2kg" in weight_source["quote"]
    assert any("Canary share is unknown" in assumption and question.endswith("?")
               for assumption, question in base["assumption_questions"].items())
    wrong = report["wrong_tier_example"]
    assert wrong["declared_tier"] == "3001-4000" and wrong["serviceable_tier"] == "2001-3000"
    assert wrong["margin"] == pytest.approx(.083655, abs=1e-6) and wrong["status"] == "AUTO NO-GO"


@pytest.mark.parametrize("detail", ["overlap", "Spain", "qualitative", "crossing weight band",
                                    "open volume range", "conflicting shares", "ceiling", "fully ineligible"])
def test_known_core_inputs_produce_a_conditional_lot_only_when_one_is_possible(monkeypatch, detail):
    region = "Spain" if detail == "Spain" else "Spanish Peninsula"
    geos = {
        "qualitative": [(region, None)],
        "conflicting shares": [(region, 90), ("Portugal", 30)],
    }.get(detail, [(region, 100)])
    weight_bands = {
        "overlap": [("0-5 kg", 40), ("18-25 kg", 60)],
        "qualitative": [("Under 5 kg", None)],
        "crossing weight band": [("10-20 kg", 100)],
    }.get(detail, [("Under 5 kg", 100)])
    sizes = {
        "overlap": [("90 x 60 x 50 cm", 60), ("40 x 30 x 30 cm", 40)],
        "fully ineligible": [("100 x 90 x 80 cm", 100)],
    }.get(detail, [])
    volume_quote = "At least 1,000 parcels/day" if detail == "open volume range" else "1,000 parcels/day"
    geo_quotes = [f"{label} {share}%" if share is not None else label for label, share in geos]
    weight_quotes = [f"{label}: {share}%" if share is not None else label for label, share in weight_bands]
    size_quotes = [f"{size}: {share}%" for size, share in sizes]
    source = ". ".join([volume_quote, *geo_quotes, *weight_quotes, *size_quotes])
    if detail == "ceiling":
        source += ". Maximum bid price is €0.50 per parcel"
    if detail != "Spain":
        source += ". B2B 0%"
    chunks = ingest_file("account.txt", source.encode())
    _mock_model(
        monkeypatch,
        declared_volume=_reported(chunks, volume_quote, {
            "point": None if detail == "open volume range" else 1000,
            "low": 1000 if detail == "open volume range" else None,
            "high": None, "scale": "units", "period": "day", "context": None,
        }),
        geo_split=[_fact(chunks, quote, {"label": label, "share_pct": share})
                   for quote, (label, share) in zip(geo_quotes, geos)],
        weight_mix=[_fact(chunks, quote, {"label": band, "share_pct": share})
                    for quote, (band, share) in zip(weight_quotes, weight_bands)],
        dimension_mix=[_fact(chunks, quote, {"label": size, "dimensions": size, "share_pct": share})
                       for quote, (size, share) in zip(size_quotes, sizes)],
        **({} if detail == "Spain" else {"b2b_share": _reported(chunks, "B2B 0%", 0)}),
    )
    scope = feasibility.assess_profile(extract.extract_profile(chunks), chunks=chunks)
    report = pricing.price_opportunity(scope, chunks)
    assert not scope["missing_core"]
    assert not report["scenarios"]
    verdict = provisional_verdict(scope, report, {"rules": []})
    if detail == "fully ineligible":
        assert scope["serviceable"] == {"low": 0, "high": 0}
        assert scope["offer"]["lot"] is None
        assert verdict == "NO-GO"
        return
    if detail == "ceiling":
        assert report["bid_blocker"]["buyer_ceiling_eur"] == .50
        assert report["export_hold"]
        assert verdict == "NO-GO"
        return
    expected, term = {
        "overlap": (160, "overlap"), "Spain": (980, "Canary"),
        "qualitative": (1000, "unallocated volume"), "crossing weight band": (500, "uniformly"),
        "open volume range": (1000, "single reported volume bound"),
        "conflicting shares": (750, "shares exceed 100%"),
    }[detail]
    assert scope["provisional_sizing"]
    assert scope["serviceable"]["low"] == scope["base_case"]["serviceable"] == expected
    assert scope["stages"][-1]["remaining"] == scope["serviceable"]
    assert all(row["status"] != "served" for row in report["rate_card"])
    assert report["base_case"]["indicative"]
    assert verdict == "GO PARTIAL"
    assert any(term in assumption and question.endswith("?")
               for assumption, question in scope["base_case"]["assumption_questions"].items())


def test_wrong_tier_reaches_auto_no_go_and_all_quote_cells_keep_floor(monkeypatch):
    chunks = ingest_file("account.txt", (
        "Baseline 3,800 parcels a day. Mainland Spain 75%, France 25%. "
        "Weight 0.75–1kg: 100%. All cartons 30 × 20 × 10 cm: 100%. "
        "B2B is 0%. Returns not required. Contract 12 months."
    ).encode())
    _mock_model(
        monkeypatch,
        declared_volume=_reported(chunks, "3,800 parcels a day", {
            "point": 3800, "low": None, "high": None, "period": "day", "scale": "units", "context": None,
        }),
        geo_split=[_fact(chunks, quote, {"label": label, "share_pct": share})
                   for quote, label, share in (("Mainland Spain 75%", "Mainland Spain", 75), ("France 25%", "France", 25))],
        weight_mix=[_fact(chunks, "0.75–1kg: 100%", {"label": "0.75–1kg", "share_pct": 100})],
        dimension_mix=[_fact(chunks, "30 × 20 × 10 cm: 100%", {
            "label": "Cartons", "dimensions": "30 × 20 × 10 cm", "share_pct": 100,
        })],
        b2b_share=_reported(chunks, "B2B is 0%", 0),
        needs_returns=_reported(chunks, "Returns not required", False),
        contract_length=_reported(chunks, "Contract 12 months", {"amount": 12, "unit": "month", "details": "12 months"}),
    )
    scope = feasibility.assess_profile(extract.extract_profile(chunks))
    report = pricing.price_opportunity(scope, chunks)
    risk = report["margin_at_risk"]["conservative"]
    assert risk["declared_tier"] == "3001-4000" and risk["serviceable_tier"] == "2001-3000"
    assert risk["real_margin"] == pytest.approx(.083, abs=.002) and risk["guardrail"] == "AUTO NO-GO"
    for scenario in report["scenarios"].values():
        assert pricing.real_margin(scenario["price_eur"], report["cost"]["cost_blended"]) >= .13
    served = [cell for cell in report["rate_card"] if cell["status"] == "served"]
    assert served and all(cell["price_eur"] >= cell["cost_eur"] / .83 for cell in served)
    assert {item["service"]: item["price_eur"] for item in report["add_ons"]}["OTP"] == .35


def test_unqualified_mainland_is_pending_and_mixed_weight_units_are_preserved(monkeypatch):
    chunks = ingest_file("bid.txt", b"100 parcels a day. Mainland Ireland 100%. Weight 1kg-1500g.")
    _mock_model(
        monkeypatch,
        declared_volume=_reported(chunks, "100 parcels a day", {
            "point": 100, "low": None, "high": None, "period": "day", "scale": "units", "context": None,
        }),
        geo_split=[_fact(chunks, "Mainland Ireland 100%", {"label": "Mainland Ireland", "share_pct": 100})],
        weight_mix=[_fact(chunks, "Weight 1kg-1500g", {"label": "1kg-1500g", "share_pct": None})],
    )
    scope = feasibility.assess_profile(extract.extract_profile(chunks))
    assert scope["geo_fit"]["low"] == 0
    assert scope["weight_bands"] == [("1kg-1500g", 1, 1.5)]
    report = pricing.price_opportunity(scope, chunks)
    assert all(row["status"] != "served" for row in report["rate_card"])


def test_legacy_scenarios_never_round_the_aggressive_quote_below_the_floor():
    for band in pricing.BANDS:
        if band <= pricing.MAX_KG:
            result = pricing.scenarios(4001, [(0, band, 1)])
            price = result["scenarios"]["aggressive"]["avg_price_eur"]
            true_cost = pricing._blended_cost(4001, [(0, band, 1)], 0, pricing.WORKBOOK_FX)["cost_blended"]
            assert price >= true_cost / .87
