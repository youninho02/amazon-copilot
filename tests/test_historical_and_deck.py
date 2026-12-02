from io import BytesIO
from pathlib import Path

from pptx import Presentation

from copilot.deck import ACADEMIC_FOOTER, client_deck
from copilot.historical import PERCENT_UNITS, load_history
from copilot.win_model import M, MODEL_FEATURES, comparables


def test_historical_import_normalizes_categories_and_flags_oversize_ceiling():
    history = load_history()
    assert len(history.rows) == 360 and len(history.oversize_flags) == 90
    example = next(r for r in history.rows if r["id"] == "OPP-2025-1010")
    assert example["incumbent"] == "CTT"
    assert (example["geo_fit"], example["oversized"], example["price_vs"]) == (.98, .228, -5.6)
    assert PERCENT_UNITS["geo_fit"] == "fraction"
    assert PERCENT_UNITS["price_vs"] == PERCENT_UNITS["margin"] == "percentage points"
    flag = next(r for r in history.oversize_flags if r["id"] == "OPP-2025-1004")
    assert flag["reported"] == 5848 and round(flag["ceiling"]) == 5599


def test_workbook_and_csv_imports_agree_when_raw_workbook_is_available():
    path = Path(__file__).resolve().parents[1] / "data" / "raw" / "Historical_Opportunities.xlsx"
    if not path.is_file():
        return
    workbook, csv = load_history(path), load_history()
    assert workbook.oversize_flags == csv.oversize_flags
    assert workbook.rows[0]["price_vs"] == csv.rows[0]["price_vs"] == 14.5


def test_outcome_and_completed_cycle_columns_cannot_enter_the_model():
    assert {"touches", "days", "lost_reason", "margin"}.isdisjoint(MODEL_FEATURES)
    assert set(M["features"]) == MODEL_FEATURES
    assert comparables(industry=" Fashion & Apparel ") == comparables(industry="Fashion & Apparel")


def test_client_deck_displays_academic_footer():
    pptx = Presentation(BytesIO(client_deck("A test prospect")))
    assert 10 <= len(pptx.slides) <= 12
    for slide in pptx.slides:
        actual = [shape for shape in slide.shapes if shape.has_text_frame and shape.text == ACADEMIC_FOOTER]
        assert len(actual) == 1
        assert actual[0].top + actual[0].height <= pptx.slide_height
