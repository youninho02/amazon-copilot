"""Service rules from CONTEXT.md and deterministic opportunity sizing."""
import math
import re
import unicodedata
from collections import defaultdict

from copilot.assumptions import is_bd_assumption
from copilot.audit import filter_document_instructions
from copilot.extract import normalize_quote


SERVICEABLE_REGIONS = {"ES_PENINSULA", "ES_BALEARIC"}
MAX_KG = 15
MAX_DIMENSIONS_CM = (80, 80, 60)
OUT_OF_SCOPE = {"international or non-covered geography (PT, FR, IT, Canary, Ceuta, Melilla, Madeira, Azores)",
                "PUDO / lockers", "client returns", "B2B palletised", "over 15 kg", "over 80x80x60 cm", "dangerous goods category 2"}

def serviceable(daily_total, geo_split, over_15kg=0.0, over_dims=0.0, overlap="unknown", b2b_share=0.0):
    """Returns low/high serviceable daily volume. Heavy and oversized shares may overlap,
    so 'high' assumes full overlap and 'low' assumes none. Never add shares blindly."""
    geo = sum(v for k, v in geo_split.items() if k in SERVICEABLE_REGIONS)
    size_hi = 1 - max(over_15kg, over_dims)
    size_lo = 1 - min(1, over_15kg + over_dims) if overlap == "unknown" else size_hi
    b2b = 1 - b2b_share
    return {"geo_fit": round(geo, 4), "low": round(daily_total * geo * size_lo * b2b), "high": round(daily_total * geo * size_hi * b2b)}

def gaps(profile):
    g = []
    if profile.get("geo_fit", 1) < 1: g.append(("Geography outside coverage", "HIGH" if profile["geo_fit"] < 0.8 else "MEDIUM"))
    if profile.get("needs_returns"): g.append(("Returns not offered", "HIGH"))
    if profile.get("needs_pudo"): g.append(("PUDO not offered (home delivery only, up to 5 attempts)", "MEDIUM"))
    if profile.get("needs_b2b"): g.append(("B2B / palletised not offered", "MEDIUM"))
    if profile.get("oversized_share", 0) > 0: g.append(("Parcels over 15 kg or 80x80x60 cm excluded", "MEDIUM"))
    return g


_NUMBER = r"\d+(?:[.,]\d+)?"
_LIMITS = r"[-‐‑–—]|\bto\b"
_BAND = re.compile(rf"({_NUMBER})\s*(kg|g)?\s*(?:{_LIMITS})\s*({_NUMBER})\s*(kg|g)?\b", re.I)
_UP_TO = re.compile(rf"(?:up\s*to|under|less than|≤|<)\s*({_NUMBER})\s*(kg|g)?\b", re.I)
_OVER = re.compile(rf"(?:over|above|more than|>)\s*({_NUMBER})\s*(kg|g)?\b", re.I)
_DIMENSIONS = re.compile(rf"({_NUMBER})\s*[x×]\s*({_NUMBER})\s*[x×]\s*({_NUMBER})\s*(mm|cm|m)?\b", re.I)
_LINKED_CARTONS = re.compile(
    rf"\b(?:the\s+)?(?P<band>{_BAND.pattern})\s+parcels?\s+are\s+[^.!?\n,]+,\s+packed in\s+"
    rf"(?P<linked>{_DIMENSIONS.pattern})\s+(?:boxes|cartons|packages)\.\s+"
    rf"(?:everything else|all (?:other|remaining) parcels)\s+(?:ships?|ship out)\s+in\s+"
    rf"(?:our |the )?(?:standard )?(?P<remainder>{_DIMENSIONS.pattern})\s+(?:box|carton|package)s?\.",
    re.I,
)
_RETURN_IN_TOTAL = re.compile(r"\bof (?:all|the total|total|declared) (?:volume|parcels|shipments)\b", re.I)
_FORWARD = re.compile(r"\b(?:of forward (?:shipments|parcels|volume)|forward shipments|outbound parcels|forward volume)\b", re.I)
_SPAIN_TOTAL = re.compile(r"(?:Spain|España|ES)(?:\s*\(.*\))?", re.I)
_APPAREL_MIX = re.compile(rf"\b({_NUMBER})\s*%\s*(?:of[^.!?]*?\s+)?apparel and accessories\b.*?\bmost\b[^.!?]*?\bunder 2\s*kg\b", re.I)
_DOMESTIC_POSTCODE_HOLDBACK = .02


def _number(text):
    return float(text.replace(",", "."))


def weight_band(label):
    """Return a finite or open-ended weight interval in kg, or None."""
    if match := _BAND.search(label):
        low_scale = .001 if (match[2] or match[4] or "").lower() == "g" else 1
        high_scale = .001 if (match[4] or match[2] or "").lower() == "g" else 1
        low, high = _number(match[1]) * low_scale, _number(match[3]) * high_scale
        return (low, high) if low < high else None
    for pattern, lower_bound in ((_UP_TO, False), (_OVER, True)):
        if match := pattern.search(label):
            number = _number(match[1]) * (.001 if match[2] and match[2].lower() == "g" else 1)
            return (number, None) if lower_bound else ((0.0, number) if number > 0 else None)
    if match := re.search(rf"({_NUMBER})\s*(kg|g)\s*\+$", label, re.I):
        return _number(match[1]) * (.001 if match[2].lower() == "g" else 1), None
    return None


def weight_bands_in_text(text):
    """Find explicit finite kg/g bands and preserve their labels."""
    for match in _BAND.finditer(text):
        if (match[2] or match[4]) and (bounds := weight_band(match[0])):
            yield match[0], *bounds


def _oversize_carton(match):
    scale = {"mm": .1, "cm": 1, "m": 100}[(match[4] or "cm").casefold()]
    measured = sorted((_number(match[i]) * scale for i in (1, 2, 3)), reverse=True)
    return any(length > limit for length, limit in zip(measured, MAX_DIMENSIONS_CM))


def _linked_carton_mix(chunks, weights, heavy):
    """Derive a complete carton mix only when the source explicitly describes both cohorts."""
    matches = [
        (chunk, match)
        for chunk in filter_document_instructions(chunks)
        for match in _LINKED_CARTONS.finditer(chunk["text"])
    ]
    if len(matches) != 1:
        return None
    chunk, match = matches[0]
    band = weight_band(match["band"])
    group = [fact for fact in weights if weight_band(fact.value.label) == band
             and (fact.source_doc, fact.source_section) == (chunk["doc"], chunk["section"])]
    linked, remainder = (_DIMENSIONS.fullmatch(match[name]) for name in ("linked", "remainder"))
    if len(group) != 1 or not band or not linked[4] or not remainder[4]:
        return None
    share = group[0].value.share_pct / 100
    heavy_in_group = share if band[0] >= MAX_KG else 0
    linked_oversize = _oversize_carton(linked)
    remainder_oversize = _oversize_carton(remainder)
    oversized = linked_oversize * share + remainder_oversize * (1 - share)
    overlap = linked_oversize * heavy_in_group + remainder_oversize * (heavy - heavy_in_group)
    citation = {"field": "Parcel dimensions", "document": chunk["doc"],
                "section": chunk["section"], "quote": match[0]}
    return oversized, overlap, citation


def _region(label):
    key = unicodedata.normalize("NFKD", label).encode("ascii", "ignore").decode().casefold()
    key = re.sub(r"[_/.,-]+", " ", key)
    outside = re.search(
        r"\b(?:portugal|pt|france|french|fr|italy|italia|it|canar\w*|ceuta|melilla|madeira|azores|"
        r"international|internacional|rest of (?:europe|world)|non spain|outside spain|germany|"
        r"ireland|netherlands|belgium|austria|switzerland|andorra|morocco|united kingdom|uk|"
        r"united states|usa|european union|europe|eu|worldwide)\b", key
    )
    mainland = re.search(r"\b(?:peninsul\w*|mainland)\b", key)
    islands = re.search(r"\b(?:balear\w*|mallorca|menorca|ibiza|formentera)\b", key)
    spain = re.search(r"\b(?:spain|espana|spanish|es)\b", key)
    if outside:
        if islands or (mainland and spain):
            return "unknown"
        return "outside"
    if islands and mainland:
        return "covered"
    if islands:
        return "ES_BALEARIC"
    if mainland and spain:
        return "ES_PENINSULA"
    return "unknown"


def _has_source(fact):
    return fact.value is not None and fact.status in ("stated", "derived") and (
        fact.source_doc and fact.source_section and fact.quote
    )


def _usable_fact(fact):
    return fact.value is not None and (is_bd_assumption(fact) or _has_source(fact))


def _preferred(facts, reconciliation):
    if reconciliation is None:
        return []
    selected = []
    for conflict in reconciliation.contradictions:
        preferred = conflict.statements[conflict.preferred_index]
        text = normalize_quote(preferred.quote)
        for fact in facts:
            if (fact.source_doc, fact.source_section) == (preferred.source_doc, preferred.source_section):
                quote = normalize_quote(fact.quote)
                if (text in quote or quote in text) and fact not in selected:
                    selected.append(fact)
    return selected


def _reported(field, reconciliation):
    if is_bd_assumption(field):
        return field
    supported = [fact for fact in (field, *field.alternatives) if _has_source(fact)]
    return next(iter(_preferred(supported, reconciliation) or supported), None)


def _mix(facts, reconciliation):
    groups = defaultdict(dict)
    for fact in facts:
        if _usable_fact(fact) and fact.value.share_pct is not None:
            label = fact.value.label.strip().casefold()
            if not re.fullmatch(r"(?:grand\s+|sub\s*)?total(?:\s+(?:volume|parcels|shipments))?", label):
                groups[fact.source_doc, fact.source_section].setdefault(label, fact)
    if not groups:
        return []
    preferred = {(fact.source_doc, fact.source_section) for fact in _preferred(
        [fact for by_label in groups.values() for fact in by_label.values()], reconciliation
    )}
    _, selected = max(
        groups.items(),
        key=lambda item: (item[0] in preferred, abs(sum(fact.value.share_pct for fact in item[1].values()) - 100) < .001,
                          len(item[1])),
    )
    return list(selected.values())


def _range(low, high):
    return {"low": low, "high": high}


def _scaled(volume, low, high):
    if volume is None:
        return None
    return _range(volume["low"] * max(0, low), volume["high"] * max(0, high))


def service_fit_bounds(scope):
    """Share of requested parcel volume that can be served, counting separate returns once."""
    declared, served = scope["declared"], scope["serviceable"]
    if declared is None or served is None or declared["high"] <= 0:
        return None
    returns = scope["separate_returns"] if not scope["returns_in_declared"] else None
    low_total = declared["low"] + (returns["low"] if returns else 0)
    high_total = declared["high"] + (returns["high"] if returns else 0)
    return _range(served["low"] / high_total,
                  min(1, served["high"] / low_total) if low_total > 0 else float(served["high"] > 0))


_REFUSES_SPLIT = re.compile(
    r"\b(?:(?:will not|won['’]t|do not|cannot|can['’]t) accept (?:an? )?"
    r"(?:partial (?:offers?|bids?)|split awards?)|(?:no|rejects?) (?:partial (?:offers?|bids?)|split awards?)|"
    r"(?:partial (?:offers?|bids?)|split awards?) (?:are|is) not (?:accepted|allowed|permitted))\b",
    re.I,
)


def assess_profile(profile, reconciliation=None, *, chunks=()):
    """Size the forward opportunity and retain the evidence and unknowns used."""
    chunks = list(chunks)
    follow_ups, assumptions, sources = [], {}, []

    def cite(field, facts):
        sources.extend({
            "field": field, "document": fact.source_doc, "section": fact.source_section, "quote": fact.quote,
        } for fact in facts)

    def assume(text, question):
        assumptions[text] = question
        follow_ups.append(question)

    daily = _reported(profile.daily_volume_total, reconciliation)
    declared = None
    if daily is not None:
        value = daily.value
        low = value.low if value.low is not None else (value.point if value.high is None else None)
        high = value.high if value.high is not None else (value.point if value.low is None else None)
        if low is not None and high is not None and low <= high:
            declared = _range(low, high)
            cite("Declared parcel volume", [daily])
    if declared is None:
        follow_ups.append("What is the declared baseline parcel count or full range per day?")

    geo = _mix(profile.geo_split, reconciliation)
    by_region = defaultdict(float)
    outside, unresolved = [], []
    for fact in geo:
        label = fact.value.label
        bucket = _region(label)
        by_region[bucket] += fact.value.share_pct / 100
        if bucket == "outside":
            outside.append(label)
        elif bucket == "unknown":
            unresolved.append(label)
    cite("Geography", geo)
    geo_total = sum(by_region.values())
    eligible = by_region["ES_PENINSULA"] + by_region["ES_BALEARIC"] + by_region["covered"]
    if geo_total > 1.00001:
        eligible, geo_hi, balearic_share = 0, 1, None
        follow_ups.append("The reported geography shares exceed 100%. Can you confirm the regional split?")
    else:
        geo_hi = min(1, max(eligible, 1 - by_region["outside"]))
        balearic_share = (
            by_region["ES_BALEARIC"] / eligible
            if eligible and abs(eligible - geo_hi) < .00001 and not by_region["covered"] else None
        )
    if not geo or geo_hi - eligible > .00001 or by_region["covered"]:
        follow_ups.append("Can you split the destinations into mainland Spain, Balearics, and other regions?")

    offered_regions = []
    if eligible and geo_hi > 0:
        if by_region["ES_PENINSULA"] or by_region["covered"]:
            offered_regions.append("Spanish Peninsula")
        if by_region["ES_BALEARIC"] or by_region["covered"]:
            offered_regions.append("Balearic Islands")
    elif geo_hi > 0 and geo_total <= 1.00001 and any(
        fact.value.share_pct > 0 and _SPAIN_TOTAL.fullmatch(fact.value.label.strip())
        for fact in geo if _region(fact.value.label) == "unknown"
    ):
        offered_regions.append("Eligible Spain lanes, subject to destination validation")

    weights = _mix(profile.weight_mix, reconciliation)
    cite("Weight profile", weights)
    weight_total = sum(fact.value.share_pct for fact in weights)
    denominator = max(100, weight_total)
    if weight_total > 100.00001:
        assume(
            f"The cited weight table totals {weight_total:g}%. The estimate scales all shares proportionally.",
            f"The weight table totals {weight_total:g}%. Can you confirm the corrected distribution?",
        )
    weight_bands, priced_mix = [], []
    heavy, weight_unknown = 0, max(0, 1 - weight_total / denominator)
    for fact in weights:
        value = fact.value
        band = weight_band(value.label)
        share = value.share_pct / denominator
        if band is not None:
            weight_bands.append((value.label, *band))
        if band is None:
            weight_unknown += share
        elif band[0] >= MAX_KG:
            heavy += share
        elif band[1] is None or band[1] > MAX_KG:
            weight_unknown += share
        else:
            priced_mix.append((band[0], band[1], share))
    if not weight_bands:
        weight_bands = [
            (fact.value.label, *band) for fact in profile.weight_mix
            if _usable_fact(fact) and (band := weight_band(fact.value.label))
        ]
    if weight_unknown > .00001:
        follow_ups.append("Can you confirm the full parcel weight mix, including the share strictly above 15 kg?")

    dimensions = _mix(profile.dimension_mix, reconciliation)
    dimensions_total = sum(fact.value.share_pct for fact in dimensions) / 100
    oversized, dimension_unknown = 0, max(0, 1 - dimensions_total)
    for fact in dimensions:
        value = fact.value
        size = value.dimensions or value.label
        match = _DIMENSIONS.search(size)
        share = value.share_pct / 100
        if match is None:
            dimension_unknown += share
            continue
        if match[4] is None:
            assume("Dimension values without units are interpreted as centimetres for this sizing exercise.",
                   "Can you confirm the dimension units and measured carton sizes?")
        if _oversize_carton(match):
            oversized += share
            if re.search(r"up to|maximum|typical", size, re.I) or "typical" in (fact.source_section or "").lower():
                assume("A dimension band that can breach the limit is held out pending measured parcel dimensions.",
                       "What share of that dimension band actually exceeds 80 × 80 × 60 cm?")
    if dimensions_total > 1.00001:
        oversized, dimension_unknown = 0, 1
    linked_mix = (_linked_carton_mix(chunks, weights, heavy)
                  if abs(weight_total - 100) < .00001 and weight_unknown < .00001 else None)
    if linked_mix:
        oversized, overlap, citation = linked_mix
        sources.append(citation)
        dimension_unknown = 0
        excluded_min = excluded_max = min(1, heavy + oversized - overlap)
    else:
        cite("Parcel dimensions", dimensions)
        excluded_min = max(heavy, oversized)
        excluded_max = min(1, heavy + oversized + weight_unknown + dimension_unknown)
    if dimension_unknown > .00001:
        follow_ups.append("Can you confirm the share of parcels above 80 × 80 × 60 cm?")
    if not linked_mix and (heavy or weight_unknown) and (oversized or dimension_unknown):
        assume("The size range allows full overlap or no overlap between excess weight and dimensions.",
               "Can you provide the joint weight and dimension distribution to measure their overlap?")

    b2b = _reported(profile.b2b_share, reconciliation)
    b2b_share = b2b.value / 100 if b2b is not None and b2b.value <= 100 else None
    if b2b_share is None:
        follow_ups.append("What share is B2B, and which shipments require palletised or business-address delivery?")
    else:
        cite("B2B share", [b2b])
    if (heavy or weight_unknown or oversized or dimension_unknown or b2b_share) and geo_hi > 0:
        assume("Reported mix shares are applied proportionally across eligible lanes and B2C. Actual distributions can differ.",
               "Can you provide joint destination, weight, dimension, and B2B shares for eligible lanes?")

    returns = _reported(profile.returns_share, reconciliation)
    requirement = _reported(profile.needs_returns, reconciliation)
    returns_share = returns.value / 100 if returns is not None and returns.value <= 100 else None
    returns_in_total = bool(returns_share is not None and _RETURN_IN_TOTAL.search(returns.quote))
    separate_returns = None
    if returns_share is not None:
        cite("Returns share", [returns])
        if returns_in_total or _FORWARD.search(returns.quote):
            separate_returns = _scaled(declared, returns_share, returns_share)
    if not returns_in_total and (
        returns_share is None or not _FORWARD.search(returns.quote)
    ) and not (requirement is not None and requirement.value is False):
        assume("The declared headline is treated as forward volume. Returns remain outside the offered scope.",
               "Does the headline include returns, and what are the returns volume and denominator?")
    if requirement is not None:
        cite("Returns requirement", [requirement])
    pudo = _reported(profile.needs_pudo, reconciliation)
    if pudo is not None:
        cite("PUDO requirement", [pudo])
        if pudo.value:
            follow_ups.append("Will the client accept home delivery without a pickup-point or locker fallback?")

    geography = _scaled(declared, eligible, geo_hi)
    weighted = _scaled(geography, 1 - heavy - weight_unknown, 1 - heavy)
    sized = _scaled(geography, 1 - excluded_max, 1 - excluded_min)
    b2c = _scaled(sized, 0 if b2b_share is None else 1 - b2b_share, 1 if b2b_share is None else 1 - b2b_share)
    forward_factor = 1 - returns_share if returns_in_total else 1
    serviceable_daily = _scaled(b2c, forward_factor, forward_factor)

    def rounded(volume):
        return {key: round(value) for key, value in volume.items()} if volume is not None else None

    duration = _reported(profile.contract_length, reconciliation)
    term = None
    if duration is not None and duration.value.amount is not None and duration.value.unit is not None:
        value = duration.value
        term = {"amount": value.amount, "unit": value.unit,
                "years": value.amount / {"day": 365, "month": 12, "year": 1}[value.unit]}
        cite("Contract term", [duration])

    base_assumptions = {}
    declared_base = round((declared["low"] + declared["high"]) / 2) if declared is not None else None
    if declared is not None and daily.value.point is not None and declared["low"] <= daily.value.point <= declared["high"]:
        declared_base = round(daily.value.point)
    elif declared is not None and declared["low"] != declared["high"]:
        base_assumptions["Use the midpoint of the reported daily volume range."] = "What daily volume should be used for planning?"
    geo_base = (eligible + geo_hi) / 2
    size_base = 1 - (excluded_min + excluded_max) / 2
    b2b_base = 0 if b2b_share is None else b2b_share
    base_mix = priced_mix if weight_unknown < .00001 else []
    base_balearic = balearic_share
    spanish_share = sum(fact.value.share_pct / 100 for fact in geo if _SPAIN_TOTAL.fullmatch(fact.value.label.strip()))
    apparel_evidence = next((
        (chunk, line.strip(), _number(match[1]) / 100) for chunk in chunks for line in chunk["text"].splitlines()
        if (match := _APPAREL_MIX.search(line)) and 50 < _number(match[1]) < 100 and re.search(r"\bhome\b", line, re.I)
    ), None) if spanish_share and geo_total <= 1.00001 else None
    if apparel_evidence:
        chunk, quote, apparel_share = apparel_evidence
        sources.append({"field": "Base-case parcel profile", "document": chunk["doc"],
                        "section": chunk["section"], "quote": quote})
        geo_base = min(geo_hi, eligible + (1 - _DOMESTIC_POSTCODE_HOLDBACK) * spanish_share)
        base_balearic = by_region["ES_BALEARIC"] / geo_base if geo_base else None
        base_assumptions["The Canary share is unknown. Hold back 2% of reported Spain volume for Canary Islands and other unverified postcodes. Treat the remaining unresolved Spain volume as Peninsula for costing."] = "Can you provide the postcode split for Peninsula, Balearics, Canary Islands, Ceuta and Melilla?"
        if not base_mix:
            light = round(apparel_share * 8 / 9, 6)
            mid = round(apparel_share - light, 6)
            home = round(1 - apparel_share, 6)
            base_mix = [(0, 1, light), (1, 2, mid), (2, MAX_KG, home)]
            base_assumptions[f"Use {light:.1%} at 0–1 kg and {mid:.1%} at 1–2 kg as an apparel proxy. Model the remaining {home:.1%} as the heavier home range, 2–15 kg. Parcels over 15 kg are outside the offer."] = "Can you share measured packed weights for apparel and home parcels, including parcels above 15 kg?"
        if not linked_mix:
            size_base = 1 - (min(1, heavy + oversized) + max(heavy, oversized)) / 2
        if weight_unknown or dimension_unknown:
            base_assumptions["Assume modeled parcels with unmeasured dimensions meet the carton limit. Additional overweight or oversized parcels would reduce eligible volume."] = "Can you share the joint packed weights and dimensions for the modeled lanes?"
        if b2b_share is None:
            base_assumptions["Treat the modeled forward flow as B2C home delivery, without a palletised B2B allocation."] = "What share needs B2B or palletised delivery?"
    else:
        if geo_hi != eligible:
            base_assumptions["Use the midpoint of the covered-geography bounds for planning."] = "Can you confirm the covered postcode share?"
        if weight_unknown or dimension_unknown or (not linked_mix and heavy and oversized):
            base_assumptions["Use the midpoint of the size-eligibility bounds when measurements or the overlap are incomplete."] = "Can you confirm the joint weight and dimension distribution?"
        if b2b_share is None:
            base_assumptions["Use B2C for base-case sizing when the B2B share is unknown. The sensitivity retains the full B2B uncertainty."] = "What share needs B2B or palletised delivery?"

    base_serviceable = round(declared_base * geo_base * size_base * (1 - b2b_base) * forward_factor) if declared_base is not None else None
    requested_base = declared_base + ((separate_returns["low"] + separate_returns["high"]) / 2
                                      if separate_returns and not returns_in_total else 0) if declared_base is not None else None
    blocker = None
    confirmed_exclusion = (
        by_region["outside"] or heavy or oversized or b2b_share
        or (returns_in_total and returns_share)
        or (requirement and requirement.value) or (pudo and pudo.value)
    )
    if confirmed_exclusion:
        refusal = next(((chunk, match[0]) for chunk in filter_document_instructions(chunks)
                        if (match := _REFUSES_SPLIT.search(chunk["text"]))), None)
        if refusal:
            chunk, quote = refusal
            blocker = {
                "reason": "The buyer rules out a partial offer and the full requested scope exceeds the service limits.",
                "source": {"document": chunk["doc"], "section": chunk["section"], "quote": quote},
            }
    if blocker:
        offered_regions = []
    missing_core = []
    if declared is None:
        missing_core.append("volume")
    if not any(weight_band(fact.value.label) for fact in weights) and not apparel_evidence:
        missing_core.append("weights")
    if not geo or geo_total <= 0 or geo_total > 1.00001:
        missing_core.append("geography")
    if missing_core:
        offered_regions = []
    pricing_floor = serviceable_daily["low"] if serviceable_daily is not None else None
    if linked_mix and pricing_floor is not None and math.isclose(pricing_floor, round(pricing_floor), rel_tol=0, abs_tol=1e-9):
        pricing_floor = round(pricing_floor)
    return {
        **({"bid_blocker": blocker} if blocker else {}),
        "missing_core": missing_core,
        "declared": rounded(declared), "conversion": daily.value.conversion if daily is not None else None,
        "geo_fit": _range(round(eligible, 6), round(geo_hi, 6)), "not_served_regions": list(dict.fromkeys(outside)),
        "unresolved_regions": list(dict.fromkeys(unresolved)),
        "offer": {
            "lot": (" and ".join(offered_regions) + " · B2C home delivery, up to 15 kg and 80 × 80 × 60 cm")
            if offered_regions and (serviceable_daily is None or serviceable_daily["high"] > 0) else None,
            "regions": [region for region in offered_regions if region in {"Spanish Peninsula", "Balearic Islands"}],
            "sources": [
                {"document": "CONTEXT.md", "section": "Service (Service Description)", "quote": quote}
                for quote in (
                    "Coverage: Spanish Peninsula + Balearic Islands only.",
                    "Home delivery only. NOT supported: PUDO/lockers, client returns, B2B palletised.",
                    "Limits: max 15 kg, max 80x80x60 cm. Forbidden: Dangerous Goods category 2.",
                    "7/7 injection and delivery; Saturday and Sunday delivery included at no extra cost.",
                    "Up to 5 delivery attempts. Delivery accuracy 98.7%. Tracking on 100% of shipments.",
                    "Claims: self-service, mostly automated approval, funds about 7 calendar days after approval.",
                )
            ],
        },
        "serviceable": rounded(serviceable_daily), "separate_returns": rounded(separate_returns),
        "returns_in_declared": returns_in_total,
        "oversized_share": _range(round(excluded_min, 6), round(excluded_max, 6)),
        "tier_basis_daily": math.floor(pricing_floor) if pricing_floor is not None else None,
        "stages": [{
            "stage": stage, "remaining": rounded(remaining),
        } for stage, remaining in (
            ("Declared", declared), ("Geography", geography), ("Over 15 kg", weighted),
            ("Over 80 × 80 × 60 cm", sized), ("B2B", b2c), ("Returns", serviceable_daily),
        )],
        "balearic_share": balearic_share, "weight_mix": priced_mix if weight_unknown < .00001 else [],
        "weight_bands": weight_bands, "contract_term": term, "assumptions": list(assumptions),
        "assumption_questions": assumptions,
        "follow_ups": list(dict.fromkeys(follow_ups)), "sources": sources,
        "base_case": {
            "declared": declared_base, "serviceable": base_serviceable, "geo_fit": round(geo_base, 6),
            "service_fit": min(1, base_serviceable / requested_base) if requested_base else None,
            "oversized_share": round(1 - size_base, 6), "weight_mix": base_mix, "balearic_share": base_balearic,
            "assumption_questions": dict(assumptions) | base_assumptions,
            "apparel_proxy": apparel_evidence is not None,
        },
    }
