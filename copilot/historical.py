"""Import historical opportunities with explicit units and source-row checks."""

import csv
from dataclasses import dataclass
from pathlib import Path

from openpyxl import load_workbook


HIST = Path(__file__).resolve().parents[1] / "data" / "historical_clean.csv"
PERCENT_UNITS = {
    "geo_fit": "fraction",
    "oversized": "fraction",
    "intl_share": "fraction",
    "price_vs": "percentage points",
    "margin": "percentage points",
}
OVERSIZE_TOLERANCE_PARCELS = 2
CATEGORY_FIELDS = ("industry", "source", "incumbent", "intl", "pudo", "b2b", "weekend", "pain", "outcome", "lost_reason")
WORKBOOK_HEADERS = {
    "Opportunity ID": "id", "Company": "company", "Industry": "industry", "Year": "year",
    "Lead Source": "source", "Incumbent Carrier": "incumbent", "Daily Volume (Total)": "vol_total",
    "Geo Fit %": "geo_fit", "Daily Volume (Serviceable)": "vol_serv", "Avg Weight (kg)": "avg_w",
    "Oversized %": "oversized", "Requires Intl?": "intl", "Intl Volume Share": "intl_share",
    "Requires PUDO?": "pudo", "Requires B2B?": "b2b", "Weekend Need?": "weekend",
    "Annual Revenue Potential (EUR)": "rev", "Main Pain Point": "pain", "Pain Severity (1-5)": "pain_sev",
    "Price vs Incumbent %": "price_vs", "Competitive Intensity (1-5)": "comp", "Sales Cycle Touches": "touches",
    "Decision Time (days)": "days", "Contract Length (months)": "contract", "Outcome": "outcome",
    "Lost Reason": "lost_reason", "Final Margin %": "margin",
}


@dataclass
class HistoricalData:
    rows: list[dict]
    oversize_flags: list[dict]


def _read_rows(path: Path):
    if path.suffix.casefold() == ".xlsx":
        workbook = load_workbook(path, read_only=True, data_only=True)
        try:
            rows = workbook["Historical Opportunities"].values
            fields = [WORKBOOK_HEADERS[header.strip()] for header in next(rows)]
            yield from (dict(zip(fields, row)) for row in rows)
        finally:
            workbook.close()
    else:
        with path.open(encoding="utf-8-sig", newline="") as file:
            yield from csv.DictReader(file)


def load_history(path: str | Path = HIST) -> HistoricalData:
    """Keep workbook percentage scales and flag volumes above the eligibility ceiling."""
    data = HistoricalData(rows=[], oversize_flags=[])
    for row_number, row in enumerate(_read_rows(Path(path)), start=2):
        if not row.get("id"):
            continue
        for field in CATEGORY_FIELDS:
            value = row[field]
            row[field] = value.strip() if isinstance(value, str) else value
        for field in (*PERCENT_UNITS, "vol_total", "vol_serv"):
            value = row[field]
            row[field] = float(value) if value not in (None, "") else None
        data.rows.append(row)

        ceiling = row["vol_total"] * (1 - row["oversized"])
        if row["vol_serv"] - ceiling > OVERSIZE_TOLERANCE_PARCELS:
            data.oversize_flags.append({
                "id": row["id"], "source_row": row_number,
                "reported": int(row["vol_serv"]), "ceiling": round(ceiling, 3),
            })
    return data
