"""Presentation formats for commercial values. Keep model inputs numeric."""

import re
from decimal import Decimal, ROUND_HALF_UP

from pydantic import BaseModel

from copilot.extract import DailyVolume


def percent(value):
    return percent_points(Decimal(str(value)) * 100)


def percent_points(value):
    return f"{Decimal(str(value)).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP):.1f}%"


def whole(value):
    return f"{Decimal(str(value)).quantize(Decimal('1'), rounding=ROUND_HALF_UP):,.0f}"


def score_text(value):
    return f"{whole(value)}/100"


def euro_price(value):
    return f"€{Decimal(str(value)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):,.2f}"


def euro_total(value):
    return f"€{whole(value)}"


def range_text(bounds, render, *, suffix="", missing="Pending"):
    if bounds is None:
        return missing
    low, high = (render(bounds[key]) for key in ("low", "high"))
    return (low if low == high else f"{low}–{high}") + suffix


def volume(value):
    return f"{whole(value)} parcels/day"


ESTIMATE_LABEL = "Estimate (to be confirmed)"
MOST_LIKELY_HELP = "The single set of inputs used for planning. The range shows what could change."
PRICE_BAND_HELP = "The daily parcel volume group used to look up delivery costs."
PARCELS_HELP = "Parcels within the delivery area, size, weight and service we can offer."
PROFIT_HELP = "Money left after the costs of providing the delivery service."

_PLAIN_WORDS = {
    "serviceable parcels/day": "parcels we can deliver per day",
    "serviceable volume": "parcels we can deliver",
    "serviceable annual revenue": "annual revenue on parcels we can deliver",
    "serviceable parcels": "parcels we can deliver",
    "serviceable": "eligible for delivery",
    "indicative": "estimate (to be confirmed)",
    "modeled": "estimated",
    "modelled": "estimated",
    "modeling": "estimating",
    "modelling": "estimating",
    "sensitivity": "range",
    "base-case": "most likely",
    "base case": "most likely estimate",
    "base points": "most likely points",
    "base score": "most likely score",
    "contribution margin": "profit after costs as a share of revenue",
    "contribution": "profit after costs",
    "guardrails": "pricing rules",
    "guardrail": "pricing rule",
    "wrong-tier": "wrong volume band",
    "tiers": "volume bands",
    "tier": "volume band",
    "blockers": "reasons to stop",
    "blocker": "reason to stop",
    "extraction": "reading the files",
    "extracted": "read from the files",
    "reconciliation": "comparison of sources",
    "reconcile": "check for disagreements",
    "fallback": "backup summary",
    "log-odds span": "effect on the win calculation",
    "log-odds": "odds calculation",
    "geographic fit": "share in our delivery area",
    "incumbent": "current carrier",
    "primary pain": "main delivery problem",
    "peak multiplier": "parcel volumes on the busiest days",
    "peak capacity evidence": "unconfirmed capacity on the busiest days",
    "conflicting stakeholders": "decision-makers disagree on what to offer",
    "peak collapse": "delivery problems at peak times",
    "b2c home delivery": "home delivery to consumers",
    "b2b requirement": "business delivery requirement",
    "bundled award": "contract covering every group",
    "b2b": "business-to-business",
    "b2c": "consumer",
    "pudo": "pickup points",
}
_PLAIN = re.compile(
    r"\b(?:" + "|".join(re.escape(term) for term in sorted(_PLAIN_WORDS, key=len, reverse=True)) + r")\b",
    re.I,
)


def plain(text):
    """Translate presentation terms without editing the underlying facts or quotations."""
    def replace(match):
        source = match[0]
        label = _PLAIN_WORDS[source.lower()]
        return label[0].upper() + label[1:] if source[0].isupper() and not source.isupper() else label

    return _PLAIN.sub(replace, prose(text))


_PERCENT_RANGE = re.compile(r"(?<![\w.])(\d+(?:[.,]\d+)?)(\s*[–—-]\s*|\s+to\s+)(\d+(?:[.,]\d+)?)\s*(?:%|per cent\b|percent\b)", re.I)
_PERCENT = re.compile(r"(?<![\w.])([+-]?\d+(?:[.,]\d+)?)\s*(?:%|per cent\b|percent\b)", re.I)
_EURO = re.compile(r"(?:€|\bEUR\s+)(\d+(?:,\d{3})*(?:\.\d+)?)([kKmM](?!\w))?")
_SCORE = re.compile(r"(?<![\d.])(?:(\d+(?:\.\d+)?)\s*[–-]\s*)?(\d+(?:\.\d+)?)\s*(?:/\s*100|out of 100)\b")
_QUANTITY = r"\d+(?:,\d{3})*(?:\.\d+)?(?:e[+-]?\d+)?"
_PARCEL_COUNT = re.compile(
    rf"(?<![\w.,])({_QUANTITY})(?:\s*(–|-|to)\s*({_QUANTITY}))?\s+"
    r"(?:(thousand|million|billion)\s+)?((?:(?:eligible|serviceable|declared|return)\s+)?)"
    r"parcels(?:/|\s+(?:per|a|each)\s+)(day|week|month|year)\b",
    re.I,
)
_VOLUME_SCALE = {"thousand": 1_000, "million": 1_000_000, "billion": 1_000_000_000}


def prose(text):
    """Normalize explicit units in generated prose. Source quotations bypass this step."""
    def amount(match):
        value = Decimal(match[1].replace(",", ""))
        unit = (match[2] or "").casefold()
        if unit == "m":
            return f"€{value:,.2f}M"
        if unit == "k":
            return euro_total(value * 1_000)
        unit_price = re.match(r"\s*(?:per parcel\b|/parcel\b)", match.string[match.end():], re.I)
        return euro_price(value) if unit_price or ("." in match[1] and value < 1_000) else euro_total(value)

    def score(match):
        return (whole(Decimal(match[1])) + "–" if match[1] else "") + score_text(Decimal(match[2]))

    def parcel_count(match):
        scale = _VOLUME_SCALE.get((match[4] or "").lower(), 1)
        amounts = [whole(Decimal(value.replace(",", "")) * scale) for value in (match[1], match[3]) if value]
        return f"{'–'.join(amounts)} {match[5]}parcels/{match[6].lower()}"

    text = _PERCENT_RANGE.sub(lambda m: f"{m[1]}%{m[2]}{m[3]}%", text)
    text = _PERCENT.sub(lambda m: percent_points(Decimal(m[1].replace(",", "."))), text)
    text = _EURO.sub(amount, text)
    text = re.sub(r"(?<=\d)/day\b", " parcels/day", text)
    text = _PARCEL_COUNT.sub(parcel_count, text)
    return _SCORE.sub(score, text)


_PERCENT_FIELDS = {"b2b_share", "returns_share", "price_vs_incumbent_pct", "share_pct", "total_pct", "expected_pct"}


def profile_value(value, field=None):
    if value is None:
        return "—"
    if field in _PERCENT_FIELDS and isinstance(value, (int, float)):
        return percent_points(value)
    if field == "daily_volume_total" and isinstance(value, (int, float)):
        return volume(value)
    if field == "daily_volume_total" and isinstance(value, dict):
        return range_text(value, whole, suffix=" parcels/day")
    if isinstance(value, DailyVolume):
        amounts = [whole(value.point)] if value.point is not None else []
        if value.low is not None and value.high is not None:
            amounts.append(range_text({"low": value.low, "high": value.high}, whole))
        elif value.low is not None:
            amounts.append(f"at least {whole(value.low)}")
        elif value.high is not None:
            amounts.append(f"up to {whole(value.high)}")
        return f"{' · '.join(amounts)} parcels/day · {prose(value.conversion)}"
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json", exclude_none=True)
    if isinstance(value, dict):
        return " · ".join(f"{key.replace('_', ' ')}: {profile_value(item, key)}" for key, item in value.items())
    if isinstance(value, list):
        return " | ".join(profile_value(item) for item in value)
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, (int, float)):
        return f"{value:,}" if isinstance(value, int) else f"{value:,.2f}".rstrip("0").rstrip(".")
    return prose(str(value))
