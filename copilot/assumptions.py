"""Apply BD scenario inputs without altering extracted evidence."""

import json
import math

from copilot.extract import OpportunityEvidence, _daily_volume, _follow_up_questions


BD_SOURCE = "BD assumption (scenario input)"
FIELDS = ("daily_volume_total", "geo_split", "weight_mix", "dimension_mix", "price_vs_incumbent_pct", "fx", *(
    field for field in OpportunityEvidence.model_fields
    if field not in {"geo_split", "weight_mix", "dimension_mix", "price_vs_incumbent_pct"}
))
MIX_FIELDS = {"geo_split", "weight_mix", "dimension_mix"}


def is_bd_assumption(fact):
    return fact.status == "assumption" and fact.source_doc == BD_SOURCE


def _positive_number(value):
    return type(value) in (int, float) and math.isfinite(value) and value > 0


def _observation(field, value):
    label = field.replace("_", " ")
    return {"value": value, "status": "assumption", "source_doc": BD_SOURCE, "source_section": label,
            "quote": json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value,
            "confidence": None, "follow_up_question": f"Can you confirm the BD scenario input for {label}?"}


def apply_overrides(profile, overrides):
    if not overrides:
        return profile
    fields = profile.model_dump(mode="json")
    for field, value in overrides.items():
        if field not in FIELDS or value is None:
            raise ValueError("Enter a supported value or restore the original input.")
        if field == "fx":
            if not _positive_number(value):
                raise ValueError("Enter a positive, finite USD-per-EUR rate.")
            continue
        if field == "daily_volume_total":
            if _positive_number(value):
                value = {"point": value, "low": None, "high": None}
            elif (isinstance(value, dict) and set(value) == {"low", "high"}
                  and all(_positive_number(amount) for amount in value.values()) and value["low"] <= value["high"]):
                value = {"point": None, **value}
            else:
                raise ValueError('Enter positive parcels/day or a range like {"low": 2500, "high": 3000}.')
            value["conversion"] = "BD scenario entered in parcels per day"
        if field in {"b2b_share", "returns_share"} and (type(value) not in (int, float) or not 0 <= value <= 100):
            raise ValueError("Enter a percentage between 0 and 100.")
        if isinstance(fields[field], list):
            if not isinstance(value, list) or not value or any(row is None for row in value):
                raise ValueError("Enter a list containing at least one row.")
            fields[field] = [_observation(field, row) for row in value]
        else:
            original = fields[field]
            entry = _observation(field, value)
            primary = {key: item for key, item in original.items() if key != "alternatives"}
            entry["alternatives"] = [primary, *original["alternatives"]] if primary["value"] is not None else original["alternatives"]
            fields[field] = entry

    updated = type(profile).model_validate_json(json.dumps(fields, allow_nan=False))
    for field in MIX_FIELDS & overrides.keys():
        values = [row.value for row in getattr(updated, field)]
        labels = [row.label.strip().casefold() for row in values if row is not None]
        if len(labels) != len(values) or "" in labels or len(set(labels)) != len(labels) or any(
            row.share_pct is None for row in values
        ) or sum(row.share_pct for row in values) > 100.00001:
            raise ValueError("Mix rows need unique labels and percentages adding up to at most 100%.")
    if "declared_volume" in overrides and "daily_volume_total" not in overrides:
        daily = _daily_volume(updated.declared_volume)
        if daily.value is None or (daily.value.point is None and (daily.value.low is None or daily.value.high is None
                                                                 or daily.value.low > daily.value.high)):
            raise ValueError("Enter a complete volume and period, with an ordered range if applicable.")
        updated.daily_volume_total = updated.daily_volume_total.model_copy(update={
            **daily.model_dump(exclude={"value", "status"}), "status": "assumption", "value": daily.value,
        })
    updated.follow_up_questions = _follow_up_questions({
        field: getattr(updated, field) for field in (*OpportunityEvidence.model_fields, "daily_volume_total", "table_issues")
    })
    if "fx" in overrides:
        updated.follow_up_questions.append("Can Finance confirm the BD's USD-per-EUR scenario rate?")
    return updated


def provisional_verdict(scope, pricing, risk, *, score=None):
    """Decide the verdict from verified inputs, independently of generated strategy."""
    from copilot.pricing import GUARDRAILS

    if scope.get("read_questions"):
        return "NURTURE"
    margins = [item["actual_margin"] for item in pricing["scenarios"].values()]
    if score and score.get("margin") is not None:
        margins.append(score["margin"])
    if scope.get("bid_blocker") or pricing.get("bid_blocker") or risk.get("auto_no_go") or any(round(value, 12) < GUARDRAILS["auto_no_go_below"]
                                                                  for value in margins):
        return "NO-GO"
    if scope.get("missing_core"):
        return "NURTURE"
    if scope["serviceable"] is not None and scope["serviceable"]["high"] == 0:
        return "NO-GO"
    if scope.get("base_case", {}).get("apparel_proxy") and scope["offer"]["lot"] and pricing.get("base_case"):
        return "GO"
    if "missing_core" in scope:
        if not scope["offer"]["lot"]:
            return "NO-GO"
    elif not scope["offer"]["lot"] or not any(item["actual_margin"] >= GUARDRAILS["minimum"]
                                            for item in pricing["scenarios"].values()) or any(
        rule["id"] == "deadlines" and rule["value"] for rule in risk.get("rules", ())
    ):
        return "NURTURE"
    fit = next((rule["value"] for rule in risk.get("rules", ()) if rule["id"] == "out_of_scope"), None)
    excluded = scope.get("geo_fit", {}).get("high", 1) < 1 or scope.get("oversized_share", {}).get("low", 0) > 0
    conditional_lot = scope.get("provisional_sizing") and not scope.get("count_evidence")
    return "GO PARTIAL" if scope["not_served_regions"] or conditional_lot or excluded or (fit and fit["low"] > 0) else "GO"
