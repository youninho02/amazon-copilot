import csv
from io import StringIO
from pathlib import Path

from streamlit.testing.v1 import AppTest

from app import TABS, _rate_card_csv
from copilot.display import euro_price, euro_total, percent, percent_points, profile_value, prose, range_text, score_text, whole
from copilot.ui import STAGES, architecture_diagram


def test_architecture_has_every_stage_in_pipeline_order():
    names = [name for _, stages in STAGES for name, _ in stages]
    assert names == ["Ingest", "Extract", "Reconcile", "Feasibility", "Pricing", "Win model",
                     "Scoring", "Risk", "Strategist", "Deck"]
    rendered = architecture_diagram()
    assert all(f"<strong>{name}</strong>" in rendered for name in names)
    assert all(description for _, _, description in TABS)


def test_range_formatting_is_readable_without_changing_values():
    values = {"low": 1234, "high": 3500}
    assert range_text(values, euro_total) == "€1,234–€3,500"
    assert range_text(values, whole, suffix=" parcels/day") == "1,234–3,500 parcels/day"
    assert range_text({"low": .125, "high": .328}, percent) == "12.5%–32.8%"
    assert range_text({"low": 23.45, "high": 23.45}, whole, suffix="/100") == "23/100"
    assert range_text(None, euro_total) == "Pending"
    assert values == {"low": 1234, "high": 3500}


def test_commercial_formats_distinguish_percentage_storage_and_output_units():
    assert percent(.17) == percent_points(17) == "17.0%"
    assert profile_value({"label": "Mainland Spain", "share_pct": 85}) == "label: Mainland Spain · share pct: 85.0%"
    assert profile_value(8.255, "price_vs_incumbent_pct") == "8.3%"
    assert euro_price(1.394) == "€1.39"
    assert prose("€1.465 per parcel and €1 per parcel") == "€1.47 per parcel and €1.00 per parcel"
    assert prose("2.92e+06 parcels per year and 3500 to 4000 parcels per day") == (
        "2,920,000 parcels/year and 3,500–4,000 parcels/day"
    )
    assert score_text(52.56) == "53/100"
    assert prose("At 13–17% margin, €1.394 per parcel covers 1500 parcels per day. Score 52.56/100.") == (
        "At 13.0%–17.0% margin, €1.39 per parcel covers 1,500 parcels/day. Score 53/100."
    )


def test_rate_card_csv_contains_only_offered_regions_including_add_ons():
    rates = [{"Region": region, "Weight band": "0–1 kg", "Status": "served", "EUR per parcel": 1.41}
             for region in ("Spanish Peninsula", "Balearic Islands", "Portugal", "All lanes")]
    addons = [{"Weight band": "OTP", "Status": "add-on", "EUR per parcel": .35}]
    exported = _rate_card_csv(rates, addons, ["Spanish Peninsula"])
    rows = list(csv.DictReader(StringIO(exported.decode("utf-8-sig"))))
    assert [row["Region"] for row in rows] == ["Spanish Peninsula", "Spanish Peninsula"]
    assert [row["Weight band"] for row in rows] == ["0–1 kg", "OTP"]
    assert [row["EUR per parcel"] for row in rows] == ["1.41", "0.35"]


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
