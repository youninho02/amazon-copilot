import csv
from io import StringIO
from pathlib import Path

from streamlit.testing.v1 import AppTest

from app import TABS, _range_text, _rate_card_csv
from copilot.ui import STAGES, architecture_diagram


def test_architecture_has_every_stage_in_pipeline_order():
    names = [name for _, stages in STAGES for name, _ in stages]
    assert names == ["Ingest", "Extract", "Reconcile", "Feasibility", "Pricing", "Win model",
                     "Scoring", "Risk", "Strategist", "Deck"]
    rendered = architecture_diagram()
    assert all(f"<strong>{name}</strong>" in rendered for name in names)
    assert all(description for _, _, description in TABS)


def test_range_formatting_is_readable_without_changing_values():
    assert _range_text({"low": 1234, "high": 3500}, "€") == "€1,234–€3,500"
    assert _range_text({"low": "12.5%", "high": "32.8%"}) == "12.5%–32.8%"
    assert _range_text({"low": 23.45, "high": 23.45}) == "23.45"
    assert _range_text(None, "€", decimals=0) == "Pending"


def test_rate_card_csv_contains_only_offered_regions_including_add_ons():
    rates = [{"Region": region, "Weight band": "0–1 kg", "Status": "served", "EUR per parcel": 1.41}
             for region in ("Spanish Peninsula", "Balearic Islands", "Portugal", "All lanes")]
    addons = [{"Weight band": "OTP", "Status": "add-on", "EUR per parcel": .35}]
    exported = _rate_card_csv(rates, addons, ["Spanish Peninsula"])
    rows = list(csv.DictReader(StringIO(exported.decode("utf-8-sig"))))
    assert [row["Region"] for row in rows] == ["Spanish Peninsula", "Spanish Peninsula"]
    assert [row["Weight band"] for row in rows] == ["0–1 kg", "OTP"]


def test_empty_and_cleared_uploads_and_section_selector_are_safe():
    app_path = Path(__file__).resolve().parents[1] / "app.py"
    app = AppTest.from_file(str(app_path), default_timeout=45).run()
    app.file_uploader[0].set_value([("empty.txt", b"", "text/plain")]).run()
    assert not app.exception
    assert not any(button.label == "Analyse opportunity" for button in app.button)
    app.file_uploader[0].set_value([("notes.txt", b"Opportunity notes", "text/plain")]).run()
    app.file_uploader[0].set_value(None).run()
    next(widget for widget in app.selectbox if widget.label == "Open section").select("About / How it works").run()
    assert app.session_state.workspace_tab == "About / How it works"
    assert not app.exception
    assert any("Open Opportunity inputs" in item.value for item in app.info)
