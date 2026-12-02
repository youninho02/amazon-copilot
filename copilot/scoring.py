"""Deterministic opportunity score on a 0–100 scale."""

import math

from copilot.feasibility import service_fit_bounds
from copilot.pricing import GUARDRAILS, benchmark_annual_revenue, real_margin


WEIGHTS = {
    "Serviceable revenue": 30, "Win probability": 25, "Margin headroom": 25, "Service fit": 20,
}
FORMULA = (
    "Score = 30 × log-scaled serviceable revenue + 25 × win probability "
    "+ 25 × normalized margin headroom above 13% + 20 × service fit"
)


def historical_revenue_reference(history):
    """Reprice eligible historical volumes using their observed average weights."""
    excluded = {item["id"] for item in history.oversize_flags}
    revenues = []
    for row in history.rows:
        if row["id"] not in excluded:
            revenue = benchmark_annual_revenue(row["vol_serv"], float(row["avg_w"]))
            if revenue is not None:
                revenues.append(revenue)
    if not revenues:
        return None
    return {"low": min(revenues), "high": max(revenues), "count": len(revenues)}


def _clamp(value):
    return max(0, min(1, value))


def opportunity_score(scope, pricing, win, reference):
    """Score the planning case and retain uncertainty for each weighted component."""
    components = []

    def add(name, values, base, basis):
        weight = WEIGHTS[name]
        points = {key: _clamp(value) * weight for key, value in values.items()} if values is not None else None
        if base is None:
            base = sum(values.values()) / 2 if values is not None else 0
        components.append({"name": name, "weight": weight, "points": points, "base_points": _clamp(base) * weight,
                           "basis": basis if values is not None else f"{basis} Unavailable components receive zero base points pending evidence."})

    balanced = pricing["scenarios"].get("balanced")
    base_pricing = pricing.get("base_case", {})
    base_balanced = base_pricing.get("scenarios", {}).get("balanced", {})
    revenue = (balanced or base_balanced).get("annual_revenue_eur")
    scaled = scaled_base = None
    if reference and reference["high"] > reference["low"]:
        minimum, maximum = math.log1p(reference["low"]), math.log1p(reference["high"])

        def scale(value):
            return (math.log1p(value) - minimum) / (maximum - minimum)

        if revenue is not None:
            scaled = {key: scale(value) for key, value in revenue.items()}
        if base_balanced:
            scaled_base = scale(base_balanced["base_annual_revenue_eur"])
    add("Serviceable revenue", scaled, scaled_base, "Balanced annual revenue mapped between the log-scaled historical minimum and maximum.")
    add("Win probability", win["probability"], win.get("base_probability"), "The model estimate and sensitivity from Win Probability.")

    floor, target = GUARDRAILS["minimum"], GUARDRAILS["target"]
    margin = real_margin(balanced["price_eur"], pricing["cost"]["cost_blended"]) if balanced else None
    headroom = (margin - floor) / (target - floor) if margin is not None else None
    base_margin = base_balanced.get("actual_margin", margin)
    base_headroom = (base_margin - floor) / (target - floor) if base_margin is not None else None
    margin_basis = f"Balanced margin at the pricing basis. {floor:.0%} earns zero points and {target:.0%} earns full points."
    if base_pricing.get("indicative"):
        margin_basis += " The base uses the indicative mix. Margin sensitivity spans the rule’s full points until verified."
    margin_bounds = {"low": headroom, "high": headroom} if headroom is not None else {"low": 0, "high": 1} if base_pricing.get("indicative") else None
    add("Margin headroom", margin_bounds, base_headroom, margin_basis)

    add("Service fit", service_fit_bounds(scope), scope.get("base_case", {}).get("service_fit"),
        "Serviceable parcels divided by requested parcels, including quantified separate returns.")

    score = None
    if all(component["points"] is not None for component in components):
        score = {key: round(sum(component["points"][key] for component in components), 2)
                 for key in ("low", "high")}
    sensitivity = score or {key: round(sum((item["points"] or {"low": 0, "high": item["weight"]})[key]
                                           for item in components), 2) for key in ("low", "high")}
    return {"score": score, "base_score": round(sum(item["base_points"] for item in components), 2),
            "sensitivity": sensitivity, "indicative": base_pricing.get("indicative", False),
            "components": components, "formula": FORMULA, "reference": reference, "margin": margin}
