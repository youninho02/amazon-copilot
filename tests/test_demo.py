from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock

from streamlit.testing.v1 import AppTest

from copilot import llm, risk, strategist
from copilot.demo import DEMO_FILES, cached_strategy, load_demo_snapshot
from copilot.reconcile import refresh_reconciliation_dates


ROOT = Path(__file__).resolve().parents[1]


def assert_required_outputs(app):
    def tab(name):
        return next(item for item in app.tabs if item.label == name)

    decision = tab("Decision")
    strategy = tab("Strategy & Follow-ups")
    assert any(item.value == "Summary for managers" for item in decision.subheader)
    assert any(item.proto.label == "Download internal summary (PDF)" for item in decision.get("download_button"))
    assert any(item.value == "**Executive summary**" for item in decision.markdown)
    decision_metrics = {metric.label: metric.value for metric in decision.metric}
    score, denominator = decision_metrics["Opportunity score"].split("/")
    assert 0 <= int(score) <= 100 and denominator == "100"
    assert float(decision_metrics["Win probability"].removesuffix("%")) >= 0
    score, denominator = decision_metrics["Risk score"].split("/")
    assert 0 <= int(score) <= 100 and denominator == "100"
    assert sum("Range" in item.value for item in decision.caption) >= 3
    assert {metric.label for metric in tab("Risk").metric} >= {"Operational", "Commercial", "Financial"}
    table = next(item.value for item in tab("Pricing").dataframe if {"Scenario", "Price per parcel"} <= set(item.value))
    assert list(table["Scenario"]) == ["Aggressive", "Balanced", "Conservative"]
    prices = list(table["Price per parcel"])
    assert all(price.startswith("€") for price in prices)
    assert any(item.value == "Commercial strategy" for item in strategy.subheader)
    assert any(item.value == "Questions to ask first" for item in strategy.subheader) and strategy.code
    win = tab("Win Probability")
    assert next(item.value for item in win.metric if item.label == "Estimated win probability") == decision_metrics["Win probability"]
    assert any("Range" in item.value for item in win.caption)
    assert any(item.value == "Similar deals we won" for item in win.subheader)
    assert any(item.value == "Similar deals we won" for item in decision.subheader)
    matching = [table.value for table in win.dataframe if "Similarity" in table.value]
    shortlist = [table.value for table in decision.dataframe if "Similarity" in table.value]
    if matching:
        assert shortlist[0].equals(matching[0].head(3))
    if not matching or len(matching[0]) < 3:
        assert any("Few comparable wins" in item.value for item in decision.caption)
    assert next(item.value for item in tab("Risk").metric if item.label == "Risk out of 100") == decision_metrics["Risk score"]
    assert any(len(item.value.get("Deal ID", [])) == 10 for item in win.dataframe)

    app.session_state.workspace_tab = "Client Deck"
    app.run()
    assert [button.proto.label for button in tab("Client Deck").get("download_button")] == ["Download PowerPoint", "Download PDF"]
    app.session_state.workspace_tab = "Sources"
    app.run()
    assert any(any(item.value.get("Quote or source excerpt", [])) for item in tab("Sources").dataframe)
    assert not app.exception, list(app.exception)


def test_tender_demo_cites_weekend_need_and_shows_a_conditional_clean_lot():
    tender = load_demo_snapshot("Tecnomania")
    weekend = tender.profile.needs_weekend
    assert weekend.value is True and weekend.source_section.startswith("3.1") and "weekend coverage" in weekend.quote
    assert "weekend_f" not in tender.results["win"]["unconfirmed_inputs"]
    win = tender.results["win"]
    clean = win["clean_lot"]
    assert clean["probability"]["low"] > win["probability"]["low"]
    assert "home delivery" in clean["assumption"] and clean["follow_up"].endswith("?")


def test_offline_demo_snapshots_validate_with_fresh_dates():
    for name in DEMO_FILES:
        demo = load_demo_snapshot(name)
        today = demo.reconciliation.checks.as_of + timedelta(days=40)
        checked = refresh_reconciliation_dates(demo.reconciliation, demo.profile, today)
        assert checked.checks.as_of == today
        assert all(item.days_from_today == (item.date - today).days for item in checked.checks.date_findings)
        data = demo.results
        risks = risk.assess_risk(demo.profile, data["scope"], data["pricing"], checked.checks, checked, win=data["win"])
        inputs = strategist.build_strategy_input(demo.profile, checked, data["scope"], data["pricing"],
                                                 data["win"], data["score"], risks)
        assert cached_strategy(demo, inputs) is not None


def test_demo_buttons_complete_without_raw_packs_or_gemini(monkeypatch):
    read_bytes = Path.read_bytes

    def without_raw(path):
        if path.parent.name == "raw":
            raise FileNotFoundError(path)
        return read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", without_raw)
    client = Mock(side_effect=AssertionError("Offline demos should never create an API client"))
    monkeypatch.setattr(llm.genai, "Client", client)
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=45).run()
    for name in DEMO_FILES:
        next(button for button in app.button if button.label == f"Load demo: {name}").click().run()
        assert not app.exception, list(app.exception)
        assert any("Offline demo" in caption.value for caption in app.caption)
        assert app.session_state.opportunity_profile.company.value == name
        assert app.session_state.opportunity_strategy[1].executive_summary
        assert not any(button.label == "Analyse opportunity" for button in app.button)
        decision = next(tab for tab in app.tabs if tab.label == "Decision")
        deadline_warnings = [item.value for item in decision.warning if "Confirm the tender is still open" in item.value]
        if name == "Tecnomania":
            assert deadline_warnings == [
                "Submission deadline (11 Sep 2026) and award date (6 Nov 2026) have passed. Confirm the tender is still open."
            ]
            profile = next(tab for tab in app.tabs if tab.label == "Profile & Contradictions")
            timeline = next(item.value for item in profile.dataframe if {"Event", "Date", "Status"} <= set(item.value))
            assert {"2026-07-01", "2026-07-24", "2026-09-11", "2026-09-25", "2026-10-23", "2026-11-06", "2026-11-27", "2027-01-01"} <= set(timeline["Date"])
        else:
            assert not deadline_warnings
        assert_required_outputs(app)
    assert len(app.session_state.pipeline_entries) == 2
    decision = next(tab for tab in app.tabs if tab.label == "Decision")
    values = {item.label: item.value for item in decision.metric}
    assert values["Win probability"] == "55.6%" and values["Opportunity score"] == "53/100"
    assert not any("automatic no-go threshold" in item.value for item in decision.error)
    pricing = next(tab for tab in app.tabs if tab.label == "Pricing")
    assert any("Estimate (to be confirmed)" in item.value for item in pricing.warning)
    assert any("AUTO NO-GO · 8.4%" in item.value for item in pricing.error)
    scenarios = next(item.value for item in pricing.dataframe if "Target profit after costs (%)" in item.value)
    assert list(scenarios["Target profit after costs (%)"]) == ["13.0%", "17.0%", "21.0%"]
    assert list(scenarios["Price per parcel"]) == ["€1.33", "€1.39", "€1.47"]
    balanced = scenarios.set_index("Scenario").loc["Balanced"]
    assert balanced["Revenue range"] == "€1,439,932–€1,469,443"
    assert balanced["Total contract value (flat-rate estimate)"] == "Contract term unconfirmed"
    assert any("Canary share is unknown" in item.value for item in pricing.text)
    assert not pricing.get("download_button")

    app.session_state.workspace_tab = "Pipeline"
    app.run()
    rows = next(tab for tab in app.tabs if tab.label == "Pipeline").dataframe[0].value
    assert list(rows["Opportunity"]) == ["Tecnomania", "Pink Papaya"]
    assert list(rows["Rank"]) == [1, 2]
    assert list(rows["Expected annual profit after costs"]) == ["€233,853", "€136,173"]
    assert list(rows["Pricing basis"]) == ["Estimated", "Estimate (to be confirmed)"]
    client.assert_not_called()


def test_pricing_table_renders_sensitivity_when_a_scenario_range_is_missing():
    app = AppTest.from_string('''
from app import _show_opportunity_pricing
from copilot.demo import load_demo_snapshot
from copilot.feasibility import assess_profile
from copilot.pricing import price_opportunity

demo = load_demo_snapshot("Pink Papaya")
scope = assess_profile(demo.profile, demo.reconciliation, chunks=demo.chunks)
report = price_opportunity(scope, demo.chunks)
report["base_case"]["scenarios"]["balanced"]["annual_revenue_eur"] = None
_show_opportunity_pricing(report, scope, "GO")
''', default_timeout=45).run()
    assert not app.exception
    scenarios = next(item.value for item in app.dataframe if "Revenue range" in item.value)
    assert list(scenarios["Revenue range"]) == [
        "€1,373,824–€1,401,980", "€1,439,932–€1,469,443", "€1,513,272–€1,544,286",
    ]


def test_rate_limited_upload_can_open_an_offline_snapshot(monkeypatch):
    error = llm.GeminiRateLimitError("Gemini rate limit. Use a Load demo button to open an offline snapshot.")
    generate = Mock(side_effect=error)
    monkeypatch.setattr("copilot.extract.generate_structured", generate)
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=45).run()
    app.file_uploader[0].set_value([("new-opportunity.txt", b"A new opportunity", "text/plain")]).run()
    next(button for button in app.button if button.label == "Analyse opportunity").click().run()
    assert any("Load demo" in error.value for error in app.error)
    assert app.file_uploader[0].value[0].name == "new-opportunity.txt"

    next(button for button in app.button if button.label == "Load demo: Tecnomania").click().run()
    assert not app.exception
    assert app.session_state.opportunity_profile.company.value == "Tecnomania"
    generate.assert_called_once()
