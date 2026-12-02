"""Editable PowerPoint and print-ready PDF for the client proposal."""

import re
from dataclasses import dataclass, field
from functools import lru_cache
from io import BytesIO

from matplotlib.font_manager import FontProperties, findfont
from matplotlib.textpath import TextToPath
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, MSO_AUTO_SIZE, PP_ALIGN
from pptx.oxml.xmlchemy import OxmlElement
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

from copilot.display import euro_price, range_text, whole
from copilot.feasibility import _has_source, _reported


ACADEMIC_FOOTER = "Academic exercise, fictional data"
WIDTH, HEIGHT = 13.333, 7.5
NAVY, INK, SLATE = "15263A", "20364D", "465971"
WHITE, PAPER, LINE = "FFFFFF", "F8FAFC", "D6E0E9"
ORANGE, WARM, PALE = "FF9900", "FFE6BD", "E8EEF4"
FONT = "Arial"
FONT_PATH = findfont(FontProperties(family=[FONT, "Liberation Sans", "DejaVu Sans"]))
PRESS_FONT = FontProperties(fname=FONT_PATH).get_name()
_WIDTHS = TextToPath()
_PRIVATE = re.compile(
    r"\b(?:margins?|profitability|win[ -](?:probability|score|estimate)|risk[ -]score|opportunity[ -]score|guardrails?|"
    r"internal (?:only|pricing|costs?)|CONFIDENTIAL|walk[ -]away|password|api key|lost reason|cash position|credit exposure)\b|[\w.+-]+@[\w.-]+\.[a-z]{2,}",
    re.I,
)

# Each response is a capability or a proposed validation activity. Targets are agreed during the pilot.
PAINS = {
    "International expansion": ("Separate international lanes", "Keep a second carrier for destinations outside covered Spain.", "Confirm routing and handoff ownership."),
    "Lack of weekend delivery": ("Weekend service", "Plan Saturday and Sunday handovers and deliveries for eligible parcels.", "Agree weekend cutoffs and track deliveries by weekday."),
    "Low delivery quality": ("Delivery quality", "Use repeat home-delivery attempts and agree when extra proof is needed.", "Measure on-time delivery and successful attempts separately."),
    "Peak collapse": ("Peak readiness", "Review the daily peak curve and agree capacity and escalation before committing.", "Agree peak intake and exception thresholds."),
    "Poor customer service": ("Customer support", "Agree who handles exceptions and how the shipper escalates them.", "Track time to acknowledge and resolve escalations."),
    "Poor tracking / visibility": ("Tracking visibility", "Test tracking events and branded notifications on pilot parcels.", "Measure event completeness and confirm latency requirements."),
    "Price / cost": ("Delivery cost", "Review per-parcel rates against the confirmed eligible lane and parcel mix.", "Compare spend using the same parcel mix and service scope."),
    "Slow claims": ("Claims handling", "Use self-service claims and review time to approval and time to credit separately.", "Measure submission to approval and approval to credit."),
}


@dataclass(frozen=True)
class Text:
    value: str
    x: float
    y: float
    width: float
    height: float
    size: float
    color: str
    bold: bool
    role: str


@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    width: float
    height: float
    color: str


@dataclass(frozen=True)
class Table:
    headers: tuple
    rows: tuple
    widths: tuple
    x: float
    y: float
    row_height: float
    size: float


@dataclass
class Slide:
    title: str
    background: str = PAPER
    items: list = field(default_factory=list)
    sources: list[str] = field(default_factory=list)

    def text(self, value, x, y, width, height, size=19, color=INK, bold=False, role="Body"):
        self.items.append(Text(value, x, y, width, height, size, color, bold, role))

    def rect(self, x, y, width, height, color):
        if width > 0 and height > 0:
            self.items.append(Rect(x, y, width, height, color))

    def table(self, headers, rows, widths, *, y=2.1, row_height=.56, size=17):
        self.items.append(Table(tuple(headers), tuple(tuple(row) for row in rows), tuple(widths), .76, y, row_height, size))


def _client_text(text):
    cleaned = " ".join((text or "").split())
    return cleaned if not _PRIVATE.search(cleaned) else ""


def _excerpt(text, maximum):
    if len(text) <= maximum:
        return text
    return text[:maximum - 1].rsplit(" ", 1)[0].rstrip(",.:;!?") + "…"


def _source(fact):
    return " / ".join(part for part in (_client_text(fact.source_doc), _client_text(fact.source_section)) if part)


def _scope_sources(scope, fields):
    return sorted({
        f"{_client_text(item['document'])} / {_client_text(item['section'])}"
        for item in scope.get("sources", [])
        if item["field"] in fields and _client_text(item["document"]) and _client_text(item["section"])
    })[:8]


def _page(title, subtitle=None, sources=()):
    slide = Slide(title, sources=list(sources))
    slide.rect(.76, .68, .47, .06, ORANGE)
    slide.text(title, .76, .93, 11.82, .64, 34, NAVY, True, "Title")
    if subtitle:
        slide.text(subtitle, .76, 1.65, 11.82, .39, 15, SLATE, role="Subtitle")
    return slide


def _panel(slide, x, y, width, title, body, *, size=19, height=.92):
    slide.text(title, x, y, width, .47, 21, NAVY, True, "Panel heading")
    slide.rect(x, y + .45, width, .018, LINE)
    slide.text(body, x, y + .60, width, height, size, SLATE)


def _cover(company, company_source):
    slide = Slide("Enterprise shipping proposal", NAVY, sources=[company_source] if company_source else [])
    slide.rect(9.68, 0, WIDTH - 9.68, HEIGHT, "20384F")
    slide.rect(9.68, 5.88, WIDTH - 9.68, .08, ORANGE)
    slide.rect(.79, 2.01, .87, .08, ORANGE)
    slide.text("Amazon Shipping", .79, 1.43, 7.85, .44, 21, WARM, True)
    slide.text("Enterprise shipping\nproposal", .76, 2.36, 8.60, 2.02, 51, WHITE, True, "Title")
    slide.text(company or "Client discussion draft", .79, 4.68, 8.42, 1.20, 25, WHITE, role="Subtitle")
    return slide


def _challenge(facts, categories):
    slide = _page("Your shipping priorities", "From your opportunity materials")
    quotes = {}
    for fact in facts:
        quote = _client_text(fact.quote)
        if quote:
            quotes.setdefault(quote, _source(fact))
    if not quotes:
        slide.text("What should the parcel service improve first?", .76, 2.68, 11.65, .72, 30, NAVY, True)
        slide.text("Agree the current baseline and the customer experience the pilot should improve.",
                   .76, 3.74, 10.95, .65, 21, SLATE)
        return slide
    for y, (quote, citation) in zip((2.30, 4.15), list(quotes.items())[:2]):
        slide.rect(.77, y + .03, .06, 1.02, ORANGE)
        slide.text(f"“{_excerpt(quote, 205)}”", 1.03, y, 11.27, 1.14, 25, NAVY)
        slide.text(_excerpt(citation, 133), 1.03, y + 1.19, 11.27, .38, 12, SLATE)
        slide.sources.append(citation)
    if categories:
        labels = ", ".join(PAINS[category][0] for category in categories)
        slide.text(_excerpt(labels, 145), .76, 6.07, 11.8, .36, 15, SLATE)
    return slide


def _success(categories, sources):
    slide = _page("What success looks like", "Agree the baseline, metric definitions and targets before the pilot.", sources)
    priorities = [(PAINS[category][0], PAINS[category][2]) for category in categories[:4]]
    for fallback in (("Parcel eligibility", "Confirm which destinations, cartons and services the pilot covers."),
                     ("Delivery performance", "Measure on-time delivery against the agreed lane commitments."),
                     ("Exceptions", "Review failed deliveries and claims with a named owner.")):
        if len(priorities) < 3:
            priorities.append(fallback)
    slide.table(("Priority", "What to agree or measure"), priorities, (3.4, 8.41), y=2.34, row_height=.75)
    return slide


def _proposal(scope, pricing):
    if pricing.get("bid_blocker"):
        slide = _page("No offer for the current terms", "We can revisit if the tender requirements change.")
        slide.text("The current request cannot be offered as submitted.", .76, 2.45, 11.6, .65, 29, NAVY, True)
        return slide
    names = [_client_text(name) for name in scope.get("not_served_regions", [])]
    regions = ", ".join(name for name in names if name)
    offer = scope.get("offer", {})
    slide = _page("Proposed delivery scope", "Start with an eligible home-delivery lot.", [
        "CONTEXT.md / Service (Service Description)",
        *_scope_sources(scope, {"Geography", "Weight profile", "Parcel dimensions", "Returns requirement", "PUDO requirement"}),
    ])
    region_copy = ", ".join(offer.get("regions", [])) or "Spanish Peninsula and Balearic Islands, subject to postcode validation"
    covered = f"{region_copy}. Forward B2C home delivery, up to 15 kg and 80 × 80 × 60 cm per parcel."
    if not offer.get("lot"):
        covered = "Confirm which shipments fall within the Spanish Peninsula and Balearic Islands. The parcel limits are 15 kg and 80 × 80 × 60 cm."
    _panel(slide, .76, 2.22, 5.55, "Home-delivery lot", covered, height=1.38)
    outside = "International and non-covered Spanish destinations, lockers, returns, palletised B2B, over-limit parcels and Dangerous Goods Category 2."
    if regions:
        outside = f"{_excerpt(regions, 120)} and other non-covered destinations. Lockers, returns, palletised B2B, over-limit parcels and Dangerous Goods Category 2."
    _panel(slide, 6.80, 2.22, 5.76, "Excluded from the offer", outside, height=1.60)
    slide.text("Use a second carrier for excluded shipments. Apply destination and parcel eligibility checks before labels are generated.",
               .76, 5.22, 11.76, .88, 23, NAVY, True)
    return slide


def _volume(scope):
    slide = _page("Parcel volumes for planning", sources=_scope_sources(scope, {
        "Declared parcel volume", "Geography", "Weight profile", "Parcel dimensions", "B2B share", "Returns share",
    }))
    declared, eligible = scope.get("declared"), scope.get("serviceable")
    if declared is None or eligible is None or not declared["high"] or not eligible["low"]:
        slide.text("Confirm the eligible volume before sizing the pilot", .76, 2.45, 11.6, .65, 29, NAVY, True)
        slide.text("Share parcel counts by destination, weight and carton size so we can size the eligible lot.",
                   .76, 3.66, 10.80, .90, 22, SLATE)
        return slide
    slide.text("Daily parcel ranges for the proposed lot", .76, 1.66, 11.8, .38, 15, SLATE, role="Subtitle")
    scale = max(declared["high"], eligible["high"])
    for y, label, values, color in ((2.42, "Reported volume, normalized", declared, "879BB0"),
                                     (3.72, "Estimated eligible volume", eligible, "B65B00")):
        low, high = values["low"], values["high"]
        number = range_text(values, whole, suffix=" parcels/day")
        slide.text(label, .76, y, 6.60, .46, 22, NAVY, True, "Panel heading")
        slide.text(number, 8.67, y, 3.90, .46, 19, NAVY, True)
        slide.rect(.76, y + .62, 11.81, .22, LINE)
        slide.rect(.76, y + .62, 11.81 * high / scale, .22, WARM if color == "B65B00" else PALE)
        slide.rect(.76, y + .62, 11.81 * low / scale, .22, color)
    slide.text("Assumption: the parcel mix may vary by lane. Confirm the forecast period and joint destination, weight and carton mix before committing.",
               .76, 5.20, 11.8, 1.0, 19, SLATE)
    return slide


def _service():
    slide = _page("What Amazon Shipping provides", sources=["CONTEXT.md / Service (Service Description)", "Service_description.pptx / Slides 4, 5 and 8"])
    metrics = [
        ("98.7%", "Delivery accuracy benchmark"),
        ("7 days", "Injection and delivery each week"),
        ("Up to 5", "Home-delivery attempts"),
    ]
    for x, (value, label) in zip((.76, 4.72, 8.68), metrics):
        slide.text(value, x, 2.20, 3.72, .75, 43, NAVY, True)
        slide.text(label, x, 3.02, 3.72, .64, 17, SLATE)
    _panel(slide, .76, 4.19, 5.50, "Claims and proof of delivery",
           "Self-service claims. Funds arrive about 7 calendar days after approval. POUD photo, SOD signature and OTP verification are available.", size=18, height=1.31)
    _panel(slide, 6.81, 4.19, 5.76, "Peak and all-in pricing",
           "Review peak forecasts and agree capacity before launch. Rates include fuel, peak and weekend delivery. Tracking covers every shipment.",
           size=18, height=1.31)
    return slide


def _response(categories, sources):
    slide = _page("How we address your priorities", "Proposed responses for the eligible home-delivery lot.",
                  [*sources, "CONTEXT.md / Service (Service Description)"])
    rows = [PAINS[category][:2] for category in categories] or [
        ("Service gaps", "Compare eligible and excluded shipments by lane, then agree the handoff."),
        ("Peak capacity", "Share a daily forecast and agree acceptance limits and escalation."),
        ("Tracking and claims", "Test the customer notifications and claims workflow during the pilot."),
    ]
    slide.table(("Client priority", "Proposed response"), rows, (3.39, 8.42), y=2.15, row_height=.49 if len(rows) > 5 else .68,
                size=15 if len(rows) > 5 else 17)
    return slide


def _pricing(scope, pricing):
    if pricing.get("bid_blocker"):
        slide = _page("No rate card for this tender", "Rates can be revisited if the tender terms change.")
        slide.text("No rates are proposed for the current request.", .76, 2.60, 11.75, .90, 29, NAVY, True)
        return slide
    if pricing.get("export_hold"):
        slide = _page("Pricing pending classification", "Rates will follow once the offered parcel mix is confirmed.")
        slide.text("Confirm dangerous-goods classification before quoting.", .76, 2.60, 11.75, .90, 29, NAVY, True)
        slide.text("Share the transport classification and confirm which products will be included in the proposed parcel mix.",
                   .76, 3.88, 11.75, 1.0, 22, SLATE)
        return slide
    slide = _page("Pricing for eligible parcels", "Per-parcel rates for home delivery.", [
        "PL_Industry_Challenge.xlsx / Pricing Workbook",
        "CONTEXT.md / Pricing (Pricing Workbook)",
        *_scope_sources(scope, {"Declared parcel volume", "Geography", "Weight profile"}),
    ])
    band_source = pricing.get("rate_band_source")
    if isinstance(band_source, dict):
        parts = [_client_text(band_source[key]) for key in ("document", "section")]
        if all(parts):
            slide.sources.append(" / ".join(parts))
    regions = scope.get("offer", {}).get("regions", [])
    grid = {}
    for row in pricing.get("rate_card", ()):
        if (row["status"] == "served" and row["price_eur"] is not None and row["region"] in regions
                and _client_text(row["band"])):
            grid.setdefault(row["band"], {})[row["region"]] = row["price_eur"]
    if grid and pricing.get("scenarios") and scope.get("offer", {}).get("lot"):
        slide.text("Indicative rate card", .76, 2.09, 11.8, .41, 18, NAVY, True, "Panel heading")
        bands = list(grid)
        sample = list(dict.fromkeys(bands[i * (len(bands) - 1) // 3] for i in range(4)))
        rows = [(_excerpt(band, 48), *(euro_price(grid[band][region]) if region in grid[band] else "Pending"
                                       for region in regions)) for band in sample]
        slide.table(("Weight band", *regions), rows, (3.65, *((8.16 / len(regions),) * len(regions))),
                    y=2.64, row_height=.51, size=16)
        add_ons = {row["service"]: row["price_eur"] for row in pricing.get("add_ons", ())}
        if {"SOD", "OTP"} <= add_ons.keys():
            slide.text(f"Photo (POUD) included. Signature (SOD) +{euro_price(add_ons['SOD'])} and OTP +{euro_price(add_ons['OTP'])} per parcel.",
                       .76, 5.36, 11.8, .44, 16, SLATE)
        slide.text("Assumption: indicative rates use the current parcel mix. Confirm the mix, zones and full rate card before quoting.",
                   .76, 5.98, 11.8, .67, 16, SLATE)
    else:
        slide.text("Confirm the destination and parcel mix before quoting.", .76, 2.60, 11.75, .90, 29, NAVY, True)
        slide.text("We’ll prepare a rate card by covered region and weight band, with optional signature and one-time password priced separately.",
                   .76, 3.88, 11.75, 1.0, 22, SLATE)
    return slide


def _implementation(categories):
    slide = _page("Implementation and peak readiness", "Proposed stages and criteria for moving forward.",
                  ["CONTEXT.md / Service (Service Description)"])
    pilot = "Pilot verified lanes and test tracking, delivery exceptions and claims."
    if "Lack of weekend delivery" in categories:
        pilot = "Include weekend handovers and deliveries in the pilot. Review exceptions by weekday."
    slide.table(("Stage", "Work to complete", "Before moving on"), [
        ("Integration", "Choose API, an integrator or Shipper Central. Test labels and events.", "Verify labels and end-to-end tracking."),
        ("Pilot", pilot, "Review pilot results against agreed targets."),
        ("Ramp-up", "Expand approved lanes and volumes in stages.", "Agree who approves each expansion."),
        ("Peak readiness", "Review the daily forecast, site capacity and escalation contacts.", "Agree intake limits and contingency routing."),
    ], (2.20, 5.30, 4.31), y=2.3, row_height=.82, size=17)
    return slide


def _governance():
    slide = _page("Governance and service measures", "Proposed reporting for the pilot and launch.", ["CONTEXT.md / Service (Service Description)"])
    slide.table(("Measure", "Definition to agree", "Review owner"), [
        ("On-time delivery", "Share delivered by the promised date, by lane.", "Shipper and carrier leads"),
        ("Delivery attempts", "Share delivered by each attempt number.", "Carrier operations"),
        ("Tracking events", "Required events, completeness and timing.", "Integration leads"),
        ("Claims and exceptions", "Track time to approval and time from approval to credit.", "Shipper and carrier leads"),
        ("Peak intake", "Daily parcels accepted against the approved plan.", "Carrier operations"),
    ], (2.69, 6.0, 3.12), y=2.18, row_height=.70, size=17)
    return slide


def _next_steps(scope, pricing, categories, checks):
    slide = _page("Decisions before the pilot", "Confirm scope and nominate owners for the work below.", _scope_sources(scope, {"Geography", "Declared parcel volume"}))
    rows = [
        ("Scope", "Confirm covered postcodes and which carrier will handle excluded services."),
        ("Parcel file", "Share the joint destination, weight and carton mix, plus the daily peak forecast."),
        ("Pilot", "Name an owner for integration and agree when to review pilot results."),
    ]
    if "Slow claims" in categories:
        rows[2] = ("Pilot", "Name an integration owner and agree how to track claims from submission to credit.")
    if pricing.get("bid_blocker"):
        rows = [("Tender terms", "Confirm whether the requirements can be revised before discussing an offer.")]
    elif pricing.get("export_hold"):
        rows.insert(2, ("Classification", "Confirm transport classification for the products in the proposed parcel mix."))
    elif not pricing.get("scenarios"):
        rows.insert(2, ("Rates", "Agree the measurable shipment mix for the indicative rate card."))
    if checks is not None and any(item.kind == "deadline" and item.status == "passed" for item in checks.date_findings):
        rows.insert(0, ("Timing", "Confirm the opportunity is still open and share the current timetable."))
    slide.table(("Workstream", "Request"), rows, (2.70, 9.11), y=2.25, row_height=.68)
    return slide


def proposal_slides(company=None, *, profile=None, scope=None, pricing=None, reconciliation=None, checks=None):
    """Project only cited or explicitly conditional, client-facing data into the slides."""
    scope, pricing = scope or {}, pricing or {}
    facts, categories, company_source = [], [], None
    if profile is not None:
        company_fact = _reported(profile.company, reconciliation)
        if company_fact is not None and not _has_source(company_fact):
            company_fact = next((fact for fact in profile.company.alternatives if _has_source(fact)), None)
        if company_fact is not None:
            company, company_source = company_fact.value, _source(company_fact)
        facts = [fact for fact in profile.pain_points if _has_source(fact)]
        categories = list(dict.fromkeys(fact.value.category for fact in facts))
        if not facts:
            peak = _reported(profile.peak_multiplier, reconciliation)
            if peak is not None and _has_source(peak):
                facts = [peak]
                categories = ["Peak collapse"]
    client_sources = list(dict.fromkeys(source for fact in facts if (source := _source(fact))))
    slides = [
        _cover(_excerpt(_client_text(company), 95), company_source),
        _challenge(facts, categories), _success(categories, client_sources), _proposal(scope, pricing),
        _volume(scope), _service(), _response(categories, client_sources), _pricing(scope, pricing),
        _implementation(categories), _governance(), _next_steps(scope, pricing, categories, checks),
    ]
    for index, slide in enumerate(slides, start=1):
        color = PALE if index == 1 else SLATE
        if index != 1:
            slide.rect(.76, 6.86, 11.81, .015, LINE)
            slide.text(f"{index:02}", 12.22, 7.02, .38, .20, 10, SLATE)
            if slide.sources:
                names = list(dict.fromkeys(source.split(" / ")[0] for source in slide.sources if source))
                slide.text("Sources: " + _excerpt(", ".join(names), 155), .76, 6.62, 11.81, .20, 10, SLATE)
        slide.text(ACADEMIC_FOOTER, .76, 7.02, 10.9, .20, 10, color, role="Disclosure")
    return slides


@lru_cache(maxsize=1024)
def _measure(text, size, bold):
    font = FontProperties(family=PRESS_FONT, size=size, weight="bold" if bold else "regular")
    return _WIDTHS.get_text_width_height_descent(text, font, ismath=False)[0]


def _text_lines(item):
    width = item.width * 72 * .97
    leading = 1.13 * item.size
    maximum = max(1, int((item.height * 72 + .20 * item.size) / leading))
    lines = []
    for paragraph in item.value.split("\n"):
        line = ""
        for word in paragraph.split():
            proposed = f"{line} {word}" if line else word
            if line and _measure(proposed, item.size, item.bold) > width:
                lines.append(line)
                line = word
            else:
                line = proposed
            while line and _measure(line, item.size, item.bold) > width:
                end = len(line) - 1
                while end > 1 and _measure(line[:end], item.size, item.bold) > width:
                    end -= 1
                lines.append(line[:end])
                line = line[end:]
        lines.append(line)
    if len(lines) > maximum:
        lines = lines[:maximum]
        last = lines[-1]
        while last and _measure(last + "…", item.size, item.bold) > width:
            last = last[:-1]
        lines[-1] = last.rstrip(".… ") + "…"
    return lines, leading


def _ppt_text(frame, item):
    frame.clear()
    frame.word_wrap = False
    frame.auto_size = MSO_AUTO_SIZE.NONE
    frame.vertical_anchor = MSO_ANCHOR.TOP
    frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
    lines, leading = _text_lines(item)
    paragraph = frame.paragraphs[0]
    paragraph.text = "\v".join(lines)
    paragraph.space_before = paragraph.space_after = Pt(0)
    paragraph.line_spacing = Pt(leading)
    paragraph.alignment = PP_ALIGN.RIGHT if item.role == "Rate" else PP_ALIGN.LEFT
    font = paragraph.font
    font.name, font.size, font.bold = FONT, Pt(item.size), item.bold
    font.color.rgb = RGBColor.from_string(item.color)


def _cells(item):
    for row_index, row in enumerate((item.headers, *item.rows)):
        x = item.x
        y = item.y + row_index * item.row_height
        color = NAVY if row_index == 0 else WHITE if row_index % 2 == 0 else PALE
        for column, (value, width) in enumerate(zip(row, item.widths)):
            yield row_index, column, Rect(x, y, width, item.row_height - .018, color), Text(
                value, x + .16, y + .105, width - .32, item.row_height - .13, item.size,
                WHITE if row_index == 0 else INK, row_index == 0 or column == 0,
                "Rate" if value.startswith("€") else "Table cell",
            )
            x += width


def client_deck(company=None, *, slides=None) -> bytes:
    """Build the client proposal as a fully editable PowerPoint file."""
    presentation = Presentation()
    presentation.slide_width, presentation.slide_height = Inches(WIDTH), Inches(HEIGHT)
    for model in slides if slides is not None else proposal_slides(company):
        slide = presentation.slides.add_slide(presentation.slide_layouts[6])
        slide.background.fill.solid()
        slide.background.fill.fore_color.rgb = RGBColor.from_string(model.background)
        for item in model.items:
            bounds = [Inches(value) for value in (item.x, item.y)]
            if isinstance(item, Table):
                frame = slide.shapes.add_table(len(item.rows) + 1, len(item.headers), *bounds,
                                               Inches(sum(item.widths)), Inches(item.row_height * (len(item.rows) + 1)))
                frame.name = "Client proposal table"
                for column, width in zip(frame.table.columns, item.widths):
                    column.width = Inches(width)
                for row in frame.table.rows:
                    row.height = Inches(item.row_height)
                for r, c, rect, cell_text in _cells(item):
                    cell = frame.table.cell(r, c)
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = RGBColor.from_string(rect.color)
                    _ppt_text(cell.text_frame, cell_text)
                    cell.margin_left = cell.margin_right = Inches(.16)
                    cell.margin_top = Inches(.105)
                    cell.margin_bottom = 0
            elif isinstance(item, Rect):
                shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, *bounds, Inches(item.width), Inches(item.height))
                theme_style = shape._element.find(qn("p:style"))
                if theme_style is not None:
                    shape._element.remove(theme_style)
                shape.fill.solid()
                shape.fill.fore_color.rgb = RGBColor.from_string(item.color)
                shape.line.fill.background()
            else:
                box = slide.shapes.add_textbox(*bounds, Inches(item.width), Inches(item.height))
                box.name = item.role
                _ppt_text(box.text_frame, item)
        if model.sources:
            frame = slide.notes_slide.notes_text_frame
            frame.clear()
            frame.paragraphs[0].text = "Sources"
            frame.paragraphs[0].runs[0].font.bold = True
            for source in dict.fromkeys(model.sources):
                paragraph = frame.add_paragraph()
                paragraph.text = source
                bullet = OxmlElement("a:buChar")
                bullet.set("char", "•")
                paragraph._p.get_or_add_pPr().append(bullet)

    output = BytesIO()
    presentation.save(output)
    return output.getvalue()


def client_deck_pdf(slides) -> bytes:
    """Render the same slide layouts as a vector PDF using the existing plotting runtime."""
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib.figure import Figure
    from matplotlib.patches import Rectangle

    def draw(figure, item):
        if isinstance(item, Rect):
            figure.add_artist(Rectangle((item.x / WIDTH, 1 - (item.y + item.height) / HEIGHT),
                                        item.width / WIDTH, item.height / HEIGHT, facecolor=f"#{item.color}",
                                        edgecolor="none", transform=figure.transFigure))
        else:
            lines, leading = _text_lines(item)
            for index, line in enumerate(lines):
                rate = item.role == "Rate"
                figure.text((item.x + (item.width if rate else 0)) / WIDTH, 1 - (item.y + index * leading / 72) / HEIGHT,
                            line, color=f"#{item.color}", size=item.size, va="top", ha="right" if rate else "left",
                            family=PRESS_FONT, weight="bold" if item.bold else "regular", parse_math=False)

    output = BytesIO()
    with PdfPages(output, metadata={"Title": "Enterprise shipping proposal"}) as pdf:
        for slide in slides:
            page = Figure(figsize=(WIDTH, HEIGHT), facecolor=f"#{slide.background}")
            for item in slide.items:
                if isinstance(item, Table):
                    for _, _, rectangle, cell_text in _cells(item):
                        draw(page, rectangle)
                        draw(page, cell_text)
                else:
                    draw(page, item)
            pdf.savefig(page)
    return output.getvalue()
