import pytest

from copilot import extract, win_model
from copilot.historical import load_history
from copilot.ingest import ingest_file
from test_extract import _fact, _mock_model


def test_sensitivity_and_comparables_handle_missing_inputs(monkeypatch):
    chunks = ingest_file("notes.txt", b"Fashion business. Peak collapse is the only issue, severity 4. No PUDO.")
    _mock_model(
        monkeypatch,
        sector_match=_fact(chunks, "Fashion business", "Fashion & Apparel") | {"alternatives": []},
        pain_points=[_fact(chunks, "Peak collapse is the only issue, severity 4", {
            "category": "Peak collapse", "details": "Peak collapse", "severity": 4,
        })],
        needs_pudo=_fact(chunks, "No PUDO", False) | {"alternatives": []},
    )
    profile = extract.extract_profile(chunks)
    scope = {"geo_fit": {"low": .75, "high": .75}, "serviceable": {"low": 2700, "high": 2900}}
    history = load_history()
    result = win_model.assess_win(profile, scope, history=history)
    assert result["probability"]["low"] < result["probability"]["high"]
    assert result["premium_is_assumption"] and "comp" in result["unconfirmed_inputs"]
    assert [row["premium"] for row in result["sensitivity"]] == [0, 5, 10, 15, 20]
    assert [row["warning"] for row in result["sensitivity"]] == [False] * 4 + [True]
    assert result["drivers"][0]["feature"] == "geo_fit"
    assert len(result["comparables"]) == 10
    assert set(row["id"] for row in result["comparables"]).isdisjoint(row["id"] for row in history.oversize_flags)
    assert all("lost_reason" in row and "outcome" in row for row in result["comparables"])


def test_backtest_is_out_of_fold_and_calibration_counts_total():
    result = win_model.backtest(load_history())
    assert len(result["folds"]) == 5
    assert result["auc"] == pytest.approx(.69, abs=.025)
    assert .5 < result["accuracy"] < .8
    assert sum(row["count"] for row in result["calibration"]) == 360
    assert sum(row["count"] * row["observed"] for row in result["calibration"]) == pytest.approx(191)
