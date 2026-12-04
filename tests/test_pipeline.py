import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from copilot import pipeline, reconcile, strategist
from test_extract import _mock_model


def _row(name, revenue, probability, margin):
    quote = {"scenarios": {"balanced": {"annual_revenue_eur": revenue, "actual_margin": margin}}} if revenue else {"scenarios": {}}
    return pipeline.snapshot(name, "GO PARTIAL", {"score": None}, quote, {"probability": probability},
                             {"level": "Medium", "rules": []})


def test_pipeline_uses_serviceable_balanced_revenue_and_probability_bounds():
    larger = _row("Larger", {"low": 100, "high": 200}, {"low": .5, "high": .75}, .2)
    smaller = _row("Smaller", {"low": 100, "high": 100}, {"low": .5, "high": .5}, .2)
    pending = _row("Pending", None, {"low": .5, "high": .5}, None)
    loss = _row("Loss", {"low": 100, "high": 200}, {"low": .5, "high": .75}, -.2)
    assert larger["expected"] == pytest.approx({"low": 10, "high": 30})
    assert loss["expected"] == pytest.approx({"low": -30, "high": -10})
    assert [(row["name"], row["rank"]) for row in pipeline.rank_entries([pending, smaller, larger, loss])] == [
        ("Larger", 1), ("Smaller", 2), ("Loss", 3), ("Pending", None),
    ]


def test_pipeline_uses_base_contribution_when_it_disagrees_with_range_midpoint():
    def row(name, annual_base):
        pricing = {"scenarios": {}, "base_case": {"indicative": True, "scenarios": {"balanced": {
            "annual_revenue_eur": {"low": 0, "high": 1000}, "base_annual_revenue_eur": annual_base, "actual_margin": .2,
        }}}}
        return pipeline.snapshot(name, "GO", {"score": None}, pricing,
                                 {"probability": {"low": .1, "high": .9}, "base_probability": .5},
                                 {"level": "Medium", "rules": []})

    rows = pipeline.rank_entries([row("Lower base", 100), row("Higher base", 300)])
    assert [item["name"] for item in rows] == ["Higher base", "Lower base"]
    assert [item["base_expected"] for item in rows] == pytest.approx([30, 10])
    assert all(item["indicative"] for item in rows)


def test_explanation_uses_numeric_inputs_only_and_rejects_unsupplied_values(monkeypatch):
    row = _row("Never send this company name", {"low": 100, "high": 200}, {"low": .5, "high": .75}, .2)
    metrics = pipeline.ranking_metrics(pipeline.rank_entries([row]))
    model = Mock(side_effect=[pipeline.RankingExplanation(text="Rank 1 has €42 of expected contribution."),
                              pipeline.RankingExplanation(text="Rank 1 has €10 to €30 in expected contribution.")])
    monkeypatch.setattr(pipeline, "generate_structured", model)
    assert pipeline.explain_ranking(metrics) == "Rank 1 has €10 to €30 in expected contribution."
    assert model.call_count == 2
    for call in model.call_args_list:
        payload = call.args[1]
        assert json.loads(payload) == metrics
        assert "Never send" not in payload and "GO PARTIAL" not in payload


def test_pipeline_keeps_multiple_uploads_and_restores_the_original_analysis(monkeypatch):
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=45).run()
    extraction = _mock_model(monkeypatch)
    empty_conflicts = reconcile.ContradictionPass(contradictions=[])
    reconciliation = Mock(side_effect=[RuntimeError("Temporary failure"), empty_conflicts, empty_conflicts])
    monkeypatch.setattr(reconcile, "generate_structured", reconciliation)
    draft = strategist.Strategy.model_validate({
        "verdict": "NURTURE", "lot": None, "recommended_scenario": None, "negotiation": [],
        "reasons": [{"text": text, "evidence_ids": ["E1"]} for text in
                    ("Confirm parcel volumes.", "Confirm the destination mix.", "Confirm parcel weights.")],
        "executive_summary": [{"text": "Qualify the parcel mix.", "evidence_ids": ["E1"]}],
        "risk_assessment": {"text": "The scope needs review.", "evidence_ids": ["E1"]},
        "commercial_strategy": {"text": "Confirm the eligible scope.", "evidence_ids": ["E1"]},
        "follow_ups": [{"action": "Confirm scope", "owner": "Business Development",
                        "question": "Could you confirm the parcel mix?", "evidence_ids": ["E1"]}],
        "client_email": {"subject": "Parcel information", "body": "Could you confirm the parcel mix?"},
    })
    strategy = Mock(return_value=draft)
    monkeypatch.setattr(strategist, "generate_structured", strategy)
    files = [(f"{name}.txt", f"{name.capitalize()} opportunity notes.".encode(), "text/plain") for name in ("first", "second")]
    for index, file in enumerate(files):
        app.file_uploader[0].set_value([file]).run()
        next(button for button in app.button if button.label == "Analyse opportunity").click().run()
        if index == 0:
            assert any("Could not compare the sources" in item.value for item in app.error)
            assert app.session_state.opportunity_profile is not None
            assert not app.get("progress")
            strategy.assert_not_called()
            next(button for button in app.button if button.label == "Analyse opportunity").click().run()
        assert not app.exception, list(app.exception)
        assert app.session_state.opportunity_strategy[1].verdict == "NURTURE"
        decision = next(tab for tab in app.tabs if tab.label == "Decision")
        for label in ("Opportunity score", "Win probability", "Risk score"):
            assert any(item.value == f"**{label}**" for item in decision.markdown)
        assert sum(item.value == "Not enough data" for item in decision.markdown) == 3
        assert not any(item.value == "Opportunity score breakdown" for item in decision.subheader)

    app.session_state.workspace_tab = "Pipeline"
    app.run()
    table = next(tab for tab in app.tabs if tab.label == "Pipeline").dataframe[0].value
    assert set(table["Opportunity"]) == {"first.txt", "second.txt"}
    assert "Rank" not in table and "Expected annual contribution" not in table
    pipe = next(tab for tab in app.tabs if tab.label == "Pipeline")
    assert any(item.value == "Qualify first" for item in pipe.subheader)

    app.file_uploader[0].set_value([files[0]]).run()
    assert not app.exception, list(app.exception)
    assert extraction.call_count == 2
    assert reconciliation.call_count == 3
    strategy.assert_not_called()
    assert app.session_state.opportunity_profile is not None
    assert len(app.session_state.pipeline_entries) == 2


def test_pipeline_ranks_only_active_opportunities_and_displays_blocker(monkeypatch):
    from streamlit.testing.v1 import AppTest

    active = _row("Active", {"low": 10, "high": 20}, {"low": .5, "high": .6}, .2)
    blocked = _row("Blocked", {"low": 1000, "high": 2000}, {"low": .5, "high": .6}, .2)
    nurture = _row("Qualification", {"low": 100, "high": 200}, {"low": .5, "high": .6}, .2)
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=45).run()
    app.session_state.workspace_tab = "Pipeline"
    app.session_state.pipeline_entries = {
        "active": active, "blocked": {**blocked, "verdict": "NO-GO", "blocker": "Buyer rejects a split award."},
        "nurture": {**nurture, "verdict": "NURTURE"},
    }
    explanation = Mock(return_value="Ranking reviewed.")
    monkeypatch.setattr(pipeline, "explain_ranking", explanation)
    app.run()
    pipe = next(tab for tab in app.tabs if tab.label == "Pipeline")
    ranking, ranking_details, not_pursued, qualify_first = (item.value for item in pipe.dataframe)
    assert list(ranking_details["Opportunity"]) == ["Active"]
    assert list(ranking["Opportunity"]) == ["Active"] and list(ranking["Rank"]) == [1]
    assert list(not_pursued["Verdict"]) == ["NO-GO"] and list(not_pursued["Reason to stop"]) == ["Buyer rejects a split award."]
    assert list(qualify_first["Opportunity"]) == ["Qualification"]
    assert "Rank" not in not_pursued and "Rank" not in qualify_first
    assert {"Not pursued", "Qualify first"} <= {item.value for item in pipe.subheader}
    next(button for button in app.button if button.label == "Explain the ranking").click().run()
    explanation.assert_called_once_with(pipeline.ranking_metrics(pipeline.rank_entries([active])))
