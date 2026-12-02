from copilot import sources
from copilot.audit import source_trap_flags
from copilot.reconcile import run_checks
from test_extract import _fact, _mock_model
from copilot.extract import extract_profile
from copilot.assumptions import BD_SOURCE, apply_overrides


def test_source_register_preserves_quotes_and_separates_bd_assumptions(monkeypatch):
    chunks = [dict(doc="mail.eml", section="Email body", text="B2B is 6%.", date_if_any="2026-06-11")]
    _mock_model(monkeypatch, b2b_share=_fact(chunks, "B2B is 6%.", 6) | {"alternatives": []})
    profile = extract_profile(chunks)
    changed = apply_overrides(profile, {"price_vs_incumbent_pct": 18})
    register = sources.build_sources(
        chunks=chunks, original=profile, profile=changed, checks=run_checks(chunks, profile),
        win={"sources": [], "comparables": [{"id": "OPP-2025-1000", "outcome": "Lost"}], "follow_ups": [],
             "premium": 18, "premium_is_assumption": True, "unconfirmed_inputs": []},
    )
    assert any(row["Document"] == BD_SOURCE and "18" in row["Assumption"] for row in register["assumptions"])
    assert BD_SOURCE not in {row["Document"] for row in register["documents"]}
    assert any(row["Quote or source excerpt"] == "B2B is 6%." for row in register["claims"])
    assert register["comparables"][0]["id"] == "OPP-2025-1000"
    assert register["external"] == []


def test_source_checks_keep_document_date_and_ignore_uninvoked_external_urls():
    chunks = [dict(doc="mail.eml", section="Email body", text="Must not be distributed outside that context. https://example.invalid",
                   date_if_any="2026-06-11")]
    register = sources.build_sources(chunks=chunks, audit_flags=source_trap_flags(chunks))
    row = next(row for row in register["claims"] if row["Document"] == "mail.eml")
    assert row["Quote or source excerpt"].lower() == "not be distributed outside that context"
    assert row["Date"] == "2026-06-11"
    assert register["external"] == []
