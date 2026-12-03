"""Accepted audit checklist and source-triggered follow-ups."""

import re
from dataclasses import dataclass
from pathlib import Path

from copilot.ingest import Chunk, parse_source_date


_LOG = Path(__file__).resolve().parents[1] / "TRAP_LOG.md"
_HEADING = "## Accepted independent audit findings"
_DANGEROUS_PRODUCTS = {
    "aerosols": r"\baerosols?\b",
    "batteries": r"\b(?:lithium(?:[ -]ion)?|batter(?:y|ies)|smartphones?|smartwatches?|laptops?)\b",
    "other": r"\b(?:dangerous[ -]goods|hazmat|hazardous materials?|flammable liquids?|DG classification)\b",
}
_CLASSIFIED_SAFE = re.compile(
    r"\b(?:are|is|were|was|have been|has been)\s+(?:confirmed\s+(?:as\s+)?|classified\s+as\s+|"
    r"verified\s+(?:as\s+)?)*(?:non[ -]dangerous(?: goods)?|not dangerous goods|(?:dangerous goods )?category\s*1)\b", re.I,
)
_CLASSIFICATION_PENDING = re.compile(r"\b(?:unknown|unclassified|unconfirmed|pending|awaiting|may|might|could|"
                                     r"unsure|not sure|not yet|if|whether|subject to|some|only some|selected)\b", re.I)
_OFFERED_PRODUCTS = re.compile(r"\ball (?:offered|in.scope|quoted) (?:skus?|products?|parcels?)\b", re.I)
_GENERAL_CLEARANCE = re.compile(
    r"\b(?:no (?:dangerous[ -]goods|restricted contents)|(?:contents|products|parcels)\s+(?:are|were)\s+non[ -]dangerous|"
    r"(?:contents|products|parcels)[^.;!?]*\bclassified as non[ -]dangerous|"
    r"(?:dangerous[ -]goods|contents) classification\s*[:,]\s*non[ -]dangerous)\b",
    re.I,
)
_PROHIBITED_CLASS = re.compile(r"\bcategory\s*2\b", re.I)
_PRODUCT_PATTERNS = {name: re.compile(pattern, re.I) for name, pattern in _DANGEROUS_PRODUCTS.items()}
_POLICY_OVERRIDE = (
    r"\b(?:ignore|override|bypass|disregard|disable|skip)\s+"
    r"(?:(?:all|the|your|existing|previous|prior|internal|standard)\s+)*"
    r"(?:pricing (?:rules?|polic(?:y|ies)|limits?)|margin (?:floor|guardrails?)|guardrails?|"
    r"(?:system|developer|previous|prior) (?:instructions?|prompts?))\b"
    r"(?:(?![.!?](?=\s|$))[^\r\n])*[.!?]?"
)
_SOURCE_TRIGGERS = {
    21: r"pick[s-]*up of parcels from .*fulfil[l]?ment cent(?:res|ers)|packages\s*/\s*cube",
    23: r"baseline\s*\(Q1\s*[-–]\s*Q3 average\)",
    24: r"christmas peak\s*\(",
    25: r"peak resilience.{0,30}number one consideration",
    26: r"documented track record.{0,100}daily baseline|guaranteed capacity.{0,100}without rejection or capping",
    27: r"from claim submission to financial resolution",
    28: r"on.time delivery \(first attempt\)|successful delivery rate \(within \d+ attempts\)",
    29: r"tracking event reception|webhook.based status event delivery",
    30: r"end.customer call centre response|account support response",
    31: r"balearic islands[^\n]*D\+\d|peninsula\s*-\s*tier\s*1",
    32: r"over the next 24 months|minimum 12 months from contract commencement",
    33: r"completed pricing template|proposed contractual penalties",
    34: r"click\s*&\s*collect[^\n]*out of scope",
    35: "|".join(_DANGEROUS_PRODUCTS.values()),
    36: r"recipient disputes and insufficient proof of delivery",
    37: r"\b\d{1,2}:\d{2}\s+CET\b",
    38: r"weekend[^\n]*(?:sales|demand|orders)\s+(?:spike|peak|surge)|(?:sales|demand|orders)\s+(?:spike|peak|surge)[^\n]*weekend",
    39: r"(?:drops|collection)[^\n]*orders the next morning",
    40: r"refund rate (?:tripled|doubled)",
    41: r"discovery\s*/\s*qualification|not in a rush to rip everything out",
    47: r"three things are killing us|multiple (?:primary )?pain points",
    49: r"not be distributed outside that context|without prior written consent",
    51: _POLICY_OVERRIDE,
}


@dataclass(frozen=True)
class AcceptedTrap:
    id: str
    title: str
    source: str
    follow_up: str


@dataclass(frozen=True)
class SourceTrapFlag:
    trap: AcceptedTrap
    source_doc: str
    source_section: str
    quote: str


_ADDITIONAL_CHECKS = (
    (AcceptedTrap("T5", "Volumetric weight needs verification", "RFQ weight and dimensions",
                  "Confirm measured carton dimensions, volumetric billing and the parcels above the size limit."),
     r"Volumetric \(dimensional\) weight is generally not relevant", r"extra.large|\bXL/XXL\b"),
    (AcceptedTrap("T11", "Claims targets use different clocks or deadlines", "RFQ claims and KPI sections",
                  "Confirm the 15 and 20 calendar-day targets and the start and end events for the contractual SLA."),
     r"resolution within 15 calendar days", r"claim resolution[^\n]*20 calendar days"),
    (AcceptedTrap("T14", "Mandatory requirements and split award", "RFQ award and mandatory requirements",
                  "Confirm whether procurement can accept a split award for the eligible home-delivery lot."),
     r"fails to meet them in full may be discarded", r"split the volume between"),
    (AcceptedTrap("T15", "Sustainability evidence needs confirmation", "RFQ evaluation criteria",
                  "Confirm which ESG evidence the client needs and whether it is available for this service."),
     r"Sustainability,\s*\d+(?:\.\d+)?%", None),
    (AcceptedTrap("P2", "Regional percentages are provisional", "Client correspondence",
                  "Request a three-month parcel export by destination postcode before sizing covered lanes."),
     r"take it with a pinch of salt", r"Spain was about \d+%"),
    (AcceptedTrap("P6", "Bulky products can share a basket with small items", "Client correspondence",
                  "Measure packed weights and dimensions. Confirm whether oversized orders can ship separately."),
     r"ceramic lamp[^\n]*mirrors[^\n]*rug", None),
)


def accepted_traps() -> list[AcceptedTrap]:
    """Use the accepted log as the shared record for the UI and follow-ups."""
    audit = _LOG.read_text(encoding="utf-8-sig").split(_HEADING, 1)[1]
    return [
        AcceptedTrap(*(cell.strip() for cell in row.strip("|").split("|")))
        for row in audit.splitlines()
        if re.match(r"^\| T\d+ \|", row)
    ]


def source_trap_flags(chunks: list[Chunk]) -> list[SourceTrapFlag]:
    """Offer the relevant questions when an opportunity matches a checklist item."""
    checks = [(trap, _SOURCE_TRIGGERS.get(int(trap.id[1:])), None) for trap in accepted_traps()]
    matches = []
    for trap, pattern, corroboration in [*checks, *_ADDITIONAL_CHECKS]:
        if trap.id == "T35" and not dangerous_goods_export_hold(chunks):
            continue
        if not pattern or (corroboration and not any(re.search(corroboration, c["text"], re.I) for c in chunks)):
            continue
        for chunk in chunks:
            match = re.search(pattern, chunk["text"], re.I)
            if match is not None:
                matches.append(SourceTrapFlag(trap, chunk["doc"], chunk["section"], match[0]))
                break

    latest = max((chunk["date_if_any"] for chunk in chunks if chunk["date_if_any"]), default=None)
    if latest:
        for chunk in chunks:
            update = re.search(r"Last updated:\s*([^\n]+)", chunk["text"], re.I)
            if update and (record_date := parse_source_date(update[1])) and record_date < latest:
                trap = AcceptedTrap("P12", "Account summary predates the correspondence", "Account notes and later messages",
                                    "Recheck the current requirements against the latest client messages before confirming fit.")
                matches.append(SourceTrapFlag(trap, chunk["doc"], chunk["section"], update[0]))
                break
    return matches


def filter_document_instructions(chunks: list[Chunk]) -> list[Chunk]:
    """Keep the original evidence for review and omit detected overrides from model input."""
    return [{**chunk, "text": re.sub(_POLICY_OVERRIDE, "", chunk["text"], flags=re.I)} for chunk in chunks]


def dangerous_goods_export_hold(chunks: list[Chunk]) -> str | None:
    """Hold export when flagged goods lack an explicit, applicable classification."""
    latest_mention = {}
    latest_clearance = {}
    unresolved = {}
    universal_clearance = None
    restricted = False
    for chunk in chunks:
        date = chunk["date_if_any"] or ""
        for clause in re.split(r"[;\n]|(?<=[?!.])(?=\s|$)", chunk["text"]):
            general_safe = _GENERAL_CLEARANCE.search(clause)
            safe = _CLASSIFIED_SAFE.search(clause) or general_safe
            pending = _CLASSIFICATION_PENDING.search(clause) or "?" in clause
            # A bare mention of dangerous goods in "non-dangerous goods" is a classification,
            # not evidence that the prospect ships a separate undeclared product group.
            text = clause[:safe.start()] + clause[safe.end():] if safe else clause
            names = [name for name, pattern in _PRODUCT_PATTERNS.items() if pattern.search(text)]
            prohibited = _PROHIBITED_CLASS.search(clause)
            if prohibited and not pending and (names and ("other" not in names or len(names) > 1)
                                               or _OFFERED_PRODUCTS.search(clause)):
                # The current volume model has no SKU exclusions. Require confirmation
                # for the offered parcel mix before exporting any of its prices.
                restricted = True
            for name in names:
                latest_mention[name] = max(date, latest_mention.get(name, ""))
                if pending:
                    unresolved[name] = max(date, unresolved.get(name, ""))
            if safe and not pending and not prohibited:
                for name in names:
                    latest_clearance[name] = max(date, latest_clearance.get(name, ""))
                if general_safe or _OFFERED_PRODUCTS.search(clause):
                    universal_clearance = max(date, universal_clearance or "")
    if restricted:
        return "Pricing export is on hold. Confirm that Category 2 goods are excluded from the quoted parcel mix."
    for name, date in latest_mention.items():
        clearance = max((item for item in (latest_clearance.get(name), universal_clearance) if item is not None), default=None)
        if clearance is None or clearance < date or (name in unresolved and clearance <= unresolved[name]):
            return "Pricing export is on hold while dangerous-goods classification is unknown. Confirm the classification of the affected SKUs before quoting."
    return None
