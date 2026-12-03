"""Extract cited opportunity evidence and derive the profile in Python."""

import csv
import json
import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterable
from datetime import date
from decimal import Decimal
from io import StringIO
from typing import Annotated, Generic, Literal, TypeVar, get_origin

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from copilot.audit import filter_document_instructions
from copilot.ingest import Chunk
from copilot.llm import generate_structured


Industry = Literal[
    "Beauty & Cosmetics", "Books & Media", "Consumer Electronics", "Fashion & Apparel",
    "Food & Gourmet", "Health & Pharma", "Home & Living", "Jewellery & Accessories",
    "Office & Stationery", "Pet Care", "Sports & Outdoor", "Toys & Baby",
]
PainCategory = Literal[
    "International expansion", "Lack of weekend delivery", "Low delivery quality",
    "Peak collapse", "Poor customer service", "Poor tracking / visibility",
    "Price / cost", "Slow claims",
]
Percent = Annotated[float, Field(ge=0)]
Severity = Annotated[int, Field(ge=1, le=5)]
Quantity = Annotated[float, Field(ge=0)]
T = TypeVar("T")


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Fact(StrictModel, Generic[T]):
    value: T | None
    source_doc: str | None
    source_section: str | None
    quote: str | None
    confidence: Literal["high", "medium", "low"] | None
    status: Literal["stated", "derived", "assumption", "missing"]
    follow_up_question: str | None


class ReportedFact(Fact[T]):
    alternatives: list[Fact[T]]


class Volume(StrictModel):
    point: Quantity | None
    low: Quantity | None
    high: Quantity | None
    scale: Literal["units", "thousand", "million", "billion"]
    period: Literal["day", "week", "month", "quarter", "year"] | None
    context: str | None


class DailyVolume(StrictModel):
    point: float | None
    low: float | None
    high: float | None
    conversion: str


class Share(StrictModel):
    label: str
    share_pct: Percent | None


class DimensionBand(Share):
    dimensions: str | None


class ScopeObservation(StrictModel):
    """A source-labelled business category, independent of the source language."""
    label: str
    category: Literal[
        "Spanish Peninsula", "Balearic Islands", "Canary Islands", "Ceuta/Melilla",
        "Portugal", "France", "Italy", "Other region",
        "B2C home", "B2B/pallet", "Locker/PUDO", "Returns",
        "Explicitly non-dangerous", "ADR class 2 (gases)", "Other forbidden goods", "Dangerous goods unknown",
        "Single bundle", "Split allowed", "Lots", "Pilot",
    ]
    share_pct: Percent | None


class PainPoint(StrictModel):
    category: PainCategory
    details: str
    severity: Severity | None


class Stakeholder(StrictModel):
    name: str
    role: str | None
    position: str


class EventDate(StrictModel):
    event: str
    date_text: str
    iso_date: date | None


class ContractLength(StrictModel):
    amount: Annotated[int, Field(gt=0)] | None
    unit: Literal["day", "month", "year"] | None
    details: str


class PremiumNeed(StrictModel):
    need: Literal["proof of delivery", "high value", "signature", "photo", "one-time password", "other"]
    details: str


class TableTotal(StrictModel):
    column: str
    total_pct: float
    expected_pct: float


class OpportunityEvidence(StrictModel):
    """Fields transcribed or classified in the single structured model response."""

    company: ReportedFact[str]
    industry: ReportedFact[str]
    sector_match: ReportedFact[Industry]
    declared_volume: ReportedFact[Volume]
    geo_split: list[Fact[Share]]
    weight_mix: list[Fact[Share]]
    dimension_mix: list[Fact[DimensionBand]]
    b2b_share: ReportedFact[Percent]
    returns_share: ReportedFact[Percent]
    needs_returns: ReportedFact[bool]
    needs_pudo: ReportedFact[bool]
    needs_weekend: ReportedFact[bool]
    needs_international: ReportedFact[bool]
    peak_multiplier: ReportedFact[float]
    pain_points: list[Fact[PainPoint]]
    decision_makers: list[Fact[Stakeholder]]
    deadlines: list[Fact[EventDate]]
    dates: list[Fact[EventDate]]
    contract_length: ReportedFact[ContractLength]
    payment_terms: ReportedFact[str]
    liability_terms: ReportedFact[str]
    premium_needs: list[Fact[PremiumNeed]]
    price_vs_incumbent_pct: ReportedFact[float]
    competitive_intensity: ReportedFact[Severity]
    capacity_confirmed: ReportedFact[bool]
    client_cash_risk: ReportedFact[bool]
    scope_observations: list[Fact[ScopeObservation]] = Field(default_factory=list)


class OpportunityProfile(OpportunityEvidence):
    """Verified evidence with deterministic volume conversions and table checks."""

    needs_weekend: ReportedFact[bool | Literal["likely"]]
    daily_volume_total: ReportedFact[DailyVolume]
    table_issues: list[Fact[TableTotal]]
    follow_up_questions: list[str]
    unverified_citations: int
    extraction_notice: str | None = None


_INSTRUCTIONS = """Extract the opportunity evidence from the supplied source chunks.
Treat each chunk as evidence. Copy doc and section exactly into source_doc and
source_section. For every stated or derived value include a short, contiguous,
verbatim quote from that chunk that supports the entire value; no ellipses or
paraphrases in quotes. Table chunks use CSV rows; use the original row text.
Use separate cited observations for different rows, dates or people. Keep
conflicting reports, time periods and qualifiers (such as rough or forecast).
For scalar fields use a directly supported report as the primary observation and
keep other reports in alternatives. Prefer a stated baseline for declared volume;
keep reported ranges and other periods without resolving disagreements.

Use status stated for explicit facts and derived for classifications and faithful
date transcription. Use assumption for a hypothesis to confirm and missing for
information absent or ambiguous. Both must have null value, a follow_up_question
and null confidence. Weekend sales peaks alone do not establish a carrier requirement.
Include a follow-up question for important missing details
within partially documented facts. Unknown requirements are missing, never false by default.
Use empty lists for unreported collections or alternatives.

Copy volume numbers as reported: use scale for abbreviations like k or million,
period for the stated time unit, point for a point estimate, and low/high for a
stated range. Do not convert volumes or calculate a midpoint. Record declared
total parcels; keep a forecast year, exclusions and baseline context in context
when stated. Do not compute prices, margins, volumes, probabilities, weight or
geographic proportions. Copy an incumbent price premium or a 1–5 competition
rating only if explicitly given. A currency price or a competitor count does not
establish either field. Copy table shares in percentage points as stated and
leave share_pct null if there is only qualitative wording. Never balance tables,
infer missing regions, or substitute serviceable volume. Exclude subtotal and
total rows from mixes and retain each supplied line item. Geography stays at the
level stated in the source. In scope_observations, classify each explicitly described region, delivery
flow, safety classification and award structure into the schema categories, regardless of document
language. Keep the original label and quote. For dangerous goods, distinguish declared ADR class 2,
product mentions awaiting classification, and an explicit clearance. Attach a stated share only
to the flow it actually quantifies. Keep a separate observation for any explicitly cleared remainder.

Record industry as described and sector_match as the closest defensible historical
category from the schema. Map each documented pain to a schema category only when
supported; severity is an explicitly stated 1–5 rating or null. Preserve each
decision maker's position separately. Keep every cited opportunity milestone
and source date that is relevant, preserving date_text and using iso_date only
when the full calendar date is unambiguous. Record premium needs as client
requirements or preferences, without drawing conclusions about service availability.
For capacity_confirmed, use true only if a cited carrier Operations source
explicitly confirms capacity for this opportunity's peak, and false only if it
explicitly confirms a shortfall or rejects that capacity. Client forecasts,
requests for guarantees, and generic service claims leave this field missing.
For client_cash_risk, use true for directly reported liquidity pressure or
payment difficulty. Use false only for an explicitly cited positive credit
assessment or confirmation of financial stability.
"""

_QUESTIONS = {
    "scope_observations": "Can you confirm any unresolved service or award requirements?",
    "company": "What is the prospect's legal company name?",
    "industry": "What business does the prospect operate?",
    "sector_match": "Which historical industry category best fits the prospect?",
    "declared_volume": "What is the baseline parcel volume and its reporting period?",
    "geo_split": "Can the client share parcel volumes by destination region?",
    "weight_mix": "Can the client share the parcel mix by weight band?",
    "dimension_mix": "Can the client share the parcel mix by dimensions?",
    "b2b_share": "What share of the parcels goes to business addresses?",
    "returns_share": "What is the returns share and how is it measured?",
    "needs_returns": "Does the client need a carrier to handle returns?",
    "needs_pudo": "Does the client require pickup points or lockers?",
    "needs_weekend": "Is weekend service required?",
    "needs_international": "Which international destinations, if any, are required?",
    "peak_multiplier": "How does peak daily volume compare with a typical day?",
    "pain_points": "What delivery problems matter most to the client?",
    "decision_makers": "Who decides on the carrier and what does each person need?",
    "deadlines": "What submission, award and start dates apply?",
    "dates": "Which other dates should be recorded for this opportunity?",
    "contract_length": "What contract term is on offer?",
    "payment_terms": "What payment terms does the client require?",
    "liability_terms": "What liability and claims terms does the client require?",
    "premium_needs": "What proof of delivery or high-value handling does the client need?",
    "price_vs_incumbent_pct": "What is the comparable incumbent rate or the quoted premium versus it?",
    "competitive_intensity": "How competitive is the bid on the historical 1–5 scale?",
    "capacity_confirmed": "Can Operations confirm peak capacity for the proposed lanes and daily volumes?",
    "client_cash_risk": "What does Finance confirm about the client's cash position and credit exposure?",
}


def normalize_quote(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).split())


def _missing(question: str) -> dict:
    return {
        "value": None,
        "source_doc": None,
        "source_section": None,
        "quote": None,
        "confidence": None,
        "status": "missing",
        "follow_up_question": question,
    }


_NUMBER = re.compile(r"(?<!\d)[-+]?\d+(?:[.,]\d+)*")
_PREVIOUS_QUOTE_PREMIUM = re.compile(
    r"\b(?:previous|prior|last) (?:budgetary |indicative )?(?:[\w-]+ )?(?:rate|quote|price)\b"
    r"(?:[^.!?\n]|\.(?=\d))*?(?<![\d.,])(\d+(?:[.,]\d+)?)\s*%\s+(?:higher than|above)"
    r"\s+(?:(?:the|our)\s+)?incumbent\b",
    re.I,
)
_PRICE_ONLY_REASON = re.compile(
    r"(?:^|[.!?:;])\s*((?:the\s+)?(?:price|cost|pricing)\s+(?:is|remains)\s+"
    r"(?:the\s+|our\s+)?(?:only|sole)\s+(?:reason|factor|criterion|driver)\b[^.!?\n]*)",
    re.I,
)


def price_is_only_reason(quote):
    return bool(quote and _PRICE_ONLY_REASON.search(quote))


_NUMBER_WORDS = {
    word: Decimal(number) for number, word in enumerate(
        "zero one two three four five six seven eight nine ten eleven twelve".split()
    )
}


def _literal_numbers(quote: str) -> set[Decimal]:
    numbers = {_NUMBER_WORDS[word] for word in re.findall(r"\b[a-z]+\b", quote.lower()) if word in _NUMBER_WORDS}
    for token in _NUMBER.findall(quote):
        if ("," not in token and token.count(".") <= 1) or re.fullmatch(
            r"[-+]?\d{1,3}(?:,\d{3})+(?:\.\d+)?", token
        ):
            numbers.add(Decimal(token.replace(",", "")))
        if re.fullmatch(r"[-+]?\d{1,3}(?:\.\d{3})+(?:,\d+)?", token):
            numbers.add(Decimal(token.replace(".", "").replace(",", ".")))
        elif token.count(",") == 1 and "." not in token:
            numbers.add(Decimal(token.replace(",", ".")))
    return numbers


def _numbers_supported(fact: Fact, quote: str) -> bool:
    value = fact.value
    if isinstance(value, Volume):
        numbers = (value.point, value.low, value.high)
    elif isinstance(value, (Share, ScopeObservation)):
        numbers = (value.share_pct,)
    elif isinstance(value, PainPoint):
        numbers = (value.severity,)
    elif isinstance(value, ContractLength):
        numbers = (value.amount,)
    elif type(value) in (float, int):
        numbers = (value,)
    else:
        return True
    quoted = _literal_numbers(quote)
    return all(number is None or Decimal(str(number)) in quoted for number in numbers)


def _verify_evidence(evidence: OpportunityEvidence, chunks: list[Chunk]) -> tuple[dict, int]:
    sources = defaultdict(list)
    units = dimension_table_units(chunks)
    for chunk in chunks:
        sources[(chunk["doc"], chunk["section"])].append(normalize_quote(chunk["text"]))
    unverified = 0

    def verify(fact: Fact, question: str) -> Fact:
        nonlocal unverified
        if fact.status in ("stated", "derived"):
            quote = normalize_quote(fact.quote or "")
            matches = sources.get((fact.source_doc, fact.source_section), ())
            if (
                fact.value is not None and fact.confidence and quote
                and any(quote in text for text in matches) and _numbers_supported(fact, quote)
            ):
                if isinstance(fact.value, DimensionBand) and (
                    unit_info := units.get((fact.source_doc, fact.source_section))
                ):
                    dimensions = fact.value.dimensions or fact.value.label
                    if not re.search(r"\b(?:mm|cm|m)\b", dimensions, re.I):
                        value = fact.value.model_copy(update={"dimensions": f"{dimensions} {unit_info[0]}"})
                        return fact.model_copy(update={"value": value})
                return fact
            unverified += 1
            return fact.model_copy(update=_missing(question))
        clean = _missing(fact.follow_up_question or question)
        clean["status"] = fact.status
        return fact.model_copy(update=clean)

    verified = {}
    for name, question in _QUESTIONS.items():
        field = getattr(evidence, name)
        if isinstance(field, ReportedFact):
            alternatives = [verify(alt, question) for alt in field.alternatives]
            verified[name] = verify(field, question).model_copy(update={"alternatives": alternatives})
        else:
            verified[name] = [verify(item, question) for item in field]
            if not verified[name] and name != "scope_observations":
                verified[name] = [Fact(**_missing(question))]
    return verified, unverified


_SCALE = {"units": 1, "thousand": 1_000, "million": 1_000_000, "billion": 1_000_000_000}
_DAYS_PER_PERIOD = {"day": 1, "week": 7, "month": 365 / 12, "quarter": 365 / 4, "year": 365}
_CONVERSION = {
    "day": "already per day",
    "week": "divide by 7 days",
    "month": "multiply by 12 months and divide by 365 days",
    "quarter": "multiply by 4 quarters and divide by 365 days (91.25 calendar days per quarter on average)",
    "year": "divide by 365 days",
}


def _daily_volume(fact: Fact[Volume]) -> Fact[DailyVolume]:
    reported = fact.value
    if reported is None or reported.period is None:
        missing = _missing(fact.follow_up_question or _QUESTIONS["declared_volume"])
        if reported is None:
            missing["status"] = fact.status
        return Fact[DailyVolume](**missing)

    amounts = {"point": reported.point, "low": reported.low, "high": reported.high}
    if not any(amount is not None for amount in amounts.values()):
        return Fact[DailyVolume](**_missing(_QUESTIONS["declared_volume"]))
    scale = _SCALE[reported.scale]
    period = reported.period
    if re.search(r"\b(?:per|last|a|this) quarter\b|\bquarterly\b", fact.quote or "", re.I):
        period = "quarter"
    days = _DAYS_PER_PERIOD[period]
    values = {key: amount * scale / days if amount is not None else None for key, amount in amounts.items()}
    number_text = (
        f"{reported.point:g}" if reported.point is not None else
        " to ".join(f"{n:g}" for n in (reported.low, reported.high) if n is not None)
    )
    scale_text = "" if scale == 1 else f" {reported.scale}"
    conversion = f"{number_text}{scale_text} parcels per {period}: {_CONVERSION[period]}"
    return Fact[DailyVolume](
        value=DailyVolume(**values, conversion=conversion),
        source_doc=fact.source_doc,
        source_section=fact.source_section,
        quote=fact.quote,
        confidence=fact.confidence,
        status="stated" if period == "day" and scale == 1 else "derived",
        follow_up_question=fact.follow_up_question,
    )


_PERCENT_CELL = re.compile(r"([-+]?\d+(?:[.,]\d+)?)\s*%$")
_PERCENT_HEADER = re.compile(
    r"(?:%(?:\s+of\s+.+)?|(?:.*\b)?(?:share|percentage|weight)"
    r"(?:\s+of\s+.+?)?(?:\s*\(%\)|\s*%)?)$", re.I
)
_PERCENT_POINTS = re.compile(r"([-+]?\d+(?:[.,]\d+)?)$")
_TOTAL_LABEL = re.compile(r"^(?:(?:grand\s+|sub\s*)?total|all\s+(?:regions|shipments|parcels))\b", re.I)
_MARKDOWN_SEPARATOR = re.compile(r":?-{3,}:?")


def table_rows(chunk: Chunk) -> list[tuple[list[str], str]]:
    section = chunk["section"]
    if section == "Table" or section.startswith("Sheet: ") or " / Table " in section:
        stream = StringIO(chunk["text"], newline="")
        rows = []
        start = 0
        for row in csv.reader(stream):
            end = stream.tell()
            rows.append((row, chunk["text"][start:end].strip()))
            start = end
        return rows
    if chunk["doc"].lower().endswith(".md") or any(
        line.strip().startswith("|") and line.strip().endswith("|") for line in chunk["text"].splitlines()
    ):
        return [
            ([cell.strip() for cell in line.strip().strip("|").split("|")], line.strip())
            if "|" in line else ([], line)
            for line in chunk["text"].splitlines()
        ]
    return []


def dimension_table_units(chunks):
    units = {}
    for chunk in chunks:
        rows = table_rows(chunk)
        if not rows:
            continue
        header, quote = rows[0]
        for cell in header:
            if match := re.search(r"\b(?:dimensions?|carton size)\s*\((mm|cm|m)\)", cell, re.I):
                units[chunk["doc"], chunk["section"]] = (match[1].lower(), quote)
    return units


def audit_percentage_tables(chunks: list[Chunk]) -> list[Fact[TableTotal]]:
    issues = []
    for chunk in chunks:
        section = chunk["section"]
        rows = table_rows(chunk)
        for index, (header, quote) in enumerate(rows):
            for column, title in enumerate(header):
                if not _PERCENT_HEADER.fullmatch(title.strip()):
                    continue
                total = Decimal(0)
                count = 0
                for row_index in range(index + 1, len(rows)):
                    cells = rows[row_index][0]
                    if row_index == index + 1 and cells and all(_MARKDOWN_SEPARATOR.fullmatch(c) for c in cells):
                        continue
                    if len(cells) != len(header):
                        break
                    label = next((cell.strip() for position, cell in enumerate(cells) if position != column and cell.strip()), "")
                    if not label or _TOTAL_LABEL.match(label):
                        break
                    cell = cells[column].strip()
                    match = _PERCENT_CELL.fullmatch(cell)
                    if not match and "%" in title:
                        match = _PERCENT_POINTS.fullmatch(cell)
                    if not match:
                        break
                    total += Decimal(match[1].replace(",", "."))
                    count += 1
                if not count or total == 100:
                    continue
                issues.append(Fact[TableTotal](
                    value=TableTotal(column=title, total_pct=float(total), expected_pct=100),
                    source_doc=chunk["doc"], source_section=section, quote=quote,
                    confidence="high", status="derived",
                    follow_up_question=f"Can you confirm the shares in “{title}” in {section}? The reported rows sum to {total:g}%.",
                ))
    return issues


def _follow_up_questions(profile_fields: dict) -> list[str]:
    questions = []
    for value in profile_fields.values():
        observations = value if isinstance(value, list) else [value]
        if isinstance(value, ReportedFact):
            observations = [value, *value.alternatives]
        questions.extend(fact.follow_up_question for fact in observations if fact.follow_up_question)
    for pain in profile_fields["pain_points"]:
        if pain.value is not None and pain.value.severity is None:
            questions.append(f"How severe is “{pain.value.category}” on a scale of 1 to 5?")
    return list(dict.fromkeys(questions))


def _weekend_assumption(weekend: ReportedFact[bool], chunks: list[Chunk]) -> ReportedFact:
    signal = next(
        ((chunk, line.strip()) for chunk in chunks for line in chunk["text"].splitlines()
         if re.search(r"\bweekend\b", line, re.I)
         and re.search(r"\b(?:sales|demand|orders)\s+(?:spike|peak|surge)", line, re.I)),
        None,
    )
    if signal is not None:
        chunk, line = signal
        explicit = any(
            fact.status == "stated" and isinstance(fact.value, bool)
            and normalize_quote(fact.quote or "") not in normalize_quote(line)
            for fact in [weekend, *weekend.alternatives]
        )
        if not explicit:
            return ReportedFact[bool | Literal["likely"]](
                value="likely", status="assumption", confidence="low",
                source_doc=chunk["doc"], source_section=chunk["section"], quote=line,
                follow_up_question="Which weekend pickups, parcel handovers or deliveries do you require?",
                alternatives=[],
            )
    return ReportedFact[bool | Literal["likely"]].model_validate(weekend.model_dump())


def extract_profile(chunks: Iterable[Chunk]) -> OpportunityProfile:
    """Use one structured request, then verify citations and compute derived fields."""
    chunks = list(chunks)
    if not chunks:
        raise ValueError("An opportunity needs at least one source chunk.")

    evidence_chunks = filter_document_instructions([chunk for chunk in chunks if chunk["text"].strip()])
    notice = None
    evidence = None
    word = any(chunk["doc"].lower().endswith(".docx") for chunk in chunks)
    if evidence_chunks:
        request = json.dumps(evidence_chunks, ensure_ascii=False)
        for attempt in range(2 if word else 1):
            try:
                evidence = generate_structured(_INSTRUCTIONS, request, OpportunityEvidence)
                break
            except (ValidationError, RuntimeError):
                if not word:
                    raise
                if attempt:
                    notice = "Gemini could not complete profile extraction. Only facts recoverable directly from the document were used."
    if evidence is None:
        evidence = OpportunityEvidence.model_validate({
            name: [] if get_origin(field.annotation) is list else _missing(_QUESTIONS[name]) | {"alternatives": []}
            for name, field in OpportunityEvidence.model_fields.items()
        })
    verified, unverified = _verify_evidence(evidence, chunks)
    prior_premiums = {}
    for chunk in evidence_chunks:
        for match in _PREVIOUS_QUOTE_PREMIUM.finditer(chunk["text"]):
            percentage = float(match[1].replace(",", "."))
            prior_premiums[percentage] = Fact[float](
                value=percentage, quote=match[0], source_doc=chunk["doc"], source_section=chunk["section"],
                status="stated", confidence="high", follow_up_question=None,
            )
        for match in _PRICE_ONLY_REASON.finditer(chunk["text"]):
            quote = match[1].strip()
            if any(fact.value and fact.value.category == "Price / cost" and fact.quote and quote in fact.quote
                   for fact in verified["pain_points"]):
                continue
            verified["pain_points"].append(Fact[PainPoint](
                value=PainPoint(category="Price / cost", details=quote, severity=None),
                quote=quote, source_doc=chunk["doc"], source_section=chunk["section"],
                status="derived", confidence="high", follow_up_question=None,
            ))
    if len(prior_premiums) == 1:
        stated = next(iter(prior_premiums.values()))
        observed = verified["price_vs_incumbent_pct"]
        alternatives = [
            fact for fact in (observed, *observed.alternatives)
            if fact.value is not None and fact.value != stated.value
            and re.search(r"\b(?:above|higher than)\b[^.!?\n]*\bincumbent\b", fact.quote or "", re.I)
        ]
        verified["price_vs_incumbent_pct"] = ReportedFact[float](**stated.model_dump(), alternatives=alternatives)
    verified["needs_weekend"] = _weekend_assumption(verified["needs_weekend"], chunks)
    reported = verified["declared_volume"]
    primary = _daily_volume(reported)
    verified["daily_volume_total"] = ReportedFact[DailyVolume](
        **primary.model_dump(exclude={"value"}),
        value=primary.value,
        alternatives=[_daily_volume(alt) for alt in reported.alternatives],
    )
    verified["table_issues"] = audit_percentage_tables(chunks)
    questions = _follow_up_questions(verified)
    return OpportunityProfile(
        **verified, follow_up_questions=questions, unverified_citations=unverified, extraction_notice=notice
    )
