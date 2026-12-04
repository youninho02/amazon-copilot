"""Deterministic pricing based on the Pricing Workbook's USD cost components."""
import csv
import math
import re
from decimal import Decimal, ROUND_CEILING
from pathlib import Path

from copilot.audit import dangerous_goods_export_hold, filter_document_instructions
from copilot.feasibility import MAX_KG, weight_bands_in_text

DATA = Path(__file__).resolve().parents[1] / "data" / "cost_table.csv"
WORKBOOK_FX = 1.16
FX_ASSUMPTION = (
    "FX rate from the Pricing Workbook (undated), costs converted from USD at 1.16, "
    "assumption, confirm with Finance"
)
_COMPONENTS = ("first_mile", "middle_mile", "last_mile", "other_fixed")
BANDS = [.25, .5, .75, 1, 1.5, 2, 2.5, 3, 4, 5, 6, 7, 9, 12, 15, 18, 21, 24, 27, 30]
BALEARIC_MULT = 1.35
GUARDRAILS = {"auto_no_go_below": 0.09, "vp_approval_below": 0.13, "minimum": 0.13, "target": 0.21}
ADDONS = {"SOD": 0.10, "OTP": 0.35, "POUD": 0.0}
SCENARIOS = {"aggressive": 0.13, "balanced": 0.17, "conservative": 0.21}
PRICING_MESSAGE = "All included, no fuel, peak or weekend surcharges."
_PRICING_BANDS = re.compile(r"\b(?:per weight band|(?:pricing|rate[ -]card) weight bands?)\b", re.I)
_INCUMBENT_RATE = re.compile(
    r"\bincumbent (?:parcel )?(?:rate|price) (?:is|of) (?:€\s*|EUR\s+)(\d+(?:[.,]\d+)?)\s*(?:per parcel|/parcel)\b",
    re.I,
)
_REQUIRED_DISCOUNT = re.compile(
    r"\b(?:bid|quote|rate|price) must be (\d+(?:[.,]\d+)?)\s*%\s*(?:cheaper than|below) (?:the |our )?incumbent\b",
    re.I,
)
_HARD_PRICE_CEILING = re.compile(
    r"\b(?:maximum (?:bid |unit )?(?:price|rate)(?: is| of|:)?|"
    r"(?:bid|quote|price|rate) (?:must not|cannot) exceed)\s*(?:€\s*|EUR\s+)"
    r"(\d+(?:[.,]\d+)?)\s*(?:per parcel|/parcel)\b", re.I,
)

def _load():
    t = {}
    with DATA.open(encoding="utf-8", newline="") as file:
        for row in csv.DictReader(file):
            key = row["daily_volume_tier"], float(row["weight_band_max_kg"])
            t[key] = sum(float(row[f"{component}_usd"]) for component in _COMPONENTS)
    return t
COST_USD = _load()
COST = {key: value / WORKBOOK_FX for key, value in COST_USD.items()}
TIERS = list(dict.fromkeys(k[0] for k in COST))

def volume_tier(daily_serviceable):
    """Tier is chosen on SERVICEABLE daily volume, never on the volume the client declares."""
    for t in TIERS:
        if "+" in t or daily_serviceable <= int(t.split("-")[1]):
            return t

def _cost_at_fx(cost_usd, fx):
    if not math.isfinite(fx) or fx <= 0:
        raise ValueError("FX must be a positive number of USD per EUR.")
    return cost_usd / fx


def fx_sensitivity(tier, weight_band_max_kg):
    """Illustrative Peninsula prices at the balanced margin for a single cost band."""
    usd = COST_USD[tier, weight_band_max_kg]
    return {
        fx: round(_cost_at_fx(usd, fx) / (1 - SCENARIOS["balanced"]), 3)
        for fx in (1.10, WORKBOOK_FX, 1.20)
    }


def _blended_cost(daily_serviceable, weight_mix, balearic_share, fx):
    tier, lo, w = volume_tier(daily_serviceable), [0] + BANDS[:-1], [0.0] * len(BANDS)
    for a, b, s in weight_mix:
        b = min(b, MAX_KG)
        if a >= b or s <= 0:
            continue
        for i, (l, h) in enumerate(zip(lo, BANDS)):
            w[i] += s * max(0, min(b, h) - max(a, l)) / (b - a)
    tot = sum(w)
    if not tot:
        raise ValueError("A serviceable weight mix is required.")
    base_usd = sum(COST_USD[(tier, h)] * x / tot for h, x in zip(BANDS, w))
    base = _cost_at_fx(base_usd, fx)
    return {"tier": tier, "cost_peninsula": base,
            "cost_blended": base * (1 + (BALEARIC_MULT - 1) * balearic_share)}


def blended_cost(daily_serviceable, weight_mix, balearic_share=0.0, *, fx=WORKBOOK_FX):
    """Renormalise eligible weight shares and return rounded EUR costs."""
    costs = _blended_cost(daily_serviceable, weight_mix, balearic_share, fx)
    return {**costs, "cost_peninsula": round(costs["cost_peninsula"], 4),
            "cost_blended": round(costs["cost_blended"], 4)}

def margin_status(margin):
    if margin < GUARDRAILS["auto_no_go_below"]: return "AUTO NO-GO"
    if margin < GUARDRAILS["vp_approval_below"]: return "VP APPROVAL REQUIRED"
    if margin < GUARDRAILS["target"]: return "OK (below target)"
    return "OK (at or above target)"

def scenarios(daily_serviceable, weight_mix, balearic_share=0.0, days=365, *, fx=WORKBOOK_FX):
    c = blended_cost(daily_serviceable, weight_mix, balearic_share, fx=fx)
    actual = _blended_cost(daily_serviceable, weight_mix, balearic_share, fx)["cost_blended"]
    out = {"cost": c, "scenarios": {}}
    for name, m in SCENARIOS.items():
        price = c["cost_blended"] / (1 - m)
        price = max(round(price, 3), _quote_price(actual, GUARDRAILS["minimum"], 3))
        out["scenarios"][name] = {"margin": m, "avg_price_eur": price, "status": margin_status(m),
                                  "annual_revenue_eur": round(price * daily_serviceable * days)}
    return out

def real_margin(price, cost): return 1 - cost / price


def _quote_price(cost, margin, precision):
    step = Decimal(1).scaleb(-precision)
    return float((Decimal(str(cost)) / (1 - Decimal(str(margin)))).quantize(step, rounding=ROUND_CEILING))


def benchmark_annual_revenue(daily_serviceable, avg_weight_kg):
    """Illustrative Peninsula revenue at the observed average weight and balanced margin."""
    if daily_serviceable <= 0 or not 0 < avg_weight_kg <= MAX_KG:
        return None
    band = next(upper for upper in BANDS if avg_weight_kg <= upper)
    cost = COST[volume_tier(daily_serviceable), band]
    return _quote_price(cost, SCENARIOS["balanced"], 3) * daily_serviceable * 365


def _rate_bands(scope, chunks):
    for chunk in chunks:
        for line in chunk["text"].splitlines():
            if _PRICING_BANDS.search(line) and (bands := list(weight_bands_in_text(line))):
                return list(dict.fromkeys(bands)), {
                    "document": chunk["doc"], "section": chunk["section"], "quote": line,
                }
    if scope["weight_bands"]:
        return scope["weight_bands"], "Cited client weight bands from the opportunity profile."
    return [
        (f"{low:g}–{high:g} kg", low, high) for low, high in zip([0, *BANDS[:-1]], BANDS)
    ], "Pricing Workbook · Weight-band headers"


def _rate_rows(scope, bands, tier, fx):
    regions = [
        ("Spanish Peninsula", 1, None),
        ("Balearic Islands", BALEARIC_MULT, None),
        *((region, None, "Destination is outside service coverage.") for region in scope["not_served_regions"]),
        *((region, None, "Destination mix needs a covered-lane split.") for region in scope["unresolved_regions"]),
    ]
    for label, low, high in bands:
        intervals = [(label, low, high)]
        if low < MAX_KG and (high is None or high > MAX_KG):
            intervals = [(f"{label} · up to 15 kg", low, MAX_KG), (f"{label} · above 15 kg", MAX_KG, high)]
        for band, minimum, maximum in intervals:
            for region, factor, reason in regions:
                status, price, cost = "served", None, None
                if minimum >= MAX_KG or region in scope["not_served_regions"]:
                    status = "not served"
                    reason = "Parcels over 15 kg are outside the service limit." if minimum >= MAX_KG else reason
                elif tier is None or factor is None:
                    status = "pending"
                    reason = reason or "A positive serviceable volume tier needs confirmation."
                else:
                    # The highest intersecting workbook cost protects the margin across a wide client band.
                    workbook_bands = [
                        upper for lower, upper in zip([0, *BANDS[:-1]], BANDS)
                        if lower < maximum and upper > minimum
                    ]
                    cost = max(_cost_at_fx(COST_USD[tier, upper], fx) for upper in workbook_bands) * factor
                    price = _quote_price(cost, SCENARIOS["balanced"], 2)
                yield {
                    "region": region, "band": band, "price_eur": price, "cost_eur": cost,
                    "status": status, "reason": reason,
                }
    for service, reason in _RATE_CARD_EXCLUSIONS.items():
        yield {
            "region": "All lanes", "band": service, "price_eur": None, "cost_eur": None,
            "status": "not served", "reason": reason,
        }


_RATE_CARD_EXCLUSIONS = {
    "Over 80 × 80 × 60 cm": "Parcels exceed the dimension limit.",
    "Client returns": "The service is forward home delivery only.",
    "PUDO / lockers": "Pickup points and lockers are outside the home-delivery scope.",
    "Palletised B2B": "Palletised business deliveries are outside service scope.",
    "ADR class 2 (gases)": "Forbidden under the service rules.",
}
_RATIONALE = {
    "aggressive": "Use for the strongest competitive price request. It leaves the least cost headroom.",
    "balanced": "Use as the opening offer. It leaves room to negotiate while protecting contribution.",
    "conservative": "Use when capacity, parcel mix, or implementation costs are uncertain. It protects the target margin.",
}


def _buyer_price_blocker(chunks, minimum_price):
    if minimum_price is None:
        return None
    limits = {}
    incumbent_by_document = {}
    for chunk in chunks:
        for incumbent in _INCUMBENT_RATE.finditer(chunk["text"]):
            rate = Decimal(incumbent[1].replace(",", "."))
            if rate > 0:
                incumbent_by_document.setdefault(chunk["doc"], {})[rate] = {
                    "document": chunk["doc"], "section": chunk["section"], "quote": incumbent[0],
                }
    for chunk in chunks:
        if direct := _HARD_PRICE_CEILING.search(chunk["text"]):
            limit = Decimal(direct[1].replace(",", "."))
            if limit > 0:
                limits[limit] = {
                    "reason": "The buyer’s mandatory price ceiling is below the minimum compliant rate.",
                    "source": {"document": chunk["doc"], "section": chunk["section"], "quote": direct[0]},
                    "buyer_ceiling_eur": float(limit),
                }
        discount = _REQUIRED_DISCOUNT.search(chunk["text"])
        rates = incumbent_by_document.get(chunk["doc"], {})
        if not discount or len(rates) != 1:
            continue
        rate, incumbent_source = next(iter(rates.items()))
        saving = Decimal(discount[1].replace(",", "."))
        if not 0 < saving < 100:
            continue
        limit = rate * (1 - saving / 100)
        source = {"document": chunk["doc"], "section": chunk["section"], "quote": discount[0]}
        limits[limit] = {
            "reason": "The buyer’s mandatory price ceiling is below the minimum compliant rate.",
            "source": source,
            "incumbent_source": incumbent_source,
            "buyer_ceiling_eur": float(limit),
        }
    if len(limits) == 1:
        limit, blocker = next(iter(limits.items()))
        if limit < Decimal(str(minimum_price)):
            return blocker
    return None


def price_opportunity(scope, chunks=(), *, fx=WORKBOOK_FX):
    """Keep quote eligibility separate from internal base-case economics."""
    chunks = list(chunks)
    missing_core = scope.get("missing_core")
    report = _price_scope({**scope, "tier_basis_daily": None} if missing_core else scope, chunks, fx)
    blocker = scope.get("bid_blocker", {})
    if blocker.get("kind") == "mandatory_lot":
        report["bid_blocker"] = blocker
        report["export_hold"] = f"Pricing is on hold for the current award. {blocker['reason']}"
        return report
    if scope.get("read_questions"):
        report["export_hold"] = "Pricing is unavailable until the unreadable evidence or unknown units are clarified."
        return report
    if hold := dangerous_goods_export_hold(chunks, partition=scope.get("hazard_partition")):
        report["export_hold"] = hold
    if scope.get("hazard_unresolved"):
        report["export_hold"] = "Pricing is unavailable until the forbidden goods are separated and the remaining parcel mix is confirmed."
        report["scenarios"] = {}
        return report
    base = scope.get("base_case", {})
    daily = base.get("serviceable")
    indicative = not report["scenarios"]
    base_report = report
    if (indicative and daily and not missing_core and
            (base.get("apparel_proxy") or scope.get("provisional_sizing") or scope.get("weight_cap_proxy"))
            and base["weight_mix"] and base["balearic_share"] is not None):
        lot_costs = _counted_lot_costs(scope, chunks, fx)
        base_report = _price_scope({
            **scope, "tier_basis_daily": daily, "serviceable": {"low": daily, "high": daily},
            "weight_mix": base["weight_mix"], "balearic_share": base["balearic_share"],
            "lot_costs": lot_costs,
        }, chunks, fx)
        if scope.get("count_evidence") and not scope.get("bid_blocker"):
            _compare_counted_prices(report, base_report, scope, lot_costs, fx)

    blocker = scope.get("bid_blocker") or _buyer_price_blocker(
        filter_document_instructions(chunks), base_report["walk_away_eur"]
    )
    if base_report["walk_away_eur"] is not None:
        for chunk in filter_document_instructions(chunks):
            for sentence in re.split(r"(?<=[.!?])\s+|\n", chunk["text"]):
                target = re.search(
                    r"(?:€\s*|EUR\s+)(\d+(?:[.,]\d+)?)\s*per (?:forward )?parcel"
                    r"(?=[^.!?\n]*\b(?:target|flexible)\b)|\btarget(?:ing| price)?(?:\s+(?:is|of|at))?\s*(?:€\s*|EUR\s+)(\d+(?:[.,]\d+)?)\s*per (?:forward )?parcel",
                    sentence, re.I,
                )
                if target and not blocker:
                    value = float(next(part for part in target.groups() if part is not None).replace(",", "."))
                    if value < base_report["walk_away_eur"]:
                        report["soft_target_gap"] = {
                            "target_eur": value, "floor_eur": base_report["walk_away_eur"],
                            "gap_eur": base_report["walk_away_eur"] - value,
                            "source": {"document": chunk["doc"], "section": chunk["section"], "quote": sentence},
                        }
    if blocker:
        report["bid_blocker"] = blocker
        hold = f"Pricing export is on hold. {blocker['reason']}"
        report["export_hold"] = " ".join(filter(None, (report.get("export_hold"), hold)))
    if missing_core:
        report["export_hold"] = report.get("export_hold") or "Pricing is unavailable until volume, weights and destinations are confirmed."
        return report

    if daily is not None and base_report["scenarios"]:
        evidence = scope.get("count_evidence", {})
        days = evidence["days"] if evidence.get("partial_year") else 365
        report["base_case"] = {
            "indicative": indicative, "serviceable": daily, "tier": base_report["tier"], "cost": base_report["cost"],
            "scenarios": {
                name: {**scenario, "base_annual_revenue_eur": round(daily * scenario["price_eur"] * days),
                       "annual_revenue_eur": {key: round(volume * scenario["price_eur"] * days)
                                              for key, volume in scope["serviceable"].items()}}
                for name, scenario in base_report["scenarios"].items()
            },
            "assumption_questions": base["assumption_questions"] | base_report["assumption_questions"],
        }
        if base.get("apparel_proxy"):
            report["wrong_tier_example"] = _single_band_wrong_tier(base["declared"], daily, fx)
    return report


def _counted_lot_costs(scope, chunks, fx):
    evidence = scope.get("count_evidence", {})
    if not evidence.get("lots"):
        return []
    lots = []
    clean = filter_document_instructions(chunks)
    for row in evidence["rows"]:
        if row["status"] != "Eligible":
            continue
        volume = row["count"] / evidence["days"]
        cost = _blended_cost(volume, [(0, row["max_kg"], 1)], float(row["region"] == "ES_BALEARIC"), fx)
        fee_items = {}
        pattern = rf"\b{re.escape(row['name'])}\b([^.!?\n]*)"
        for chunk in clean:
            for entry in re.finditer(pattern, chunk["text"], re.I):
                text = entry[1]
                otp = re.search(r"([\d,]+)\s+(?:high-value\s+)?parcels\s+requir\w+\s+(?:a |an )?(?:one-time password|OTP)", text, re.I)
                signature = re.search(r"signature on (?:every|each|all) parcel", text, re.I)
                if otp:
                    count = int(otp[1].replace(",", ""))
                    if 0 < count <= row["count"]:
                        fee_items["OTP", count] = {"document": chunk["doc"], "section": chunk["section"], "quote": entry[0]}
                if signature:
                    fee_items["SOD", row["count"]] = {"document": chunk["doc"], "section": chunk["section"], "quote": entry[0]}
        fees = sum(ADDONS[service] * count for service, count in fee_items)
        per_parcel = fees / row["count"]
        lots.append({"lot": row["name"], "count": row["count"], "tier": cost["tier"],
                     "cost_eur": cost["cost_blended"], "fees_eur": fees,
                     "fee_items": [(service, count, source) for (service, count), source in fee_items.items()],
                     "prices": {name: _quote_price(cost["cost_blended"] + per_parcel, margin, 3) - per_parcel
                                for name, margin in SCENARIOS.items()}})
    return lots


def _compare_counted_prices(report, base_report, scope, lots, fx):
    evidence = scope["count_evidence"]
    target = evidence["target"]
    daily = scope["base_case"]["serviceable"]
    if lots:
        count = sum(lot["count"] for lot in lots)
        fees = sum(lot["fees_eur"] for lot in lots) / count
        report["premium_comparison"] = {
            "lots": lots, "fees_per_parcel": fees, "target_eur": target,
            "with_fees_eur": {name: sum(lot["count"] * lot["prices"][name] for lot in lots) / count + fees
                              for name in SCENARIOS},
        }
    if evidence["pilot"] and target is not None:
        report["pilot_comparison"] = {
            "floor_eur": base_report["walk_away_eur"], "reference_eur": target, "unit": evidence["target_unit"],
        }
    normal = evidence["normal_daily"]
    if normal and volume_tier(normal) != volume_tier(daily) and not lots:
        base = scope["base_case"]
        normal_cost = _blended_cost(normal, base["weight_mix"], base["balearic_share"], fx)["cost_blended"]
        report["tier_comparison"] = {
            "planning": {"daily": daily, "tier": volume_tier(daily),
                         "prices": {name: row["price_eur"] for name, row in base_report["scenarios"].items()}},
            "normal": {"daily": normal, "tier": volume_tier(normal),
                       "prices": {name: _quote_price(normal_cost, margin, 3) for name, margin in SCENARIOS.items()}},
        }


def _single_band_wrong_tier(declared, daily, fx):
    """Isolate the 0.75–1 kg example from the deal-wide mix and its verdict."""
    wrong_tier, correct_tier = volume_tier(declared), volume_tier(daily)
    wrong_cost = _cost_at_fx(COST_USD[wrong_tier, 1], fx)
    correct_cost = _cost_at_fx(COST_USD[correct_tier, 1], fx)
    quote = _quote_price(wrong_cost, SCENARIOS["conservative"], 3)
    margin = real_margin(quote, correct_cost)
    return {"declared": declared, "serviceable": daily, "declared_tier": wrong_tier,
            "serviceable_tier": correct_tier, "quote": quote, "margin": margin, "status": margin_status(margin)}


def _price_scope(scope, chunks, fx):
    basis = scope["tier_basis_daily"]
    tier = volume_tier(basis) if basis is not None and basis > 0 else None
    bands, band_source = _rate_bands(scope, chunks)
    output = {
        "tier": tier, "tier_basis_daily": basis, "cost": None,
        "scenarios": {}, "margin_at_risk": {}, "message": PRICING_MESSAGE,
        "walk_away_eur": None,
        "guardrails": {
            "minimum_margin": f"{GUARDRAILS['minimum']:.0%}",
            "auto_no_go_below": f"{GUARDRAILS['auto_no_go_below']:.0%}",
            "source": {"document": "CONTEXT.md", "section": "Pricing (Pricing Workbook)",
                       "quote": "target contribution margin 21%, minimum 13%, VP approval below 13%, automatic no-go below 9%"},
        },
        "rate_card": list(_rate_rows(scope, bands, tier, fx)),
        "rate_band_source": band_source,
        "add_ons": [{"service": service, "price_eur": price} for service, price in ADDONS.items()],
        "follow_ups": [], "assumptions": [], "assumption_questions": {},
    }
    follow_ups = output["follow_ups"]
    assumptions = output["assumptions"]
    if tier is None:
        follow_ups.append("What positive serviceable daily volume can be committed for pricing?")
    if not scope["weight_mix"]:
        follow_ups.append("What is the verified weight mix for the serviceable parcel volume?")
    if scope["balearic_share"] is None:
        follow_ups.append("What share of the serviceable parcels is for the Balearics?")
    if follow_ups:
        return output

    cost = _blended_cost(basis, scope["weight_mix"], scope["balearic_share"], fx)
    if lots := scope.get("lot_costs"):
        count = sum(lot["count"] for lot in lots)
        cost["cost_blended"] = sum(lot["cost_eur"] * lot["count"] for lot in lots) / count
    output["cost"] = cost
    output["walk_away_eur"] = _quote_price(cost["cost_blended"], GUARDRAILS["minimum"], 3)
    bounds = scope["serviceable"]
    actual_cost = {
        key: _blended_cost(daily, scope["weight_mix"], scope["balearic_share"], fx)["cost_blended"]
        for key, daily in (("low", basis), ("high", bounds["high"]))
    }
    if lots:
        actual_cost = dict.fromkeys(actual_cost, cost["cost_blended"])
    assumptions.extend([
        "The geographic and weight mix is held constant across the serviceable volume range.",
        "Where a client weight band spans finer workbook bands, the blend spreads its share uniformly by weight.",
    ])
    follow_ups.append("Can you confirm the regional mix and finer workbook-band shares for eligible parcels?")
    output["assumption_questions"].update(dict.fromkeys(assumptions, follow_ups[-1]))
    term = scope["contract_term"]
    evidence = scope.get("count_evidence", {})
    days = evidence["days"] if evidence.get("partial_year") else 365
    if term is None:
        follow_ups.append("Can you confirm the contract term for total contract value?")
    else:
        assumptions.append("Contract value holds annual volumes and rates constant over the cited term.")
        follow_ups.append("Can you confirm all contract-year volumes and indexation terms?")
        output["assumption_questions"][assumptions[-1]] = follow_ups[-1]
    declared_tier = volume_tier(scope["declared"]["high"])
    declared_cost = _blended_cost(scope["declared"]["high"], scope["weight_mix"], scope["balearic_share"], fx)

    for name, margin in SCENARIOS.items():
        quote = (_quote_price(cost["cost_blended"], margin, 3) if not lots else
                 sum(lot["prices"][name] * lot["count"] for lot in lots) / count)
        revenue = {key: round(quote * daily * days) for key, daily in bounds.items()}
        contribution = {
            key: round((quote - actual_cost[key]) * daily * days) for key, daily in bounds.items()
        }
        contract_value = {
            key: round(quote * daily * 365 * term["years"]) for key, daily in bounds.items()
        } if term else None
        output["scenarios"][name] = {
            "target_margin": margin, "guardrail": margin_status(margin), "price_eur": quote,
            "actual_margin": round(real_margin(quote, cost["cost_blended"]), 12),
            "annual_revenue_eur": revenue, "annual_contribution_eur": contribution,
            "contract_value_eur": contract_value, "rationale": _RATIONALE[name],
        }
        wrong_quote = _quote_price(declared_cost["cost_blended"], margin, 3)
        actual_margin = real_margin(wrong_quote, cost["cost_blended"])
        output["margin_at_risk"][name] = {
            "declared_tier": declared_tier, "serviceable_tier": tier, "wrong_quote_eur": wrong_quote,
            "real_margin": actual_margin, "guardrail": margin_status(actual_margin),
        }
    return output
