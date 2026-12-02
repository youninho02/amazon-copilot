"""Deterministic opportunity ranking and a numbers-only explanation."""

import json

from copilot.extract import StrictModel
from copilot.llm import generate_structured
from copilot.strategist import _numeric_tokens


class RankingExplanation(StrictModel):
    text: str


_INSTRUCTIONS = """
Explain this opportunity ranking in two short sentences. Refer to opportunities only by their supplied rank.
Use only the supplied numerical data and the meaning of its field names. Explain the base-case ranking and
preserve the distinction between base values and contribution sensitivity. Preserve percentage units.
Do not calculate or introduce numbers, causal claims, names, targets, dates or external evidence.
""".strip()


def snapshot(name, verdict, score, pricing, win, risk, *, strategy=None, scope=None):
    """Keep the most recent evaluated state for one opportunity."""
    base_pricing = pricing.get("base_case", {})
    base_balanced = base_pricing.get("scenarios", {}).get("balanced", {})
    balanced = pricing["scenarios"].get("balanced") or base_balanced
    revenue, margin = balanced.get("annual_revenue_eur"), balanced.get("actual_margin")
    probability = win["probability"]
    expected = None
    if revenue is not None and probability is not None and margin is not None:
        endpoints = [amount * odds * margin for amount in revenue.values() for odds in probability.values()]
        expected = {"low": min(endpoints), "high": max(endpoints)}
    base_revenue = base_balanced.get("base_annual_revenue_eur")
    base_probability = win.get("base_probability")
    base_expected = base_revenue * base_probability * margin if None not in (base_revenue, base_probability, margin) else (
        sum(expected.values()) / 2 if expected else None
    )

    candidates = [rule for rule in risk["rules"] if rule["points"]["high"] > 0]
    main = max(candidates, key=lambda rule: (rule.get("base_points", rule["points"]["low"]), rule["points"]["high"]), default=None)
    if risk.get("auto_no_go"):
        main = next((rule for rule in candidates if rule["id"] == "margin"), main)
    action = ""
    if strategy is not None and strategy.follow_ups:
        action = strategy.follow_ups[0].action
    if not action and main:
        action = main["follow_up"]
    if not action:
        questions = pricing.get("follow_ups", []) + (scope or {}).get("follow_ups", []) + win.get("follow_ups", [])
        action = next(iter(questions), "Review the evidence and agree the next client action.")
    return {"name": name, "verdict": verdict, "score": score["score"], "risk_level": risk["level"], "revenue": revenue,
            "probability": probability, "margin": margin, "expected": expected,
            "base_expected": base_expected, "base_revenue": base_revenue, "base_probability": base_probability,
            "base_score": score.get("base_score"), "base_risk_level": risk.get("base_level"),
            "indicative": base_pricing.get("indicative", False),
            "main_risk": main["name"] if main else "—", "next_action": action}


def rank_entries(entries):
    """Sort by the base case and keep unpriced entries visible."""
    ranked, pending = [], []
    for row in entries:
        (pending if row["expected"] is None else ranked).append(row)
    ranked.sort(key=lambda row: -row["base_expected"])
    return [dict(row, rank=index) for index, row in enumerate(ranked, 1)] + [dict(row, rank=None) for row in pending]


def ranking_metrics(rows):
    """Project only the rounded numeric metrics visible in the ranking table."""
    return [
        {"rank": row["rank"], "contribution_sensitivity_eur": {k: round(v) for k, v in row["expected"].items()},
         "base_contribution_eur": round(row["base_expected"]), "base_revenue_eur": row["base_revenue"],
         "base_win_probability_pct": round(row["base_probability"] * 100, 1) if row["base_probability"] is not None else None,
         "balanced_margin_pct": round(row["margin"] * 100, 1), "base_opportunity_score": row["base_score"]}
        for row in rows if row["rank"] is not None
    ]


def explain_ranking(metrics):
    """Reject new numbers and retry without passing the rejected draft back to the model."""
    allowed = set()
    for row in metrics:
        for field, cell in row.items():
            values = cell.values() if isinstance(cell, dict) else [cell]
            unit = "%" if field.endswith("_pct") else ""
            allowed.update((number, unit) for value in values if value is not None for number, _ in _numeric_tokens(value))
    input_text = json.dumps(metrics, ensure_ascii=False, allow_nan=False)
    for attempt in range(3):
        instructions = _INSTRUCTIONS if not attempt else f"{_INSTRUCTIONS}\nRewrite attempt {attempt}. Keep it brief and use only supplied numbers."
        reply = generate_structured(instructions, input_text, RankingExplanation)
        text = reply.text.strip()
        if 0 < len(text) <= 360 and not set(_numeric_tokens(text)) - allowed:
            return text
    raise ValueError("The ranking explanation could not be validated. Try generating it again.")
