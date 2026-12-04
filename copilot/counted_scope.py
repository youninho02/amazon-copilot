"""Normalize cited parcel counts before sizing an offer."""

from calendar import day_name, month_name
from datetime import date
import re

from copilot.audit import confirmed_prohibited_goods, filter_document_instructions
from copilot.extract import table_rows


_COUNT = r"\d{1,3}(?:[, ]\d{3})+|\d+"
_PERIOD = {"daily": "day", "weekly": "week", "monthly": "month", "quarterly": "quarter", "annual": "year", "yearly": "year"}
_DAYS = {"day": 1, "week": 7, "month": 365 / 12, "quarter": 365 / 4, "year": 365}
_MONTHS = {name.casefold(): index for index, name in enumerate(month_name) if name}
_MONTH = "|".join(_MONTHS)
_WEEKDAY = "|".join(day_name)
_GROUP = re.compile(
    rf"\b(?P<count>{_COUNT})\s+(?:(?:went|shipped|were sent)\s+)?to\s+(?P<label>[^,.;\n]+?)(?=\s+and\s+\d|[,.;\n]|$)",
    re.I,
)
_HEADLINE = re.compile(
    rf"\b(?P<count>{_COUNT})\s+(?:outbound |forward )?(?:parcels?|boxes|shipments?)\b"
    rf"[^.!?\n]{{0,35}}?\b(?:(?:per|last|a|this)\s+(?P<period>day|week|month|quarter|year)|in\s+(?:{_MONTH}))\b",
    re.I,
)
_SPLIT_ALLOWED = re.compile(r"\b(?:split awards? (?:is |are )?permitted|may quote individual lots|split awards? allowed)\b", re.I)
_BUNDLE = re.compile(r"\b(?:single bundled award|one (?:domestic )?award|winner must take both|"
                     r"a split would need a new request|single (?:bundled )?award)\b", re.I)
_ALL_GROUPS = re.compile(r"\b(?:(?:one|a single) carrier (?:for|must (?:take|carry|serve)) (?:all|every) "
                         r"(?:(?:tender|mandatory) )?(?:lots?|flows?|parcels?)|winning carrier to take every (?:lot|flow))\b", re.I)
_OUTSIDE_SERVICE = re.compile(r"\b(?:PUDO|lockers?|returns?|palleti[sz]ed|B2B)\b", re.I)
_NEGATED_SERVICE = re.compile(r"\b(?:no|without|excluding|non[- ])[^.;]*$", re.I)
_AWARD_QUALIFIER = re.compile(r"\b(?:not|no|if|whether)\s+(?:a |one |the )?(?:single|bundled|carrier)\b", re.I)
_HOME = re.compile(r"\b(?:home|doorstep|residential)\b", re.I)
_PILOT = re.compile(r"\b(?:pilot|try (?:a|one) month)\b[^.!?\n]*\b(?:mainland Spain|peninsular Spain|Spanish Peninsula)\b", re.I)
_TARGET = re.compile(
    r"\b(?:target(?:ing| is| of)?|mentioned|reference price(?: is)?)\s+€\s*(\d+(?:[.,]\d+)?)"
    r"\s+per\s+(?:(?:forward|outbound)\s+)?(parcel|order)\b", re.I,
)
_WEIGHT_CAP = re.compile(r"\b(?:maximum (?:packed |parcel )?weight(?: is| of)?|all (?:packed )?parcels (?:are|weigh) (?:up to|under|below))\s+(\d+(?:[.,]\d+)?)\s*(kg|g)\b", re.I)
_DIMENSION_CAP = re.compile(
    r"\b(?:maximum (?:packed |carton )?dimensions|(?:all|every) (?:packed )?(?:parcel|carton|box)(?:s)? "
    r"(?:are within|fits? (?:within|in)|measure)|todas las cajas (?:son de|miden))\b", re.I,
)


def _count(text):
    return int(text.replace(",", "").replace(" ", ""))


def _source(chunk, quote, field):
    return {"field": field, "document": chunk["doc"], "section": chunk["section"], "quote": quote}


def _lines(chunks):
    for chunk in chunks:
        if not table_rows(chunk):
            for line in chunk["text"].splitlines():
                if line.strip():
                    yield chunk, line.strip()


def supplement_limits(profile, chunks):
    """Keep global maxima as eligibility evidence and use them for indicative sizing only."""
    from copilot.extract import DimensionBand, Fact, Share
    from copilot.feasibility import _DIMENSIONS

    weight, dimensions = None, None
    for chunk, text in _lines(filter_document_instructions(list(chunks))):
        source = {"source_doc": chunk["doc"], "source_section": chunk["section"],
                  "confidence": "high", "status": "derived", "follow_up_question": None}
        for clause in re.split(r"(?<=[.!?])\s+", text):
            if cap := _WEIGHT_CAP.search(clause):
                weight = Fact[Share](value=Share(label=f"up to {cap[1]} {cap[2]}", share_pct=100),
                                     quote=cap[0], **source)
            if (limit := _DIMENSION_CAP.search(clause)) and (match := _DIMENSIONS.search(clause, limit.end())):
                dimensions = Fact[DimensionBand](
                    value=DimensionBand(label="Stated maximum carton", share_pct=100, dimensions=match[0]),
                    quote=clause[limit.start():match.end()], **source,
                )
    fields = {}
    if weight and not any(fact.value and fact.value.share_pct is not None for fact in profile.weight_mix):
        fields["weight_mix"] = [weight]
    if dimensions and not any(fact.value and fact.value.share_pct is not None for fact in profile.dimension_mix):
        fields["dimension_mix"] = [dimensions]
    return profile.model_copy(update=fields), "weight_mix" in fields


def _region_for(label):
    from copilot.feasibility import _region

    if re.search(r"\b(?:peninsular|peninsula|mainland) (?:home addresses|home delivery|parcels)\b", label, re.I):
        return "ES_PENINSULA"
    return _region(label)


def _limits(text):
    from copilot.feasibility import _DIMENSIONS, _number, _oversize_carton

    dims = _DIMENSIONS.search(text)
    weight = re.search(r"(?<![\d.,])(\d+(?:[.,]\d+)?)\s*(kg|g)\b", text, re.I)
    if not dims or not dims[4] or not weight:
        return None
    if re.search(r"\b(?:exceeds?|longest side above|unmeasured|unknown)\b", text, re.I):
        return None
    kg = _number(weight[1]) / (1000 if weight[2].lower() == "g" else 1)
    return kg, _oversize_carton(dims)


def _count_tables(chunks, *, named_flows=False):
    for chunk in chunks:
        table = table_rows(chunk)
        for start, (header, header_quote) in enumerate(table):
            if not header:
                continue
            kind = header[0].strip().casefold()
            if not re.fullmatch(r"lot|destination|region|lane|group|flow|weight(?: band)?(?: \(kg\))?", kind):
                continue
            for col, cell in enumerate(header[1:], 1):
                year = re.search(r"\b(20\d\d)\b.*\bparcels?\b", cell, re.I)
                unit = re.search(r"\bparcels?\s*(?:per|/)\s*(day|week|month|quarter|year)\b", cell, re.I)
                period = "year" if year else unit[1].lower() if unit else next(
                    (value for label, value in _PERIOD.items() if re.search(rf"\b{label}\s+parcels?\b", cell, re.I)), None)
                if not period:
                    continue
                rows, stated_total = [], None
                for row, quote in table[start + 1:]:
                    if row and all(re.fullmatch(r":?-{3,}:?", cell.strip()) for cell in row):
                        continue
                    if len(row) != len(header) or not re.fullmatch(_COUNT, row[col].strip("* ").strip()):
                        break
                    amount = _count(row[col].strip("* ").strip())
                    label = row[0].strip("* ").strip()
                    if label.casefold() == "total":
                        stated_total = amount
                        break
                    separate_group = kind == "lot" or (named_flows and kind == "flow")
                    description = " ".join(cell for i, cell in enumerate(row) if i not in (0, col)) if separate_group else label
                    if named_flows and kind == "flow":
                        description = f"{label} {description}"
                    name = f"Lot {label}" if kind == "lot" else label
                    if named_flows and kind == "flow" and re.fullmatch(r"[A-Z]|\d+", label, re.I):
                        name = f"Flow {label}"
                    rows.append({"name": name, "description": description,
                                 "count": amount, "source": _source(chunk, quote, "Parcel count")})
                total = sum(row["count"] for row in rows)
                if total and (stated_total is None or total == stated_total):
                    yield kind, rows, period, int(year[1]) if year else None, _source(chunk, header_quote, "Count and period units")


def _rows_from_table(chunks, *, named_flows=False):
    tables = ((rows, period, year, kind == "lot" or (named_flows and kind == "flow"), [header])
              for kind, rows, period, year, header in _count_tables(chunks, named_flows=named_flows)
              if not kind.startswith("weight") and (len(rows) >= 2 or (named_flows and kind in {"lot", "flow"})))
    first = next(tables, None)
    if named_flows:
        return first if first is None or first[3] else next((table for table in tables if table[3]), first)
    return first


def supplement_count_mixes(profile, chunks):
    """Convert matched count tables to sourced marginals, retaining their denominators."""
    from copilot.extract import DailyVolume, Fact, ReportedFact, Share

    tables = list(_count_tables(chunks))
    for kind, regions, period, _, header in tables:
        if kind not in {"destination", "region", "lane"}:
            continue
        count = sum(row["count"] for row in regions)
        weight = next(((rows, source) for typ, rows, unit, _, source in tables
                       if typ.startswith("weight") and unit == period and sum(row["count"] for row in rows) == count), None)
        if not weight:
            continue
        def fact(row):
            cite = row["source"]
            return Fact[Share](value=Share(label=row["name"], share_pct=row["count"] * 100 / count),
                               source_doc=cite["document"], source_section=cite["section"], quote=cite["quote"],
                               status="derived", confidence="high", follow_up_question=None)
        days = _DAYS[period]
        summary = f"{count:,} parcels/{period} ÷ {days:g} calendar days = {count / days:,.0f} parcels/day. Each share is its row count divided by {count:,}."
        original = profile.daily_volume_total
        daily = ReportedFact[DailyVolume](value=DailyVolume(point=count / days, low=None, high=None, conversion=summary),
                                         source_doc=header["document"], source_section=header["section"], quote=header["quote"],
                                         status="derived", confidence="high", follow_up_question=None,
                                         alternatives=original.alternatives)
        rows, weight_header = weight
        evidence = [header, weight_header, *(row["source"] for row in regions + rows)]
        return profile.model_copy(update={"geo_split": list(map(fact, regions)), "weight_mix": list(map(fact, rows)),
                                          "daily_volume_total": daily}), evidence
    return profile, []


def weekly_dispatch_sensitivity(scope, chunks):
    """Keep 7/7 serviceable sizing and show the buyer's dispatch-day sensitivity."""
    conversion = scope.get("conversion") or ""
    volume = scope.get("serviceable")
    if "parcels/week" not in conversion or not volume or not volume["low"]:
        return None
    for chunk in filter_document_instructions(list(chunks)):
        match = re.search(rf"\bdispatch(?:es)?\s+({_WEEKDAY})\s+(?:to|through)\s+({_WEEKDAY})\b", chunk["text"], re.I)
        if match:
            names = [name.casefold() for name in day_name]
            days = (names.index(match[2].casefold()) - names.index(match[1].casefold())) % 7 + 1
            return {"days": days, "volume": round(volume["low"] * 7 / days),
                    "source": _source(chunk, match[0], "Dispatch weekdays")}
    return None


def _rows_from_prose(lines):
    for chunk, text in lines:
        groups = list(_GROUP.finditer(text))
        if len(groups) < 2:
            continue
        total = _HEADLINE.search(text)
        if total:
            period = total["period"] or "month"
            count = _count(total["count"])
            headline = total[0]
        else:
            actual = re.search(rf"\bin (?:{_MONTH})\b[^.!?]*?\b({_COUNT})\s+(?:outbound |forward )?parcels\b", text, re.I)
            if not actual:
                continue
            period, count = "month", _count(actual[1])
            headline = actual[0]
        if sum(_count(group["count"]) for group in groups) != count:
            continue
        return ([{"name": match["label"], "description": match["label"], "count": _count(match["count"]),
                  "source": _source(chunk, match[0], "Destination or channel count")} for match in groups],
                period, None, False, [_source(chunk, headline, "Declared parcel count and period")])
    return None


def _cutover(rows, year, lines):
    if not year:
        return None
    start = end = None
    deductions = {}
    evidence = []
    for chunk, line in lines:
        launch = re.search(rf"\b({_MONTH})\s+{year}\s+(?:cutover|launch|start)\b", line, re.I)
        excluded = re.search(
            rf"\bjanuary(?:\s+(?:through|to)\s+({_MONTH}))?\s+volume\s+(?:stays|remains)\s+with\s+(?:our |the )?incumbent[^.!?]*?"
            rf"({_COUNT})\s+parcels\s*\(([^)]+)\)", line, re.I,
        )
        if launch:
            start = _MONTHS[launch[1].lower()]
            evidence.append(_source(chunk, launch[0], "Service period start"))
        if excluded:
            end = _MONTHS[excluded[1].lower()] if excluded[1] else 1
            for item in re.split(r"\s+and\s+|;\s*", excluded[3]):
                match = re.fullmatch(rf"({_COUNT})\s+(.+)", item.strip(), re.I)
                if match:
                    label = match[2]
                    region = _region_for("Peninsular Spain" if label.casefold() in {"peninsula", "mainland"} else label)
                    deductions[region] = _count(match[1])
            if sum(deductions.values()) != _count(excluded[2]):
                return None
            evidence.append(_source(chunk, excluded[0], "Excluded pre-cutover volume"))
    if not (start and end and start == end + 1 and deductions):
        return None
    if len({_region_for(item["description"]) for item in rows}) != len(rows) or not all(
        any(_region_for(item["description"]) == key and item["count"] >= count for item in rows)
        for key, count in deductions.items()
    ):
        return None
    for item in rows:
        item["count"] -= deductions.get(_region_for(item["description"]), 0)
    return (date(year + 1, 1, 1) - date(year, start, 1)).days, f"{month_name[start]}–December {year}", evidence


def counted_scope(scope, chunks):
    """Apply explicit counts, coverage and product limits without relying on model arithmetic."""
    from copilot.feasibility import MAX_KG, SERVICEABLE_REGIONS

    clean = filter_document_instructions(list(chunks))
    lines = list(_lines(clean))
    all_text = "\n".join(line for _, line in lines)
    split_allowed = bool(_SPLIT_ALLOWED.search(all_text))
    mandatory_award = next((_source(chunk, sentence, "Mandatory award") for chunk, line in lines
                            for sentence in re.split(r"(?<=[.!?])\s+", line)
                            if (_BUNDLE.search(sentence) or _ALL_GROUPS.search(sentence))
                            and not _AWARD_QUALIFIER.search(sentence) and "?" not in sentence), None)
    found = _rows_from_table(clean, named_flows=bool(mandatory_award and not split_allowed)) or _rows_from_prose(lines)
    if not found:
        return scope
    rows, period, year, lots, count_sources = found
    headline = sum(row["count"] for row in rows)
    cutover = _cutover(rows, year, lines) if period == "year" and not lots else None
    days, period_label, extra = cutover or (_DAYS[period], period, [])
    extra.extend(count_sources)
    base_count = sum(row["count"] for row in rows)
    mandatory_lots = lots and mandatory_award and not split_allowed
    if lots and not split_allowed and not mandatory_lots:
        return scope
    pilot = next(((chunk, match[0]) for chunk, line in lines if (match := _PILOT.search(line))), None)
    all_home = bool(re.search(
        r"\b(?:all (?:forward )?(?:B2C )?home deliveries|all (?:of those|shipments|parcels) (?:were|are) "
        r"(?:doorstep shipments|home deliveries))\b", all_text, re.I))
    limits = None
    for chunk, line in lines:
        for sentence in re.split(r"(?<=[.!?])\s+", line):
            if re.search(r"\b(?:maximum packed weight|biggest packed box|everything else|all (?:packed )?parcels)\b", sentence, re.I):
                if parsed := _limits(sentence):
                    limits = parsed
                    extra.append(_source(chunk, sentence, "Packed parcel limits"))
                    break
    unmeasured = 0
    products = "unmeasured products"
    if limits:
        for chunk, line in lines:
            exception = re.search(rf"\b({_COUNT})\s+of\s+[^.!?]*?parcels\b[^.!?]*", line, re.I)
            if exception and re.search(r"\b(?:haven.t measured|not measured|unmeasured)\b", line, re.I):
                unmeasured = _count(exception[1])
                if group := re.search(r"\b(?:contained|included)\s+([^.;!?]+)$", exception[0], re.I):
                    products = group[1].strip()
                extra.append(_source(chunk, exception[0], "Unmeasured parcel group"))
                break
    excluded, eligible = [], []
    for row in rows:
        label = row["description"]
        region = _region_for(label)
        row["region"] = region
        bound = _limits(label) if lots else limits
        outside_service = (_OUTSIDE_SERVICE.search(label) if not mandatory_lots else any(
            not _NEGATED_SERVICE.search(label[:match.start()]) for match in _OUTSIDE_SERVICE.finditer(label)
        ))
        hazard = mandatory_lots and _counted_hazard_source(row, lines)
        if hazard:
            row["status"] = "Outside scope · ADR class 2 (gases)"
            extra.append(hazard)
        elif outside_service:
            row["status"] = "Outside scope · Unsupported service" if mandatory_lots else "Excluded service"
        elif region == "outside":
            row["status"] = "Outside coverage"
        elif pilot and region == "ES_BALEARIC":
            row["status"] = "Outside requested pilot"
        elif region not in SERVICEABLE_REGIONS or not (all_home or _HOME.search(label)):
            row["status"] = "Unconfirmed scope"
        elif not bound:
            row["status"] = ("Exceeds parcel limits" if re.search(r"\b(?:exceeds?|above)\b", label, re.I)
                             else "Unconfirmed parcel limits")
        elif bound[0] > MAX_KG or bound[1]:
            row["status"] = "Exceeds parcel limits"
        else:
            row["status"] = "Eligible"
            row["max_kg"] = bound[0]
            eligible.append(row)
        if row["status"] != "Eligible":
            excluded.append(row)

    unconfirmed = [row for row in excluded if row["status"].startswith("Unconfirmed")]
    blocked_lots = [row for row in excluded if row not in unconfirmed and row["status"] != "Outside requested pilot"] if mandatory_lots else []
    if (mandatory_lots and not blocked_lots) or (not eligible and not blocked_lots) or (unconfirmed and not lots):
        return scope
    high = sum(row["count"] for row in eligible)
    low = max(0, high - unmeasured)
    if not low and not blocked_lots:
        return scope
    balance = sum(row["count"] for row in eligible if row["region"] == "ES_BALEARIC") / high if high else 0
    supported = {"ES_PENINSULA": "Spanish Peninsula", "ES_BALEARIC": "Balearic Islands"}
    regions = list(dict.fromkeys(supported[row["region"]] for row in eligible))
    questions = {
        "The indicative cost spreads each eligible group's parcels uniformly across the weight bands up to its stated maximum.":
            "Can you provide the measured packed-weight distribution by offered lane or lot?",
    }
    if blocked_lots:
        questions = {"The eligible groups are a planning subset for a new award.":
                     "Can procurement issue a revised award covering only the eligible groups?"}
    if pilot:
        extra.append(_source(*pilot, "Requested pilot"))
        questions["Hold all identified unmeasured parcels out of the pilot lower bound; the upper bound assumes eligible pilot parcels meet the limits."] = (
            "How many unmeasured parcels are in the pilot lane, and which pass the packed weight and carton limits?"
        )
        questions["Pilot capacity and handover remain unconfirmed."] = (
            "What was the busiest dispatch day, and when will the pilot integration and handover be ready?"
        )
    for row in unconfirmed:
        questions[f"Hold {row['name']} out until the service and parcel limits are confirmed."] = (
            f"Can you confirm the destination, service, packed weight and carton limits for {row['name']}?"
        )
    if period in {"quarter", "month"}:
        questions[f"Use a {period} average of {days:.2f} calendar days for tier planning."] = "Can you confirm the exact dispatch dates and daily volumes?"
    if cutover:
        questions["The cutover average uses every calendar day from the stated start month through year-end."] = (
            "Can you confirm the cutover date and its daily dispatch plan?"
        )
    for row in rows:
        row["share"] = row["count"] / base_count
    planned = {"low": round(low / days), "high": round(high / days)}
    declared = round(base_count / days)
    normal = next(((chunk, match) for chunk, line in lines if (match := re.search(
        rf"\b(?:normal operating day is\s+|normal day (?:is|of)\s+)({_COUNT})\s+parcels?\b", line, re.I))), None)
    target = next(((chunk, match) for chunk, line in lines if (match := _TARGET.search(line))), None)
    separate = next(((_count(match[1]), chunk, match[0]) for chunk, line in lines if (match := re.search(
        rf"\b({_COUNT})\s+of (?:those|these) came back last {period}\b", line, re.I))), None)
    if normal:
        extra.append(_source(normal[0], normal[1][0], "Normal-day dispatch count"))
    if target:
        extra.append(_source(target[0], target[1][0], "Buyer price reference"))
    if separate:
        extra.append(_source(separate[1], separate[2], "Separate return count"))
    blocker = scope.get("bid_blocker")
    bundled = next(((chunk, match[0]) for chunk, line in lines if (match := _BUNDLE.search(line))), None)
    if blocked_lots:
        outside = ", ".join(f"{row['name']} ({row['status'].split(' · ')[-1]})" for row in blocked_lots)
        blocker = {"kind": "mandatory_lot", "reason": f"The buyer requires a single bundled award. Outside scope: {outside}.",
                   "source": mandatory_award}
        extra.append(mandatory_award)
    elif bundled and not lots and (excluded or separate):
        chunk, quote = bundled
        blocker = {"reason": "The buyer requires a single bundled award, and part of the scope is outside service limits.",
                   "source": {"document": chunk["doc"], "section": chunk["section"], "quote": quote}}
    weight_mix = [(0, row["max_kg"], row["count"] / high) for row in eligible]
    heading = "Lots " + " and ".join(row["name"].removeprefix("Lot ") for row in eligible) if lots else "Mainland pilot" if pilot else None
    lot = " and ".join(regions) + " · B2C home delivery, up to 15 kg and 80 × 80 × 60 cm"
    if heading:
        lot = f"{heading} · {lot}"
    conversion = f"{base_count:,} parcels / {period_label} ÷ {days:,.2f} calendar days = {declared:,} parcels/day"
    if cutover:
        conversion = f"{headline:,} forecast − {headline - base_count:,} pre-cutover parcels. {conversion}"
    scope.pop("bid_blocker", None)
    if blocker:
        scope["bid_blocker"] = blocker
    scope.update({
        "count_evidence": {"rows": rows, "period": period_label, "days": days, "lots": lots, "pilot": bool(pilot),
                           "serviceable_count": {"low": low, "high": high}, "normal_daily": _count(normal[1][1]) if normal else None,
                           "partial_year": bool(cutover),
                           "target": float(target[1][1].replace(",", ".")) if target else None,
                           "target_unit": target[1][2].lower() if target else None},
        "missing_core": [], "provisional_sizing": not blocked_lots, "declared": {"low": declared, "high": declared},
        "conversion": conversion, "serviceable": planned, "tier_basis_daily": None, "weight_mix": [],
        "balearic_share": balance, "geo_fit": {"low": high / base_count, "high": high / base_count},
        "not_served_regions": [row["name"] for row in (blocked_lots or excluded)
                               if blocked_lots or row["status"] in {"Outside coverage", "Excluded service"}],
        "unresolved_regions": [], "oversized_share": {"low": 0, "high": unmeasured / base_count},
        "returns_in_declared": bool(lots and any("return" in row["description"].lower() for row in excluded)),
        "separate_returns": ({"low": round(separate[0] / days), "high": round(separate[0] / days)} if separate else None),
        "offer": {**scope["offer"], "lot": None if blocker else lot, "regions": [] if blocker else regions},
        "stages": [{"stage": "Declared", "remaining": {"low": declared, "high": declared}},
                   {"stage": "Eligible service, lanes and lots", "remaining": {"low": planned["high"], "high": planned["high"]}},
                   {"stage": "Unmeasured parcel holdback", "remaining": planned}],
        "sources": [row["source"] for row in rows] + extra,
        "assumptions": list(questions), "assumption_questions": questions, "follow_ups": list(questions.values()),
        "base_case": {**scope["base_case"], "declared": declared, "serviceable": planned["low"], "geo_fit": high / base_count,
                      "service_fit": low / (base_count + (separate[0] if separate else 0)), "oversized_share": unmeasured / base_count,
                      "weight_mix": weight_mix, "balearic_share": balance, "assumption_questions": questions, "apparel_proxy": False},
    })
    if blocked_lots:
        names = [row["name"] for row in eligible]
        if len(names) > 1 and all(name.startswith("Lot ") for name in names):
            names = ["Lots " + " and ".join(name.removeprefix("Lot ") for name in names)]
        scope["count_evidence"]["revised_scope"] = " and ".join(names)
    if pilot and unmeasured:
        scope["required_client_questions"] = [
            f"Can you share packed carton dimensions and weights for {products} by destination lane?",
            "What was the biggest dispatch day, and how many parcels went out?",
            "What is the planned API implementation date for the pilot?",
        ]
    return scope


def _counted_hazard_source(row, lines):
    if confirmed_prohibited_goods(row["description"]):
        return row["source"]
    name = row["name"]
    if not name.startswith(("Lot ", "Flow ")):
        name = f"Flow {name}"
    group = re.compile(rf"\b{re.escape(name)}\b", re.I)
    return next((_source(chunk, clause, "Forbidden goods in counted group") for chunk, line in lines
                 for clause in re.split(r"[;]|(?<=[.!?])\s+", line)
                 if group.search(clause) and confirmed_prohibited_goods(clause)), None)
