"""Reconcile cited accounts and check dates and internal consistency in code."""

import json
import re
from calendar import month_name, monthrange
from collections import defaultdict
from collections.abc import Iterable, Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Literal
from pydantic import ValidationError

from copilot.extract import (
    Fact, OpportunityProfile, StrictModel, TableTotal, audit_percentage_tables,
    normalize_quote, table_rows,
)
from copilot.audit import filter_document_instructions
from copilot.ingest import Chunk, parse_source_date
from copilot.llm import generate_structured


class Citation(StrictModel):
    source_doc: str
    source_section: str
    quote: str


class DatedCitation(Citation):
    source_date: str | None


class Statement(Citation):
    who: str
    what: str


class AttributedStatement(Statement):
    source_date: str | None


class ProposedContradiction(StrictModel):
    topic: str
    statements: list[Statement]
    preferred_index: int
    reason: str
    follow_up_question: str


class ContradictionPass(StrictModel):
    contradictions: list[ProposedContradiction]


class Contradiction(ProposedContradiction):
    statements: list[AttributedStatement]


class DateFinding(StrictModel):
    event: str
    date: date
    kind: Literal["deadline", "document_date", "date_mention"]
    status: Literal["passed", "past", "due_today", "today", "due_soon", "upcoming", "future"]
    days_from_today: int
    source: DatedCitation
    follow_up_question: str | None


class FigureIssue(StrictModel):
    kind: Literal["peak_share", "volume_growth"]
    topic: str
    reported_value: float
    implied_value: float
    calculation: str
    assumption: str
    sources: list[DatedCitation]
    follow_up_question: str


class OpportunityChecks(StrictModel):
    as_of: date
    table_issues: list[Fact[TableTotal]]
    date_findings: list[DateFinding]
    figure_issues: list[FigureIssue]


class Reconciliation(StrictModel):
    contradictions: list[Contradiction]
    checks: OpportunityChecks
    follow_up_questions: list[str]
    unverified_contradictions: int
    reconciliation_notice: str | None = None


_CONTEXT = Path(__file__).resolve().parents[1] / "CONTEXT.md"
_SERVICE_SECTION = "Service (Service Description)"
_DUE_SOON_DAYS = 14
_DAYS_PER_YEAR = 365
_PERCENT_TOLERANCE = Decimal("1")
_MONTH = (
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
)
_DATE = re.compile(
    r"(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)|"
    rf"\b\d{{1,2}}\s+{_MONTH}\s+\d{{4}}\b|\b{_MONTH}\s+\d{{1,2}},?\s+\d{{4}}\b", re.I
)
_DEADLINE = re.compile(
    r"\b(?:deadlines?|due|submissions?|submit|cut[ -]?off|bidders confirm|"
    r"window closes|shortlist announcement|best and final offer|"
    r"award (?:date|decision)|contract execution|service commencement|"
    r"service start|launch date|go[- ]live)\b",
    re.I,
)
_DOCUMENT_DATE = re.compile(r"^(?:date|sent|issued|last updated):|\b(?:rfq issued|window opens)\b", re.I)
_YEAR = re.compile(r"(?<!\d)(?:19|20)\d{2}(?!\d)")
_MULTIPLIER = re.compile(r"\b(\d+(?:[.,]\d+)?)\s*[x×](?!\w)", re.I)
_ANNUAL_SHARE = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*%\s+of\s+(?:(?:the|our|its)\s+)?(?:annual|full[- ]year|yearly)\s+volume",
    re.I,
)
_GROWTH_LINK = re.compile(
    r"\bbased on (?:FY\s*)?((?:19|20)\d{2})\s+(?:actuals|baseline|volumes?)\s+plus\s+"
    r"(?:our\s+)?(\d+(?:[.,]\d+)?)\s*%\s+(?:projected\s+)?growth\b",
    re.I,
)


def _cited(chunk: Chunk, quote: str) -> DatedCitation:
    return DatedCitation(source_doc=chunk["doc"], source_section=chunk["section"],
                         quote=quote, source_date=chunk["date_if_any"])


class _Sources:
    def __init__(self, chunks: Iterable[Chunk]):
        self.chunks = defaultdict(list)
        for chunk in chunks:
            self.chunks[chunk["doc"], chunk["section"]].append((chunk, normalize_quote(chunk["text"])))

    def verify(self, citation: Citation) -> DatedCitation | None:
        quote = normalize_quote(citation.quote)
        for chunk, text in self.chunks.get((citation.source_doc, citation.source_section), ()):
            if quote and quote in text:
                return _cited(chunk, citation.quote)
        return None

    def for_fact(self, fact: Fact) -> DatedCitation | None:
        if not (fact.source_doc and fact.source_section and fact.quote):
            return None
        return self.verify(Citation(source_doc=fact.source_doc, source_section=fact.source_section, quote=fact.quote))


def _explicit_dates(text: str) -> Iterator[date]:
    for match in _DATE.finditer(text):
        value = parse_source_date(match[0].replace(".", ""))
        if value:
            yield date.fromisoformat(value)


def _date_status(event, day, kind, today):
    days = (day - today).days
    question = None
    if kind == "deadline":
        if days < 0:
            status = "passed"
            question = f"Is “{event}” still actionable, and what is the current date?"
        elif days == 0:
            status = "due_today"
        elif days <= _DUE_SOON_DAYS:
            status = "due_soon"
        else:
            status = "upcoming"
        if status in ("due_today", "due_soon"):
            question = f"Can you confirm the timing and next action for “{event}”?"
    else:
        status = "past" if days < 0 else "today" if days == 0 else "future"
    return {"status": status, "days_from_today": days, "follow_up_question": question}


def refresh_reconciliation_dates(result, profile, today):
    if result.checks.as_of == today:
        return result
    findings = [item.model_copy(update=_date_status(item.event, item.date, item.kind, today))
                for item in result.checks.date_findings]
    checks = result.checks.model_copy(update={"as_of": today, "date_findings": findings})
    return result.model_copy(update={"checks": checks,
        "follow_up_questions": collect_follow_up_questions(checks, profile, result.contradictions)})


def _check_dates(
    chunks: list[Chunk], profile: OpportunityProfile | None, sources: _Sources, today: date
) -> list[DateFinding]:
    findings: list[DateFinding] = []
    seen_dates = set()
    dated_documents = set()

    def add(event: str, day: date, kind: str, source: DatedCitation) -> None:
        key = source.source_doc, source.source_section, day, kind, event
        if key in seen_dates:
            return
        seen_dates.add(key)
        findings.append(DateFinding(
            event=event, date=day, kind=kind, source=source, **_date_status(event, day, kind, today),
        ))

    for chunk in chunks:
        rows = table_rows(chunk)
        entries = (
            [(next((cell.strip() for cell in row if cell.strip() and not list(_explicit_dates(cell))), ""), quote)
             for row, quote in rows if row]
            if rows else [("", line.strip()) for line in chunk["text"].splitlines() if line.strip()]
        )
        for label, quote in entries:
            content = label or quote
            kind = "date_mention"
            if _DEADLINE.search(content):
                kind = "deadline"
            elif _DOCUMENT_DATE.search(content):
                kind = "document_date"
            event = label or (
                "Document or message date" if kind == "document_date" else
                "Deadline or milestone mentioned" if kind == "deadline" else "Date mentioned"
            )
            for day in _explicit_dates(quote):
                add(event, day, kind, _cited(chunk, quote))
                dated_documents.add((chunk["doc"], day))

    for chunk in chunks:
        source_date = chunk["date_if_any"]
        if source_date:
            for day in _explicit_dates(source_date):
                key = chunk["doc"], day
                if key not in dated_documents:
                    add("Source date", day, "document_date", _cited(chunk, source_date))
                    dated_documents.add(key)

    # Profile labels preserve the meaning of deadlines written in free-form prose.
    if profile is not None:
        for facts, kind in ((profile.deadlines, "deadline"), (profile.dates, "date_mention")):
            for fact in facts:
                event = fact.value
                if event is None or (source := sources.for_fact(fact)) is None:
                    continue
                for day in _explicit_dates(source.quote):
                    if day != event.iso_date:
                        continue
                    existing = any(
                        finding.date == day and finding.source.source_doc == source.source_doc
                        and finding.source.source_section == source.source_section
                        and normalize_quote(source.quote) in normalize_quote(finding.source.quote)
                        and (kind != "deadline" or finding.kind == "deadline")
                        for finding in findings
                    )
                    if not existing:
                        add(event.event, day, kind, source)
    return sorted(findings, key=lambda finding: (finding.date, finding.source.source_doc))


def _check_peak(chunks: list[Chunk]) -> Iterator[FigureIssue]:
    peak_weeks = []
    shares = []
    monthly = defaultdict(dict)
    months = {name.casefold(): index for index, name in enumerate(month_name) if name}
    for chunk in chunks:
        rows = table_rows(chunk)
        multiplier_column = next(
            (i for i, cell in enumerate(rows[0][0]) if "multiplier" in cell.casefold()), None
        ) if rows else None
        if rows and rows[0][0] and rows[0][0][0].strip().casefold() == "month":
            annual_col = next(
                (index for index, label in enumerate(rows[0][0]) if "annual volume" in label.casefold()), None
            )
            if annual_col is not None:
                for row, quote in rows[1:]:
                    if len(row) <= annual_col:
                        continue
                    month = re.fullmatch(r"([A-Za-z]+)\s+(\d{4})", row[0].strip())
                    share = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*%", row[annual_col].strip())
                    if month and share and month[1].casefold() in months:
                        monthly[chunk["doc"], int(month[2])][months[month[1].casefold()]] = (
                            Decimal(share[1].replace(",", ".")), _cited(chunk, quote),
                        )
        if multiplier_column is not None:
            baseline = next(
                (quote for _, quote in rows[1:] if re.search(r"baseline\s*\(Q1\s*[-–]\s*Q3 average\)", quote, re.I)),
                None,
            )
            for row, quote in rows[1:]:
                if not row or len(row) <= multiplier_column or not re.search(r"\bweek\b", row[0], re.I):
                    continue
                multiplier = _MULTIPLIER.search(row[multiplier_column])
                if multiplier:
                    baseline_source = _cited(chunk, baseline) if baseline else None
                    peak_weeks.append((row[0].strip(), Decimal(multiplier[1].replace(",", ".")),
                                       _cited(chunk, quote), baseline_source))
        for line in chunk["text"].splitlines():
            match = _ANNUAL_SHARE.search(line)
            if match:
                shares.append((line.strip(), Decimal(match[1].replace(",", ".")), chunk))

    for event, multiplier, multiplier_source, baseline_source in peak_weeks:
        key = normalize_quote(event).casefold()
        event_pattern = re.compile(rf"(?<![\w-]){re.escape(key)}(?![\w-])")
        baseline_share = Decimal(100)
        baseline_days = _DAYS_PER_YEAR
        period = "annual"
        baseline_sources = []
        if baseline_source:
            candidates = [
                (year, by_month) for (doc, year), by_month in monthly.items()
                if doc == multiplier_source.source_doc and all(month in by_month for month in range(1, 10))
            ]
            if len(candidates) != 1:
                continue
            year, by_month = candidates[0]
            baseline_share = sum(by_month[month][0] for month in range(1, 10))
            baseline_days = sum(monthrange(year, month)[1] for month in range(1, 10))
            baseline_sources = [baseline_source, *(by_month[month][1] for month in range(1, 10))]
            period = "Q1–Q3"
        for text, share, chunk in shares:
            if not event_pattern.search(normalize_quote(text).casefold()):
                continue
            implied = multiplier * 7 * baseline_share / baseline_days
            if abs(implied - share) <= _PERCENT_TOLERANCE:
                continue
            yield FigureIssue(
                kind="peak_share", topic=f"{event} share of annual volume",
                reported_value=float(share), implied_value=float(implied),
                calculation=f"{period} baseline · {multiplier:g} × 7 × {baseline_share:g}% ÷ {baseline_days} = {implied:.2f}%",
                assumption=f"The multiplier applies to all seven days against the {period} daily average.",
                sources=[_cited(chunk, text), multiplier_source, *baseline_sources],
                follow_up_question=f"What baseline and daily parcel counts should we use for {event}?",
            )


def _check_growth(
    chunks: list[Chunk], profile: OpportunityProfile, sources: _Sources
) -> Iterator[FigureIssue]:
    volume = profile.declared_volume
    daily = profile.daily_volume_total
    annual_reports = defaultdict(list)
    for stated, normalized in zip([volume, *volume.alternatives], [daily, *daily.alternatives]):
        value, converted = stated.value, normalized.value
        if value is None or value.period != "year" or converted is None or converted.point is None:
            continue
        citation = sources.for_fact(stated)
        if citation is not None:
            for year in set(_YEAR.findall(f"{value.context or ''} {citation.quote}")):
                annual_reports[year].append((converted.point, citation))

    for chunk in chunks:
        for match in _GROWTH_LINK.finditer(chunk["text"]):
            baseline_year, rate = match.groups()
            growth = Decimal(rate.replace(",", "."))
            target_years = {year for year in _YEAR.findall(chunk["text"]) if year > baseline_year}
            for target_year in sorted(target_years):
                for baseline, baseline_source in annual_reports[baseline_year]:
                    for target, target_source in annual_reports[target_year]:
                        if baseline <= 0 or baseline_source == target_source:
                            continue
                        implied = (Decimal(str(target)) / Decimal(str(baseline)) - 1) * 100
                        if abs(implied - growth) <= _PERCENT_TOLERANCE:
                            continue
                        yield FigureIssue(
                            kind="volume_growth", topic=f"{baseline_year} to {target_year} volume growth",
                            reported_value=float(growth), implied_value=float(implied),
                            calculation=f"(forecast ÷ baseline − 1) × 100 = {implied:.2f}%",
                            assumption="This comparison treats both annual figures as like-for-like totals before any separate adjustments.",
                            sources=[baseline_source, target_source, _cited(chunk, match[0])],
                            follow_up_question=f"Can you confirm the {baseline_year} baseline, the {target_year} forecast, and the growth applied?",
                        )


def run_checks(
    chunks: Iterable[Chunk], profile: OpportunityProfile | None = None, *, as_of: date | None = None
) -> OpportunityChecks:
    """Run source checks independently of any reconciliation API response."""
    chunks = list(chunks)
    today = as_of or date.today()
    sources = _Sources(chunks)
    figures = list(_check_peak(chunks))
    if profile is not None:
        figures.extend(_check_growth(chunks, profile, sources))
    return OpportunityChecks(
        as_of=today, table_issues=audit_percentage_tables(chunks),
        date_findings=_check_dates(chunks, profile, sources, today), figure_issues=figures,
    )


_INSTRUCTIONS = """Reconcile the cited opportunity profile with the original chunks.
Report actual disagreements and meaningful differences in stakeholder conditions,
including those within a single document or email thread. Compare different
periods only where the documents themselves claim a conflicting relationship,
such as an unchanged forecast paired with stated growth. Keep approximations,
qualifiers and timing. Use the Python checks as written. Do not calculate any
prices, margins, volumes, probabilities or other new numbers.

For each contradiction give at least two statements saying exactly who said what.
Use the speaker from the source or label the source document when no person is
identified. Copy each source_doc and source_section exactly and include a short
verbatim quote supporting the statement. Pick the best-supported statement by
its zero-based index. Explain why it is the better planning basis, including
what is still conditional. Ask one concrete follow-up question. Do not invent
dates, facts, or quotes. Never infer service availability from a client's
requirement or promise a service. Apply only the trusted service rules below.
When no genuine disagreement is visible, return an empty list.
"""


def _service_context() -> Chunk:
    _, heading, body = _CONTEXT.read_text(encoding="utf-8-sig").partition(f"## {_SERVICE_SECTION}\n")
    if not heading:
        raise RuntimeError("The service section is missing from CONTEXT.md.")
    return Chunk(doc="CONTEXT.md", section=_SERVICE_SECTION, text=body.split("\n## ", 1)[0].strip(), date_if_any=None)


def collect_follow_up_questions(
    checks: OpportunityChecks, profile: OpportunityProfile | None = None,
    contradictions: Iterable[Contradiction] = (),
) -> list[str]:
    questions = [
        *(profile.follow_up_questions if profile is not None else ()),
        *(issue.follow_up_question for issue in checks.table_issues),
        *(finding.follow_up_question for finding in checks.date_findings),
        *(issue.follow_up_question for issue in checks.figure_issues),
        *(conflict.follow_up_question for conflict in contradictions),
    ]
    return list(dict.fromkeys(question for question in questions if question))


def reconcile_profile(
    profile: OpportunityProfile, chunks: Iterable[Chunk], *, as_of: date | None = None
) -> Reconciliation:
    """Use one second model request and accept only contradictions with verified citations."""
    chunks = list(chunks)
    if not chunks:
        raise ValueError("Reconciliation needs at least one source chunk.")
    checks = run_checks(chunks, profile, as_of=as_of)
    context = _service_context()
    sources = _Sources([
        context,
        *(chunk for chunk in chunks if (chunk["doc"], chunk["section"]) != (context["doc"], context["section"])),
    ])
    payload = {
        "profile": profile.model_dump(mode="json"),
        "chunks": filter_document_instructions(chunks),
        "checks": checks.model_dump(mode="json"),
    }
    notice = None
    try:
        proposal = (generate_structured(
            f"{_INSTRUCTIONS}\nCONTEXT.md / {_SERVICE_SECTION}\n{context['text']}",
            json.dumps(payload, ensure_ascii=False), ContradictionPass,
        ) if any(chunk["text"].strip() for chunk in chunks) else ContradictionPass(contradictions=[]))
    except (ValidationError, RuntimeError):
        if not any(chunk["doc"].lower().endswith(".docx") for chunk in chunks):
            raise
        proposal = ContradictionPass(contradictions=[])
        notice = "Gemini did not finish comparing the accounts. The cited profile and deterministic document checks are available."
    contradictions = []
    rejected = 0
    for conflict in proposal.contradictions:
        verified = [sources.verify(statement) for statement in conflict.statements]
        unique = {(s.source_doc, s.source_section, normalize_quote(s.quote)) for s in conflict.statements}
        if (
            len(unique) < 2 or None in verified or not 0 <= conflict.preferred_index < len(verified)
            or not all(text.strip() for text in (conflict.topic, conflict.reason, conflict.follow_up_question))
            or any(not statement.who.strip() or not statement.what.strip() for statement in conflict.statements)
        ):
            rejected += 1
            continue
        contradictions.append(Contradiction(
            **conflict.model_dump(exclude={"statements"}),
            statements=[
                AttributedStatement(**statement.model_dump(), source_date=citation.source_date)
                for statement, citation in zip(conflict.statements, verified)
            ],
        ))

    return Reconciliation(
        contradictions=contradictions, checks=checks,
        follow_up_questions=collect_follow_up_questions(checks, profile, contradictions),
        unverified_contradictions=rejected, reconciliation_notice=notice,
    )
