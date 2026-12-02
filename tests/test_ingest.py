import csv
import json
from io import StringIO
from pathlib import Path

import pytest

from copilot.ingest import ingest_files


RAW = Path(__file__).resolve().parents[1] / "data" / "raw"


def _demo(filename):
    path = RAW / filename
    if not path.is_file():
        pytest.skip(f"Local challenge document unavailable: {filename}")
    return filename, path.read_bytes()


def test_tecnomania_tables_retain_sections_and_source_values():
    filename, contents = _demo("Opportunity1_Tecnomania.docx")
    chunks = ingest_files([(filename, contents)])
    assert all(chunk["doc"] == filename for chunk in chunks)

    weight_table = next(chunk for chunk in chunks if chunk["text"].startswith("Weight band,"))
    weights = list(csv.reader(StringIO(weight_table["text"])))
    assert weight_table["section"].startswith("5.4")
    assert weights[0] == ["Weight band", "% of shipments"]
    assert sum(int(row[1].removesuffix("%")) for row in weights[1:]) == 110

    timeline = next(chunk for chunk in chunks if chunk["text"].startswith("Milestone,Date"))
    assert timeline["date_if_any"] == "2026-06-22"
    assert ["Award decision", "6 November 2026"] in list(csv.reader(StringIO(timeline["text"])))


def test_pink_papaya_preserves_email_dates_alongside_other_files():
    filename, contents = _demo("Opportunity2_PinkPapaya.docx")
    chunks = ingest_files([("supplement.txt", b"Supplement"), (filename, contents)])
    assert chunks[0]["doc"] == "supplement.txt"
    assert all(chunk["doc"] == filename for chunk in chunks[1:])
    assert json.loads(json.dumps(chunks)) == chunks

    cover = next(chunk for chunk in chunks if "Last updated: 11 June 2026" in chunk["text"])
    june_12 = next(chunk for chunk in chunks if "Spain was about 76%" in chunk["text"])
    june_13 = next(chunk for chunk in chunks if 'France is not a "maybe later"' in chunk["text"])
    assert cover["date_if_any"] == "2026-06-11"
    assert june_12["date_if_any"] == "2026-06-12"
    assert june_13["date_if_any"] == "2026-06-13"
    assert june_12["section"] != june_13["section"]
