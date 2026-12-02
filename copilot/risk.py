"""Cited, rule-based risk scoring on a 0–100 scale."""

import re
import unicodedata
from statistics import mean

from copilot.assumptions import BD_SOURCE, is_bd_assumption
from copilot.extract import OpportunityEvidence
from copilot.feasibility import _has_source, _reported, service_fit_bounds
from copilot.pricing import GUARDRAILS, margin_status, real_margin
from copilot.win_model import PREMIUM_WARNING


CATEGORIES = ("Operational", "Commercial", "Financial")
LEVEL_THRESHOLDS = (33, 67)
_PEAK_CAP = 5
_CONTRADICTION_CAP = 3
_RULES = {
    "out_of_scope": ("Operational", "Out-of-scope share", "out-of-scope share"),
    "peak": ("Operational", "Peak multiplier", "peak multiplier"),
    "oversized": ("Operational", "Oversized share", "oversized share"),
    "capacity": ("Operational", "Peak capacity evidence", "no capacity data"),
    "competition": ("Commercial", "Competitive intensity", "competitive intensity"),
    "premium": ("Commercial", "Price premium", "price premium above 15%"),
    "stakeholders": ("Commercial", "Conflicting stakeholders", "conflicting stakeholders"),
    "contradictions": ("Commercial", "Verified contradictions", "number of contradictions"),
    "deadlines": ("Commercial", "Passed deadlines", "passed deadlines"),
    "margin": ("Financial", "Margin headroom", "margin headroom vs 13% and 9%"),
    "payment": ("Financial", "Payment terms", "payment terms over 30 days"),
    "liability": ("Financial", "Liability terms", "liability above LOTT"),
    "cash": ("Financial", "Client cash risk", "client cash risk"),
    "assumptions": ("Financial", "Profile assumptions", "share of profile fields that are assumptions"),
}
_PAYMENT_DAYS = re.compile(r"\b(?:net\s*[-–]?\s*(\d+)|(\d+)\s+(?:(?:calendar|business|working)\s+)?days?)\b", re.I)
_EXPANDED_LIABILITY = re.compile(
    r"declared commercial value|full (?:declared |commercial |replacement )?value|"
    r"replacement value|unlimited liability|above (?:the )?LOTT|beyond (?:the )?LOTT", re.I,
)
_LOTT_BASIS = re.compile(
    r"(?:in accordance with|limited to|subject to|under|per)\s+(?:the\s+)?(?:Spanish\s+)?LOTT|LOTT only", re.I,
)


def _citation(document, section, quote):
    return {"document": document, "section": section, "quote": quote}


def _source(fact):
    return _citation(fact.source_doc, fact.source_section, fact.quote)


def _fact_sources(*facts):
    return [_source(fact) for fact in facts if fact is not None and fact.source_doc and fact.source_section and fact.quote]


def _range(low, high):
    return {"low": low, "high": high}


def _level(points):
    low, high = LEVEL_THRESHOLDS
    return "Low" if points < low else "Medium" if points < high else "High"


def _level_range(points):
    low, high = (_level(points[key]) for key in ("low", "high"))
    return low if low == high else f"{low}–{high}"


def _percent(points):
    low, high = (f"{points[key]:.1%}" for key in ("low", "high"))
    return low if low == high else f"{low}–{high}"


def _person(text):
    return " ".join(re.findall(r"\w+", unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().casefold()))


def _stakeholder_conflicts(profile, conflicts):
    people = {_person(fact.value.name): _person(fact.value.role or "")
              for fact in profile.decision_makers if _has_source(fact)}

    def person_known(who):
        actor = _person(who)
        candidates = [
            name for name, role in people.items() if actor and (
                actor == name or actor == role or (" " not in actor and actor in name.split())
            )
        ]
        return candidates[0] if len(candidates) == 1 else None

    found = []
    unresolved = False
    for conflict in conflicts:
        actors = [person_known(statement.who) for statement in conflict.statements]
        if len(set(actors) - {None}) >= 2:
            found.append(conflict)
        elif None in actors:
            unresolved = True
    return found, unresolved


def _conflict_sources(conflicts):
    return [_source(statement) for conflict in conflicts for statement in conflict.statements]


def _payment_days(quote):
    if re.search(r"due on receipt|payable immediately", quote, re.I):
        return 0
    values = {int(match[1] or match[2]) for match in _PAYMENT_DAYS.finditer(quote)}
    return next(iter(values)) if len(values) == 1 else None


def _margin_points(margin, no_go, floor, target):
    if margin <= no_go:
        return 100
    if margin < floor:
        return 50 + 50 * (floor - margin) / (floor - no_go)
    return 50 * max(0, (target - margin) / (target - floor))


def assess_risk(profile, scope, pricing, checks, reconciliation=None, *, win=None):
    """Assess risk for planning inputs and retain conditional rule bounds."""
    rules = []
    base_scope = scope.get("base_case", {})
    win_inputs = (win or {}).get("base_inputs", {})
    base_fit = base_scope.get("service_fit")
    base_oversize = base_scope.get("oversized_share")
    base_balanced = pricing.get("base_case", {}).get("scenarios", {}).get("balanced", {})
    base_margin = base_balanced.get("actual_margin")
    base_overrides = {
        "out_of_scope": (100 * (1 - base_fit), "Use the base-case share outside the proposed offer.") if base_fit is not None else None,
        "oversized": (100 * base_oversize, "Use the base-case weight and dimension eligibility.") if base_oversize is not None else None,
        "competition": ((win_inputs["comp"] - 1) * 25, "Use the win model’s base-case competition rating.") if "comp" in win_inputs else None,
        "premium": (100 * int(win_inputs["price_vs"] > PREMIUM_WARNING), "Use the win model’s base-case price premium.") if "price_vs" in win_inputs else None,
        "margin": (_margin_points(base_margin, GUARDRAILS["auto_no_go_below"], GUARDRAILS["minimum"], GUARDRAILS["target"]),
                   "Use the indicative balanced margin for planning.") if base_margin is not None else None,
    }

    def selected(name):
        return _reported(getattr(profile, name), reconciliation)

    def scope_sources(*fields):
        return [_citation(item["document"], item["section"], item["quote"])
                for item in scope["sources"] if item["field"] in fields]

    def rule(key, value, points, reason, sources=(), follow_up=None, *, status=None, guardrail=None):
        category, name, policy = _RULES[key]
        score = _range(0, 100) if points is None else points if isinstance(points, dict) else _range(points, points)
        if status is None:
            status = "Unconfirmed" if points is None else "Conditional" if score["low"] != score["high"] else "Assessed"
        policy_source = _citation("CODEX_PROMPTS.md", "Step 10 · Risk score", policy)
        citations = list(sources) or [policy_source]
        if any(source["document"] == BD_SOURCE for source in citations):
            status = "Assumption · changed by BD"
            follow_up = follow_up or f"Can the owner confirm the inputs for {name.lower()}?"
        base_points, base_basis = base_overrides.get(key) or (
            mean(score.values()), "Use the midpoint of the unresolved rule points."
        )
        is_conditional = score["low"] != score["high"]
        rules.append({
            "id": key, "category": category, "name": name, "value": value, "points": score,
            "status": status, "reason": reason, "sources": list({tuple(source.items()): source for source in citations}.values()),
            "follow_up": follow_up, "guardrail": guardrail,
            "base_points": round(base_points if is_conditional else score["low"], 6),
            "base_basis": base_basis if is_conditional else None,
        })

    fit = service_fit_bounds(scope)
    if fit is None and scope["geo_fit"]["high"] < 1:
        outside = _range(1 - scope["geo_fit"]["high"], 1)
    else:
        outside = _range(1 - fit["high"], 1 - fit["low"]) if fit else None
    if outside == _range(0, 1):
        outside = None
    rule("out_of_scope", outside, {key: 100 * value for key, value in outside.items()} if outside else None,
         f"{_percent(outside)} of requested parcels may fall outside the serviceable scope." if outside
         else "The requested and serviceable parcel volumes are unconfirmed.",
         scope_sources("Declared parcel volume", "Geography", "Weight profile", "Parcel dimensions", "B2B share", "Returns share"),
         "Can the client confirm the covered lane and parcel mix, including how returns are counted?" if not outside or outside["low"] != outside["high"] else None)

    peak = selected("peak_multiplier")
    multiplier = peak.value if peak is not None and peak.value > 0 else None
    rule("peak", multiplier, 100 * min(1, max(0, (multiplier - 1) / (_PEAK_CAP - 1))) if multiplier is not None else None,
         f"The reported peak is {multiplier:g}× baseline. The scale runs from 0 points at 1× to 100 at {_PEAK_CAP}×."
         if multiplier is not None else "The peak-to-baseline multiplier is unconfirmed.", _fact_sources(peak),
         "What peak-day parcel count and daily baseline can Operations use?" if multiplier is None or multiplier > 1 else None)

    oversized = scope["oversized_share"]
    if oversized == _range(0, 1):
        oversized = None
    rule("oversized", oversized, {key: 100 * value for key, value in oversized.items()} if oversized else None,
         f"{_percent(oversized)} may exceed the weight or dimension limits. The range allows for overlap."
         if oversized else "The share above the weight or dimension limits is unconfirmed.",
         scope_sources("Weight profile", "Parcel dimensions"),
         "Can the client confirm the joint share above 15 kg or 80 × 80 × 60 cm?"
         if not oversized or oversized["low"] != oversized["high"] else None)

    capacity = selected("capacity_confirmed")
    confirmed = capacity.value if capacity is not None else None
    rule("capacity", confirmed, 0 if confirmed else 100,
         f"The BD scenario assumes peak capacity is {'available' if confirmed else 'insufficient'}."
         if capacity is not None and is_bd_assumption(capacity) else
         "Carrier Operations confirms capacity for the proposed peak." if confirmed is True else
         "Carrier Operations reports a capacity shortfall." if confirmed is False else
         "Capacity evidence for these lanes and peak volumes is missing. This evidence gap carries 100 rule points.",
         _fact_sources(capacity) or [
             _citation("CONTEXT.md", "Service (Service Description)", "peak track record numbers"),
         ], "Can Operations confirm peak capacity for the proposed lanes and daily parcel counts?"
         if confirmed is not True else None, status="Evidence gap" if confirmed is None else None)

    competition = selected("competitive_intensity")
    rating = competition.value if competition is not None else None
    rule("competition", rating, (rating - 1) * 25 if rating is not None else None,
         f"The bid is rated {rating}/5 for competition. Ratings 1 and 5 map to 0 and 100 points."
         if rating is not None else "The competitive intensity rating is unconfirmed.",
         _fact_sources(competition), "How does the bid rate on the historical 1–5 competition scale?"
         if rating is None else None)

    premium = selected("price_vs_incumbent_pct")
    premium_pct = premium.value if premium is not None else None
    premium_high = premium_pct is not None and premium_pct > PREMIUM_WARNING
    rule("premium", premium_pct, 100 * int(premium_high) if premium_pct is not None else None,
         f"The reported premium is {premium_pct:g}%. The warning threshold is above {PREMIUM_WARNING}%."
         if premium_pct is not None else "The comparable incumbent premium is unconfirmed.",
         _fact_sources(premium), "Can you confirm the like-for-like incumbent rate and proposed premium?"
         if premium_pct is None or premium_high else None)

    conflicts = reconciliation.contradictions if reconciliation is not None else []
    rejected = reconciliation.unverified_contradictions if reconciliation is not None else 0
    stakeholder_conflicts, unidentified = _stakeholder_conflicts(profile, conflicts)
    fighting = True if stakeholder_conflicts else None if reconciliation is None or rejected or unidentified else False
    rule("stakeholders", fighting, 100 * int(fighting) if fighting is not None else None,
         "Cited decision makers hold conflicting positions." if fighting is True else
         "The reconciliation found no verified disagreement between named decision makers." if fighting is False else
         "Decision-maker alignment is unconfirmed.", _conflict_sources(stakeholder_conflicts or conflicts),
         (stakeholder_conflicts[0].follow_up_question if stakeholder_conflicts else
          "Can the named decision makers confirm which requirements are mandatory?") if fighting is not False else None)

    count = len(conflicts) if reconciliation is not None else None
    contradiction_points = _range(
        100 * min(count / _CONTRADICTION_CAP, 1), 100 * min((count + rejected) / _CONTRADICTION_CAP, 1),
    ) if count is not None else None
    reason = (
        f"{count} verified contradictions. The count reaches 100 points at {_CONTRADICTION_CAP}."
        if count is not None else "The contradiction review is pending."
    )
    if rejected:
        reason += f" {rejected} unverified candidates affect only the upper bound."
    rule("contradictions", count, contradiction_points, reason, _conflict_sources(conflicts),
         "Can the client confirm the unresolved evidence and requirements?" if count is None or count or rejected else None)

    dates = [item for item in checks.date_findings if item.kind == "deadline"]
    scenario_dates = [fact for fact in profile.deadlines if is_bd_assumption(fact) and fact.value.iso_date is not None]
    if scenario_dates:
        passed_count = sum(fact.value.iso_date < checks.as_of for fact in scenario_dates)
        date_count, date_sources, date_basis = len(scenario_dates), _fact_sources(*scenario_dates), "BD scenario deadlines"
    else:
        passed = [item for item in dates if item.status == "passed"]
        passed_count = len(passed)
        date_count, date_sources, date_basis = len(dates), [_source(item.source) for item in (passed or dates)], "cited deadline findings"
    rule("deadlines", passed_count if date_count else None, 100 * int(bool(passed_count)) if date_count else None,
         f"{passed_count} of {date_count} {date_basis} had passed as of {checks.as_of.isoformat()}."
         if date_count else "The opportunity timeline has no verified deadline.", date_sources,
         "Can the client confirm which deadlines moved and whether the opportunity remains open?" if passed_count else
         "What are the confirmed submission, award and start dates?" if not date_count else None)

    balanced = pricing["scenarios"].get("balanced")
    margin = round(real_margin(balanced["price_eur"], pricing["cost"]["cost_blended"]), 12) if balanced else None
    no_go, floor, target = (GUARDRAILS[key] for key in ("auto_no_go_below", "minimum", "target"))
    guardrail = margin_status(margin) if margin is not None else None
    margin_points = _margin_points(margin, no_go, floor, target) if margin is not None else None
    margin_policy = _citation(
        "CONTEXT.md", "Pricing (Pricing Workbook)",
        "target contribution margin 21%, minimum 13%, VP approval below 13%, automatic no-go below 9%",
    )
    rule("margin", margin, margin_points,
         f"The balanced contribution margin is {margin:.2%}. Margin risk is 100 points at {no_go:.0%}, "
         f"50 at {floor:.0%}, and 0 at the {target:.0%} target. Guardrail · {guardrail}." if margin is not None else
         "A supported balanced price and cost are needed to measure margin headroom.",
         [margin_policy, *scope_sources("Weight profile", "Geography")] if margin is not None else [margin_policy],
         "Can Finance confirm the eligible parcel mix, unit costs and proposed price?"
         if margin is None or margin < floor else None, guardrail=guardrail)

    payment = selected("payment_terms")
    days = _payment_days(payment.quote) if payment is not None else None
    rule("payment", days, 100 * int(days > 30) if days is not None else None,
         f"The source states {days} days. Terms above 30 days carry 100 rule points." if days is not None else
         "The payment period in days is unconfirmed.", _fact_sources(payment),
         "Can Finance confirm the payment period, day convention, and working-capital exposure?"
         if days is None or days > 30 else None)

    liability = selected("liability_terms")
    above_lott = None
    if liability is not None:
        if _EXPANDED_LIABILITY.search(liability.quote):
            above_lott = True
        elif _LOTT_BASIS.search(liability.quote):
            above_lott = False
    rule("liability", above_lott, 100 * int(above_lott) if above_lott is not None else None,
         "The quoted clause requests broader compensation than the stated LOTT basis may allow." if above_lott is True else
         "The quoted clause identifies LOTT as its liability basis." if above_lott is False else
         "The requested compensation basis is unconfirmed.",
         [*_fact_sources(liability), _citation("CONTEXT.md", "Service (Service Description)", "Liability per Spanish LOTT.")],
         "Can Legal confirm the clause against the LOTT basis and identify any additional exposure?"
         if above_lott is not False else None)

    cash = selected("client_cash_risk")
    cash_risk = cash.value if cash is not None else None
    rule("cash", cash_risk, 100 * int(cash_risk) if cash_risk is not None else None,
         f"The BD scenario assumes {'liquidity pressure' if cash_risk else 'financial stability'}."
         if cash is not None and is_bd_assumption(cash) else
         "The source reports liquidity or payment pressure. Credit exposure needs verification." if cash_risk is True else
         "The cited evidence reports a positive credit assessment or financial stability." if cash_risk is False else
         "The client’s cash position and credit exposure are unconfirmed.", _fact_sources(cash),
         "Can Finance verify the customer’s liquidity, payment history and appropriate credit terms?"
         if cash_risk is not False else None)

    profile_fields = list(OpportunityEvidence.model_fields)
    assumed = []
    for name in profile_fields:
        field = getattr(profile, name)
        observations = field if isinstance(field, list) else [field, *field.alternatives]
        if name == "declared_volume" and is_bd_assumption(profile.daily_volume_total):
            observations = [*observations, profile.daily_volume_total]
        assumed_facts = [fact for fact in observations if fact.status == "assumption"]
        if assumed_facts:
            assumed.append((name, assumed_facts))
    share = len(assumed) / len(profile_fields)
    rule("assumptions", share, 100 * share,
         f"{len(assumed)} of {len(profile_fields)} profile fields contain an explicit assumption."
         + (" Fields to confirm · " + ", ".join(name.replace("_", " ") for name, _ in assumed) + "." if assumed else ""),
         _fact_sources(*(fact for _, facts in assumed for fact in facts)),
         next((fact.follow_up_question for _, facts in assumed for fact in facts if fact.follow_up_question),
              "Which profile assumptions can be replaced with cited observations?" if assumed else None))

    category_means = {
        category: {bound: mean(rule["points"][bound] for rule in rules if rule["category"] == category)
                   for bound in ("low", "high")} for category in CATEGORIES
    }
    sub_scores = {category: {bound: round(value, 2) for bound, value in points.items()}
                  for category, points in category_means.items()}
    score = {bound: round(mean(points[bound] for points in category_means.values()), 2) for bound in ("low", "high")}
    base_sub_scores = {category: mean(rule["base_points"] for rule in rules if rule["category"] == category)
                       for category in CATEGORIES}
    base_score = round(mean(base_sub_scores.values()), 2)
    return {
        "score": score, "level": _level_range(score), "sub_scores": sub_scores,
        "base_score": base_score, "base_level": _level(base_score),
        "base_sub_scores": {key: round(value, 2) for key, value in base_sub_scores.items()},
        "sub_levels": {category: _level_range(points) for category, points in sub_scores.items()},
        "rules": rules, "auto_no_go": guardrail == "AUTO NO-GO",
        "follow_up_questions": list(dict.fromkeys(item["follow_up"] for item in rules if item["follow_up"])),
    }
