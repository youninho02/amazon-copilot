"""Regression coverage for every checkable trap in TRAP_LOG.md."""

import csv
import re
from collections import Counter
from datetime import date
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock

import pytest
from pptx import Presentation
from scipy.stats import mannwhitneyu

from copilot import audit, deck, extract, feasibility, historical, pricing, reconcile, risk, scoring, sources, strategist, win_model
from copilot.ingest import ingest_file
from test_extract import _fact, _mock_model
from test_reconcile import AS_OF, _statement
from test_step7 import _distribution, _reported


ROOT = Path(__file__).resolve().parents[1]
TCM = "Opportunity1_Tecnomania.docx"
PINK = "Opportunity2_PinkPapaya.docx"


def _read(name, *, rename=None, folder="raw"):
    path = ROOT / "data" / folder / name
    if folder == "raw" and not path.is_file():
        pytest.skip(f"Local challenge document unavailable: {name}")
    return ingest_file(rename or name, path.read_bytes())


def _volume(point=None, *, low=None, high=None, period="day", scale="units", context=None):
    return dict(point=point, low=low, high=high, period=period, scale=scale, context=context)


def _conflict(topic, statements, preferred_index, question):
    return dict(topic=topic, statements=statements, preferred_index=preferred_index,
                reason="Use the more specific planning evidence for the proposed scope.", follow_up_question=question)


def _reconcile(mp, profile, chunks, *conflicts):
    response = reconcile.ContradictionPass.model_validate({"contradictions": list(conflicts)})
    mp.setattr(reconcile, "generate_structured", Mock(return_value=response))
    return reconcile.reconcile_profile(profile, chunks, as_of=AS_OF)


def _report(profile, chunks, reconciled, history):
    scope = feasibility.assess_profile(profile, reconciled)
    quote = pricing.price_opportunity(scope, chunks)
    win = win_model.assess_win(profile, scope, reconciled, history=history)
    return dict(profile=profile, scope=scope, quote=quote, win=win, checks=reconciled.checks, reconciled=reconciled,
                flags={item.trap.id: item for item in audit.source_trap_flags(chunks)},
                rules={rule["id"]: rule for rule in risk.assess_risk(profile, scope, quote, reconciled.checks,
                                                                      reconciled)["rules"]})


@pytest.fixture(scope="module")
def history():
    return historical.load_history()


@pytest.fixture(scope="module")
def rfq(history):
    chunks = _read(TCM, rename="retail-tender.docx")
    forecast = 'Total annual parcels (forecast),"2,920,000"'
    baseline = "Approx. 2.92 million (FY2025 expected)"
    growth = "Forecasts are based on FY2025 actuals plus our 27% projected growth"
    liability = "minimum compensation level equivalent to the declared commercial value"
    with pytest.MonkeyPatch.context() as mp:
        _mock_model(mp,
            declared_volume=_reported(chunks, forecast, _volume(2920000, period="year", context="2027 forecast"))
            | {"alternatives": [_fact(chunks, baseline, _volume(2.92, period="year", scale="million", context="FY2025 expected"))]},
            geo_split=_distribution(chunks, "5.3"),
            weight_mix=_distribution(chunks, "5.4"),
            dimension_mix=_distribution(chunks, "5.5", dimensions=True),
            b2b_share=_reported(chunks, "currently represents approximately 6%", 6),
            returns_share=_reported(chunks, "Approx. 8.5% of forward shipments", 8.5),
            needs_pudo=_reported(chunks, "redirection to a pickup point / parcel locker", True),
            peak_multiplier=_reported(chunks, "Black Friday week,Approx. 5.0x", 5),
            payment_terms=_reported(chunks, "60 calendar days from invoice receipt", "60 calendar days"),
            liability_terms=_reported(chunks, liability, liability),
        )
        profile = extract.extract_profile(chunks)
        reconciled = _reconcile(mp, profile, chunks, _conflict(
            "Forecast baseline", [_statement(chunks, "RFQ overview", "FY2025 baseline", baseline),
                _statement(chunks, "Tender forecast", "2027 volume", forecast),
                _statement(chunks, "Tender forecast", "Growth", growth)], 1,
            "Which baseline and forecast should we use?",
        ))
    return _report(profile, chunks, reconciled, history)


@pytest.fixture(scope="module")
def papaya(history):
    chunks = _read(PINK, rename="fashion-discovery.docx")
    geo = "Spain was about 76% of parcels, France about 18%, Italy about 5%, Portugal the remaining 1%"
    lucia = "operationally we could live with launching the new carrier on Spain first"
    marta = "I need to know France is real and coming, with a timeline."
    cash = "With our cash position that genuinely hurts."
    with pytest.MonkeyPatch.context() as mp:
        _mock_model(mp,
            declared_volume=_reported(chunks, "about 3,800 parcels a day", _volume(3800))
            | {"alternatives": [_fact(chunks, "around 3,500-4,000 parcels a day", _volume(low=3500, high=4000))]},
            geo_split=[_fact(chunks, geo, dict(label=name, share_pct=share))
                       for name, share in (("Spain", 76), ("France", 18), ("Italy", 5), ("Portugal", 1))],
            needs_pudo=_reported(chunks, "it's a workaround", False),
            peak_multiplier=_reported(chunks, "roughly six times a normal day", 6),
            client_cash_risk=_reported(chunks, cash, True),
            decision_makers=[_fact(chunks, lucia, dict(name="Lucía Ferrán", role="COO", position="Spain first")),
                             _fact(chunks, marta, dict(name="Marta Liaño", role="Co-founder", position="France timeline"))],
        )
        profile = extract.extract_profile(chunks)
        reconciled = _reconcile(mp, profile, chunks, _conflict(
            "France launch", [_statement(chunks, "Lucía Ferrán", "Spain first", lucia),
                              _statement(chunks, "Marta Liaño", "France timeline", marta)], 0,
            "Can another carrier cover France?",
        ))
    return _report(profile, chunks, reconciled, history)


def _case(trap, check):
    return pytest.param(check, id=trap)


@pytest.mark.parametrize("check", [
    _case("T1", lambda r: r["scope"]["geo_fit"] == {"low": .84, "high": .84}
          and r["scope"]["serviceable"]["high"] < 8000 and r["quote"]["tier"] == "4000+"),
    _case("T2", lambda r: r["checks"].table_issues[0].value.total_pct == 110
          and any("corrected distribution" in q for q in r["scope"]["follow_ups"])),
    _case("T3", lambda r: all(high <= 15 for _, high, _ in r["scope"]["weight_mix"])),
    _case("T4", lambda r: r["scope"]["oversized_share"]["low"] == .10
          and r["scope"]["oversized_share"]["high"] > .10 and any("overlap" in q for q in r["scope"]["follow_ups"])),
    _case("T5", lambda r: r["flags"]["T5"].quote.startswith("Volumetric") and "dimensions" in r["flags"]["T5"].trap.follow_up),
    _case("T6", lambda r: r["profile"].b2b_share.value == 6 and
          r["scope"]["stages"][4]["remaining"]["high"] < r["scope"]["stages"][3]["remaining"]["high"]),
    _case("T7", lambda r: r["scope"]["separate_returns"] == {"low": 680, "high": 680}
          and any(row["band"] == "Client returns" and row["status"] == "not served" for row in r["quote"]["rate_card"])),
    _case("T8", lambda r: any("locker fallback" in q for q in r["scope"]["follow_ups"])
          and any(row["band"] == "PUDO / lockers" and row["status"] == "not served" for row in r["quote"]["rate_card"])),
    _case("T9", lambda r: any(issue.kind == "volume_growth" and issue.reported_value == 27 and issue.implied_value == 0
                                and len(issue.sources) == 3 for issue in r["checks"].figure_issues)),
    _case("T10", lambda r: any(issue.kind == "peak_share" and issue.reported_value == 6 and issue.follow_up_question
                               for issue in r["checks"].figure_issues)),
    _case("T11", lambda r: "15 and 20" in r["flags"]["T11"].trap.follow_up and "15 calendar days" in r["flags"]["T11"].quote),
    _case("T12", lambda r: r["rules"]["liability"]["value"] is True and "Legal" in r["rules"]["liability"]["follow_up"]),
    _case("T13", lambda r: any(row["band"] == "15-18kg" and row["price_eur"] is None for row in r["quote"]["rate_card"])
          and any("Portugal" in row["region"] and row["price_eur"] is None for row in r["quote"]["rate_card"])),
    _case("T14", lambda r: "split award" in r["flags"]["T14"].trap.follow_up
          and r["scope"]["offer"]["regions"] == ["Spanish Peninsula", "Balearic Islands"]),
    _case("T15", lambda r: r["rules"]["payment"]["value"] == 60 and "ESG" in r["flags"]["T15"].trap.follow_up),
    _case("T16", lambda r: {item.date for item in r["checks"].date_findings if item.status == "passed"}
          >= {date(2026, 9, 11), date(2026, 11, 6)}),
    _case("T17", lambda r: r["scope"]["declared"] == {"low": 8000, "high": 8000}
          and "365 days" in r["scope"]["conversion"]),
    _case("T18", lambda r: r["win"]["premium_is_assumption"]
          and [row["premium"] for row in r["win"]["sensitivity"]] == [0, 5, 10, 15, 20]),
])
def test_tender_traps(rfq, check):
    assert check(rfq)


@pytest.mark.parametrize("check", [
    _case("P1", lambda r: r["profile"].daily_volume_total.value.point == 3800 and
          (r["profile"].daily_volume_total.alternatives[0].value.low,
           r["profile"].daily_volume_total.alternatives[0].value.high) == (3500, 4000)),
    _case("P2", lambda r: r["scope"]["geo_fit"] == {"low": 0, "high": .76}
          and "export" in r["flags"]["P2"].trap.follow_up),
    _case("P3", lambda r: "France" in r["scope"]["not_served_regions"] and
          {s.who for s in r["reconciled"].contradictions[0].statements} == {"Lucía Ferrán", "Marta Liaño"}),
    _case("P5", lambda r: r["profile"].needs_pudo.value is False and "workaround" in r["profile"].needs_pudo.quote),
    _case("P6", lambda r: "ceramic lamp" in r["flags"]["P6"].quote and "measure" in r["flags"]["P6"].trap.follow_up.lower()),
    _case("P7", lambda r: r["profile"].needs_returns.value is None and r["profile"].needs_returns.follow_up_question),
    _case("P8", lambda r: r["rules"]["peak"]["value"] == 6 and r["rules"]["capacity"]["status"] == "Evidence gap"),
    _case("P9", lambda r: {"Italy", "Portugal"} <= set(r["scope"]["not_served_regions"])),
    _case("P10", lambda r: r["rules"]["cash"]["value"] is True and "Finance" in r["rules"]["cash"]["follow_up"]),
    _case("P11", lambda r: r["scope"]["unresolved_regions"] == ["Spain"] and r["quote"]["tier"] is None),
    _case("P12", lambda r: r["flags"]["P12"].quote == "Last updated: 11 June 2026"
          and any(finding.date == date(2026, 6, 13) for finding in r["checks"].date_findings)),
])
def test_discovery_traps(papaya, check):
    assert check(papaya)


def test_P4_wrong_tier_quote_falls_below_automatic_no_go_threshold():
    requested, serviceable = 3800, 2830
    requested_quote = pricing.scenarios(requested, [(.75, 1, 1)])["scenarios"]["conservative"]["avg_price_eur"]
    actual_cost = pricing.COST[(pricing.volume_tier(serviceable), 1)]
    margin = pricing.real_margin(requested_quote, actual_cost)
    assert pricing.volume_tier(requested) == "3001-4000" and pricing.volume_tier(serviceable) == "2001-3000"
    assert margin == pytest.approx(.083, abs=.002) and pricing.margin_status(margin) == "AUTO NO-GO"


@pytest.mark.parametrize("check", [
    _case("W1", lambda: pricing.COST[("4000+", .25)] == pytest.approx((.18 + .15 + .20 + .17) / 1.16)),
    _case("W2", lambda: pricing.blended_cost(5400, [(0, 1, 1)], 1)["cost_blended"]
          == pytest.approx(pricing.blended_cost(5400, [(0, 1, 1)], 0)["cost_blended"] * 1.35, abs=.0001)),
    _case("W3", lambda: max(pricing.BANDS) == 30 and feasibility.MAX_KG == 15
          and "Over 80 × 80 × 60 cm" in pricing._RATE_CARD_EXCLUSIONS),
    _case("W4", lambda: pricing.SCENARIOS["aggressive"] == .13
          and pricing.margin_status(.08) == "AUTO NO-GO" and pricing.margin_status(.12) == "VP APPROVAL REQUIRED"),
    _case("T20", lambda: pricing.volume_tier(4000) == "3001-4000" and pricing.volume_tier(4000.1) == "4000+"),
    _case("T22", lambda: pricing.ADDONS == {"SOD": .10, "OTP": .35, "POUD": 0.0}
          and "pass-through" in (ROOT / "CONTEXT.md").read_text(encoding="utf-8-sig")),
    _case("X1", lambda: feasibility._region("Mainland Portugal") == "outside"
          and feasibility._region("Spanish Peninsula") in feasibility.SERVICEABLE_REGIONS),
    _case("X2", lambda: "follow the platform countdown" in (ROOT / "DECK_SUMMARY.md").read_text(encoding="utf-8-sig")),
])
def test_workbook_and_policy_traps(check):
    assert check()


def test_T19_each_workbook_cost_component_and_fx_sensitivity():
    with pricing.DATA.open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))
    assert len(rows) == 240
    for row in rows:
        for component in ("first_mile", "middle_mile", "last_mile", "other_fixed"):
            assert float(row[f"{component}_eur"]) == pytest.approx(float(row[f"{component}_usd"]) / 1.16, abs=1e-8)
    prices = pricing.fx_sensitivity("4000+", .25)
    assert prices[1.10] > prices[1.16] > prices[1.20]


@pytest.mark.parametrize("trap,expected", [
    ("T21", "Cube"), ("T23", "busiest day"), ("T24", "daily December curve"), ("T25", "Procurement"),
    ("T26", "site limits"), ("T27", "submission-to-approval"), ("T28", "metric definitions"), ("T29", "event latency"),
    ("T30", "response clock"), ("T31", "lane SLAs"), ("T32", "year-two forecast"), ("T33", "official template"),
    ("T34", "exclude this channel"), ("T35", "classifications"), ("T36", "recipient verification"), ("T37", "Madrid time"),
])
def test_accepted_tender_flags_have_source_and_concrete_follow_up(rfq, trap, expected):
    flag = rfq["flags"][trap]
    assert flag.source_doc == "retail-tender.docx" and flag.source_section and flag.quote
    assert expected in flag.trap.follow_up


@pytest.mark.parametrize("trap,expected", [
    ("T39", "orders and cartons"), ("T40", "refund counts"), ("T41", "approves the pilot"), ("T47", "rank them"),
])
def test_accepted_discovery_flags_have_source_and_concrete_follow_up(papaya, trap, expected):
    flag = papaya["flags"][trap]
    assert flag.source_doc == "fashion-discovery.docx" and flag.source_section and flag.quote
    assert expected in flag.trap.follow_up


def test_T38_weekend_is_likely_and_requires_confirmation(papaya):
    weekend = papaya["profile"].needs_weekend
    assert weekend.status == "assumption" and weekend.value == "likely"
    assert weekend.follow_up_question in papaya["profile"].follow_up_questions
    assert papaya["flags"]["T38"].quote


def test_T47_uses_a_range_when_several_pains_are_cited(history):
    chunks = ingest_file("account.txt", b"Late deliveries. Prices are too high.")
    with pytest.MonkeyPatch.context() as mp:
        _mock_model(mp, pain_points=[
            _fact(chunks, "Late deliveries", dict(category="Low delivery quality", details="Late", severity=None)),
            _fact(chunks, "Prices are too high", dict(category="Price / cost", details="Price", severity=None)),
        ])
        profile = extract.extract_profile(chunks)
    report = win_model.assess_win(profile, feasibility.assess_profile(profile), history=history)
    assert {row["value"] for row in report["sources"] if row["feature"] == "pain_price"} == {"Low delivery quality", "Price / cost"}
    assert "pain_price" in report["unconfirmed_inputs"] and not report["price_pain_warning"]


@pytest.mark.parametrize("excluded", [pytest.param({"lost_reason", "margin"}, id="H1"),
                                      pytest.param({"touches", "days"}, id="T44")])
def test_exclude_unavailable_model_columns(history, excluded):
    keys = set(win_model._row_features(history.rows[0]))
    assert excluded.isdisjoint(keys)
    assert keys == win_model.MODEL_FEATURES


def test_H2_standalone_price_premium_is_not_a_significant_separator(history):
    won = [row["price_vs"] for row in history.rows if row["outcome"] == "Won"]
    lost = [row["price_vs"] for row in history.rows if row["outcome"] == "Lost"]
    assert mannwhitneyu(won, lost, alternative="two-sided").pvalue == pytest.approx(.659, abs=.002)


def test_H3_matching_uses_serviceable_volume_and_excludes_inconsistent_rows(history):
    match, dimensions = win_model._nearest(history, None, (0, 1), {}, {"low": 1000, "high": 1200})
    assert match and any("volume" in label.lower() for label in dimensions)
    assert all(next(source["vol_serv"] for source in history.rows if source["id"] == row["id"]) == row["vol_serv"] for row in match)
    assert {row["id"] for row in match}.isdisjoint(row["id"] for row in history.oversize_flags)


def test_H4_historical_revenue_is_repriced_instead_of_using_workbook_revenue(history):
    ratio = sum(int(row["rev"]) for row in history.rows) / sum(row["vol_serv"] for row in history.rows) / 365
    changed = historical.HistoricalData([row | {"rev": 0} for row in history.rows], history.oversize_flags)
    assert ratio == pytest.approx(3.45, abs=.01)
    assert scoring.historical_revenue_reference(history) == scoring.historical_revenue_reference(changed)


def test_H5_historical_margin_observations_do_not_lower_the_floor(history):
    below = sorted(row["margin"] for row in history.rows if row["outcome"] == "Won" and row["margin"] < 13)
    assert below == [10.3, 11.3, 12.6, 12.7]
    assert all(pricing.margin_status(margin / 100) == "VP APPROVAL REQUIRED" for margin in below)


def test_H6_small_group_counts_are_traceable(history):
    industries = Counter(row["industry"] for row in history.rows)
    assert (industries["Pet Care"], industries["Books & Media"]) == (7, 9)
    assert sum(int(row["pain_sev"]) == 5 for row in history.rows) == 15
    findings = (ROOT / "analysis" / "EDA_FINDINGS.md").read_text(encoding="utf-8-sig")
    assert "particular care for Pet Care (7 opportunities) and Books & Media (9)" in findings


@pytest.fixture(scope="module")
def validation(history):
    return win_model.backtest(history)


def test_H7_compact_model_preserves_out_of_fold_auc(validation):
    assert len(win_model.M["features"]) == 8
    assert validation["n"] / len(win_model.M["features"]) >= 20
    assert validation["auc"] == pytest.approx(.69, abs=.025)


def test_T42_flags_the_non_oversize_ceiling_without_rewriting_rows(history):
    assert len(history.oversize_flags) == 90
    for flag in history.oversize_flags:
        row = history.rows[flag["source_row"] - 2]
        assert row["id"] == flag["id"] and row["vol_serv"] == flag["reported"]
        assert row["vol_serv"] > row["vol_total"] * (1 - row["oversized"]) + 2


def test_T43_historical_percentages_keep_explicit_scales(history):
    assert historical.PERCENT_UNITS == {"geo_fit": "fraction", "oversized": "fraction", "intl_share": "fraction",
                                        "price_vs": "percentage points", "margin": "percentage points"}
    assert history.rows[0]["geo_fit"] == .775 and history.rows[0]["price_vs"] == 14.5 and history.rows[2]["margin"] == 15.5


def test_T45_won_history_cannot_turn_pudo_into_a_supported_service(history):
    assert any(row["outcome"] == "Won" and row["pudo"] == "Yes" for row in history.rows)
    assert "PUDO / lockers" in pricing._RATE_CARD_EXCLUSIONS


def test_T46_validation_discloses_year_granularity(validation, history):
    assert all(re.fullmatch(r"20\d\d", str(row["year"])) for row in history.rows)
    assert validation["date_granularity"] == "year"


def test_T48_import_trims_incumbent_without_modifying_source_workbook():
    path = ROOT / "data" / "raw" / "Historical_Opportunities.xlsx"
    if not path.is_file():
        pytest.skip("Local historical workbook unavailable")
    from openpyxl import load_workbook

    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        assert workbook["Historical Opportunities"]["F12"].value == "CTT "
    finally:
        workbook.close()
    assert historical.load_history(path).rows[10]["incumbent"] == "CTT"


def test_T49_disclosure_is_on_every_page_of_the_client_deck():
    slides = Presentation(BytesIO(deck.client_deck("Fictional account"))).slides
    assert len(slides) == 11
    assert all(any(shape.has_text_frame and shape.text == deck.ACADEMIC_FOOTER for shape in slide.shapes) for slide in slides)


def test_T50_submission_pdf_disagreement_stays_a_platform_follow_up():
    brief = _read("Project_Brief.docx")
    summary = (ROOT / "DECK_SUMMARY.md").read_text(encoding="utf-8-sig")
    flag = next(item for item in audit.accepted_traps() if item.id == "T50")
    assert any("A completed submission form" in chunk["text"] for chunk in brief)
    assert "Project Document (PDF)" in summary and "Verify the platform" in flag.follow_up


def _strategy_response(inputs, source_quote):
    evidence_id = next(key for key, source in inputs["evidence"].items() if source["quote"] == source_quote)

    def claim(text):
        return {"text": text, "evidence_ids": [evidence_id]}

    question = "Could you confirm the pilot parcel mix and which carrier will handle the other lanes?"
    return strategist.Strategy.model_validate({
        "verdict": "GO PARTIAL", "lot": inputs["feasibility"]["offer"]["lot"], "recommended_scenario": "balanced",
        "reasons": [claim("Offer domestic home delivery."), claim("Keep a separate carrier for excluded lanes."),
                    claim("Confirm the dispatch mix before quoting.")],
        "executive_summary": [claim("Advance a scoped home-delivery pilot.")],
        "risk_assessment": claim("Confirm the routing and parcel eligibility before launch."),
        "commercial_strategy": claim("Propose the eligible lot and validate the parcel mix."),
        "negotiation": [
            {"scenario": name, "when_to_use": claim("Use after validating the pilot mix."),
             "concessions": claim("Offer phased onboarding."), "walk_away": claim("Use the approved price floor.")}
            for name in inputs["pricing"]["strategy_constraints"]["available_scenarios"]
        ],
        "follow_ups": [{"action": "Confirm eligible parcels", "owner": "Business Development",
                        "question": question, "evidence_ids": [evidence_id]}],
        "client_email": {"subject": "Parcel pilot scope", "body": f"Hello,\n\n{question}\n\nThanks,\nAmazon Shipping"},
    })


def test_beauty_email_thread_runs_the_whole_pipeline_after_renaming(monkeypatch, history):
    filename = "unrelated-account-name.txt"
    chunks = _read("opportunity3_beauty.txt", rename=filename, folder="samples")
    old, new = "about 1,200 parcels a day", "about 1,500 parcels a day"
    geography = "mainland Spain 85%, Portugal 10%, and Canary Islands 5%"
    assert [chunk["date_if_any"] for chunk in chunks if chunk["date_if_any"]] == ["2026-11-16", "2026-11-18"]
    extraction = _mock_model(monkeypatch,
        company=_reported(chunks, "Bruma & Sal Cosmetics", "Bruma & Sal Cosmetics"),
        sector_match=_reported(chunks, "We sell cosmetics directly to consumers.", "Beauty & Cosmetics"),
        declared_volume=_reported(chunks, old, _volume(1200)) | {"alternatives": [_fact(chunks, new, _volume(1500))]},
        geo_split=[_fact(chunks, geography, dict(label=name, share_pct=share))
                   for name, share in (("Mainland Spain", 85), ("Portugal", 10), ("Canary Islands", 5))],
        needs_pudo=_reported(chunks, "Please include parcel lockers in the proposal.", True),
        b2b_share=_reported(chunks, "B2B at 0%", 0),
        needs_returns=_reported(chunks, "Returns stay with our current carrier and are outside the pilot.", False),
        weight_mix=[_fact(chunks, f"{label}: {share}%", dict(label=label, share_pct=share))
                    for label, share in (("0–0.5 kg", 80), ("0.5–1 kg", 20))],
        dimension_mix=[_fact(chunks, "Standard cartons are 30 × 20 × 10 cm: 100%",
                             dict(label="Standard cartons", dimensions="30 × 20 × 10 cm", share_pct=100))],
        pain_points=[_fact(chunks, "Price is our main reason for changing carriers, and I would rate it 4 out of 5 for importance.",
                           dict(category="Price / cost", details="Lower delivery cost", severity=4))],
    )
    profile = extract.extract_profile(chunks)
    extraction.assert_called_once()
    resolved = _reconcile(monkeypatch, profile, chunks, _conflict(
        "Normal daily parcel volume", [_statement(chunks, "Elena Ríos", "Planning-sheet volume", old),
                                       _statement(chunks, "Víctor León", "Dispatch-export volume", new)], 1,
        "Which normal daily volume should the pilot plan use?",
    ))
    conflict, = resolved.contradictions
    assert [item.source_date for item in conflict.statements] == ["2026-11-16", "2026-11-18"]
    assert conflict.follow_up_question in resolved.follow_up_questions
    assert conflict.statements[conflict.preferred_index].quote == new

    scope = feasibility.assess_profile(profile, resolved)
    assert scope["declared"] == {"low": 1500, "high": 1500}
    assert scope["not_served_regions"] == ["Portugal", "Canary Islands"]
    assert scope["serviceable"] == {"low": 1275, "high": 1275}
    assert any("locker fallback" in question for question in scope["follow_ups"])
    quote = pricing.price_opportunity(scope, chunks)
    assert quote["tier"] == "1201-1500" and set(quote["scenarios"]) == {"aggressive", "balanced", "conservative"}
    assert "dangerous-goods classification is unknown" in quote["export_hold"]
    assert {"Portugal", "Canary Islands"} <= {row["region"] for row in quote["rate_card"] if row["status"] == "not served"}
    assert any(row["band"] == "PUDO / lockers" and row["price_eur"] is None for row in quote["rate_card"])

    win = win_model.assess_win(profile, scope, resolved, history=history)
    assert win["price_pain_warning"] and any(d["feature"] == "pain_price" and d["direction"] == "lowers" for d in win["drivers"])
    assert any(source["feature"] == "pain_price" and source["document"] == filename for source in win["sources"])
    assert win["comparables"] and win["premium_is_assumption"]
    score = scoring.opportunity_score(scope, quote, win, scoring.historical_revenue_reference(history))
    risks = risk.assess_risk(profile, scope, quote, resolved.checks, resolved)
    assert 0 < score["score"]["low"] <= score["score"]["high"] < 100
    assert risks["sub_scores"] and not risks["auto_no_go"]
    payload = strategist.build_strategy_input(profile, resolved, scope, quote, win, score, risks)
    strategy_model = Mock(return_value=_strategy_response(payload, geography))
    monkeypatch.setattr(strategist, "generate_structured", strategy_model)
    draft = strategist.generate_strategy(payload)
    assert draft.verdict == "GO PARTIAL" and draft.lot == scope["offer"]["lot"]
    assert "Could you confirm" in draft.client_email.body
    strategy_model.assert_called_once()

    flags = audit.source_trap_flags(chunks)
    hazard = next(item for item in flags if item.trap.id == "T35")
    assert "aerosol" in hazard.quote and "classifications" in hazard.trap.follow_up
    register = sources.build_sources(
        chunks=chunks, original=profile, profile=profile, checks=resolved.checks, reconciliation=resolved,
        scope=scope, pricing=quote, win=win, score=score, risk=risks, strategy=draft, evidence=payload["evidence"], audit_flags=flags,
    )
    assert {row["Date"] for row in register["claims"] if row["Document"] == filename} >= {"2026-11-16", "2026-11-18"}
    assert any("T35" in row["Claim"] for row in register["claims"])
    slides = deck.proposal_slides(profile=profile, scope=scope, pricing=quote, reconciliation=resolved, checks=resolved.checks)
    presentation = Presentation(BytesIO(deck.client_deck(slides=slides)))
    client_text = "\n".join(shape.text for slide in presentation.slides for shape in slide.shapes if shape.has_text_frame)
    assert len(presentation.slides) == 11 and "Bruma & Sal Cosmetics" in client_text
    assert "Portugal, Canary Islands" in client_text and "second carrier" in client_text
    assert "Confirm dangerous-goods classification before quoting." in client_text
    assert "Indicative rate card" not in client_text and "€" not in client_text
    import pdfplumber

    with pdfplumber.open(BytesIO(deck.client_deck_pdf(slides))) as pdf:
        pdf_text = "\n".join(page.extract_text() for page in pdf.pages)
    assert "Confirm dangerous-goods classification before quoting." in pdf_text
    assert "€" not in pdf_text

    from streamlit.testing.v1 import AppTest

    contents = (ROOT / "data" / "samples" / "opportunity3_beauty.txt").read_bytes()
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=45).run()
    app.file_uploader[0].set_value([(filename, contents, "text/plain")]).run()
    extraction.reset_mock()
    reconcile.generate_structured.reset_mock()
    strategy_model.reset_mock()
    next(button for button in app.button if button.label == "Analyse opportunity").click().run()
    assert not app.exception, list(app.exception)
    assert not {"Extract profile", "Reconcile evidence", "Generate decision and strategy"} & {button.label for button in app.button}
    assert [(bar.proto.value, bar.proto.text) for bar in app.get("progress")] == [
        (100, "Analysis complete · decision, strategy and sources ready")
    ]
    extraction.assert_called_once()
    reconcile.generate_structured.assert_called_once()
    strategy_model.assert_called_once()
    win_tab = next(tab for tab in app.tabs if tab.label == "Win Probability")
    profile_tab = next(tab for tab in app.tabs if tab.label == "Profile & Contradictions")
    assert any("Price is the client’s main reason" in warning.value for warning in win_tab.warning)
    assert any("Normal daily parcel volume" == item.value for item in profile_tab.text)
    assert any("aerosol" in str(quote) for table in profile_tab.dataframe for quote in table.value.get("Quote", []))
    pricing_tab = next(tab for tab in app.tabs if tab.label == "Pricing")
    assert any("dangerous-goods classification is unknown" in item.value for item in pricing_tab.warning)
    assert not pricing_tab.get("download_button")

    from test_demo import assert_required_outputs

    assert app.session_state.opportunity_strategy[1].verdict == "GO PARTIAL"
    assert_required_outputs(app)
