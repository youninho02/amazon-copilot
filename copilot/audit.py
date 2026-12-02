"""Accepted audit checklist and source-triggered follow-ups."""

import re
from dataclasses import dataclass
from pathlib import Path

from copilot.ingest import Chunk, parse_source_date


_LOG = Path(__file__).resolve().parents[1] / "TRAP_LOG.md"
_HEADING = "## Accepted independent audit findings"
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
    35: r"smartphones.{0,80}(?:mobile accessories|laptops)|dangerous goods category 2|\baerosols?\b",
    36: r"recipient disputes and insufficient proof of delivery",
    37: r"\b\d{1,2}:\d{2}\s+CET\b",
    38: r"weekend[^\n]*(?:sales|demand|orders)\s+(?:spike|peak|surge)|(?:sales|demand|orders)\s+(?:spike|peak|surge)[^\n]*weekend",
    39: r"(?:drops|collection)[^\n]*orders the next morning",
    40: r"refund rate (?:tripled|doubled)",
    41: r"discovery\s*/\s*qualification|not in a rush to rip everything out",
    47: r"three things are killing us|multiple (?:primary )?pain points",
    49: r"not be distributed outside that context|without prior written consent",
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
