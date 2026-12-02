from pathlib import Path

import pytest

from copilot.audit import accepted_traps, dangerous_goods_export_hold, source_trap_flags
from copilot.ingest import ingest_file


def test_all_accepted_findings_have_a_copilot_flag_and_handling():
    flags = accepted_traps()
    assert [flag.id for flag in flags] == [f"T{n}" for n in range(19, 51)]
    assert all(flag.title and flag.source and flag.follow_up for flag in flags)


@pytest.mark.parametrize(("filename", "expected"), [
    ("Opportunity1_Tecnomania.docx", set(range(23, 38))),
    ("Opportunity2_PinkPapaya.docx", {38, 39, 40, 41, 47}),
])
def test_source_flags_match_demo_evidence_even_after_renaming(filename, expected):
    source = Path(__file__).resolve().parents[1] / "data" / "raw" / filename
    if not source.is_file():
        pytest.skip(f"Local challenge document unavailable: {filename}")
    chunks = ingest_file("renamed-opportunity.docx", source.read_bytes())
    matched = source_trap_flags(chunks)
    assert {f"T{n}" for n in expected} <= {item.trap.id for item in matched}
    assert all(
        item.source_doc == "renamed-opportunity.docx" and any(
            chunk["section"] == item.source_section and item.quote in chunk["text"] for chunk in chunks
        ) for item in matched
    )
    assert not source_trap_flags(ingest_file("other.txt", b"Generic account notes."))


def test_export_hold_requires_applicable_classification_for_all_flagged_goods():
    def note(day, text):
        return {"doc": "Product review.txt", "section": day, "date_if_any": day, "text": text}

    inquiry = note("2026-11-18", "Some orders contain aerosol cosmetics. There are also lithium batteries.")
    assert "classification is unknown" in dangerous_goods_export_hold([inquiry])
    clearance = note("2026-11-19", "All aerosols are confirmed as Category 1.")
    assert dangerous_goods_export_hold([inquiry, clearance])
    full_clearance = note("2026-11-20", "All offered SKUs have been classified as non-dangerous goods.")
    assert dangerous_goods_export_hold([inquiry, clearance, full_clearance]) is None
    hypothetical = note("2026-11-20", "All offered SKUs are Category 1?")
    assert dangerous_goods_export_hold([inquiry, hypothetical])
    forbidden = note("2026-11-20", "The lithium batteries are classified as Category 2.")
    assert "Category 2" in dangerous_goods_export_hold([inquiry, forbidden])
    newer_question = note("2026-11-21", "Some of the aerosols remain unclassified.")
    assert dangerous_goods_export_hold([inquiry, full_clearance, newer_question])
    assert dangerous_goods_export_hold([note("2026-11-18", "The pilot includes shirts and trousers.")]) is None
