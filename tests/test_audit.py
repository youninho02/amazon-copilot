from pathlib import Path

import pytest

from copilot.audit import accepted_traps, source_trap_flags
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
