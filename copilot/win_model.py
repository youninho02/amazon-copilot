"""Win probability from a logistic regression fitted on 360 historical opportunities.
5-fold CV AUC about 0.69: a benchmark, not an oracle. Always show comparables next to it.
The feature allowlist excludes outcomes and completed-cycle fields."""
import json
import math
from pathlib import Path
from statistics import median, mode

from copilot.assumptions import is_bd_assumption
from copilot.extract import price_is_only_reason
from copilot.feasibility import _reported, _usable_fact
from copilot.historical import HIST, load_history

MODEL_FEATURES = {
    "geo_fit", "pudo_f", "b2b_f", "weekend_f", "pain_price", "pain_sev", "price_vs", "comp",
}
with (Path(__file__).resolve().parents[1] / "data" / "win_model.json").open(encoding="utf-8") as file:
    M = json.load(file)
if len(M["features"]) != len(M["coef"]) or not set(M["features"]) <= MODEL_FEATURES:
    raise ValueError("The fitted model contains unsupported or mismatched features.")

PREMIUMS = (0, 5, 10, 15, 20)
PREMIUM_WARNING = 15
LABELS = {
    "geo_fit": "Geographic fit", "pudo_f": "Pickup point / locker requirement",
    "b2b_f": "B2B requirement", "weekend_f": "Weekend requirement", "pain_price": "Price as primary pain",
    "pain_sev": "Primary pain severity", "price_vs": "Price premium", "comp": "Competition intensity",
}
_QUESTIONS = {
    "geo_fit": "Can you confirm the covered destination share?",
    "pudo_f": "Does the client require pickup points or lockers?",
    "b2b_f": "Does the client need to serve business-address volume?",
    "weekend_f": "Which weekend pickups, parcel handovers or deliveries are required?",
    "pain_price": "Which delivery problem is the primary reason for changing carriers?",
    "pain_sev": "How severe is the primary pain on the historical 1–5 scale?",
    "comp": "What is the competitive intensity on the historical 1–5 scale?",
    "price_vs": "What is the confirmed premium against a comparable incumbent quote?",
}


def _sigmoid(z):
    return 1 / (1 + math.exp(-z)) if z >= 0 else math.exp(z) / (1 + math.exp(z))


def win_probability(geo_fit, pudo, b2b, weekend, pain_is_price, pain_sev, price_vs_incumbent_pct, comp):
    x = dict(geo_fit=geo_fit, pudo_f=int(pudo), b2b_f=int(b2b), weekend_f=int(weekend), pain_price=int(pain_is_price),
             pain_sev=pain_sev, price_vs=price_vs_incumbent_pct, comp=comp)
    z = M["intercept"] + sum(c * x[f] for f, c in zip(M["features"], M["coef"]))
    return round(_sigmoid(z), 3)

def comparables(industry=None, geo_lo=0, geo_hi=1, intl=None, pain=None):
    industry, intl, pain = (value.strip() if value is not None else None for value in (industry, intl, pain))
    rows = [r for r in load_history(HIST).rows
            if (industry is None or r["industry"] == industry) and geo_lo <= r["geo_fit"] <= geo_hi
            and (intl is None or r["intl"] == intl) and (pain is None or r["pain"] == pain)]
    won = sum(r["outcome"] == "Won" for r in rows)
    return {"n": len(rows), "win_rate": round(won / len(rows), 2) if rows else None, "ids": [r["id"] for r in rows][:15]}


def _row_features(row):
    return {
        "geo_fit": row["geo_fit"], "pudo_f": int(row["pudo"] == "Yes"), "b2b_f": int(row["b2b"] == "Yes"),
        "weekend_f": int(row["weekend"] == "Yes"), "pain_price": int(row["pain"] == "Price / cost"),
        "pain_sev": float(row["pain_sev"]), "price_vs": row["price_vs"], "comp": float(row["comp"]),
    }


def _nearest(history, industry, geo, pains, volume):
    excluded = {flag["id"] for flag in history.oversize_flags}
    use_geo = geo != (0, 1)
    use_volume = volume is not None and volume["low"] > 0
    valid = [row for row in history.rows if not use_volume or row["id"] not in excluded]
    log_volumes = [math.log1p(row["vol_serv"]) for row in valid] if use_volume else []
    volume_scale = max(max(log_volumes) - min(log_volumes), 1e-9) if log_volumes else 1
    used = [label for label, available in (
        ("Industry", industry), ("Geographic fit", use_geo), ("Pain", pains), ("Serviceable volume", use_volume),
    ) if available]
    if not used:
        return [], used

    def distance(row):
        components = []
        if industry:
            components.append(float(row["industry"] != industry))
        if use_geo:
            components.append(max(geo[0] - row["geo_fit"], row["geo_fit"] - geo[1], 0))
        if pains:
            components.append(float(row["pain"] not in pains))
        if use_volume:
            value = math.log1p(row["vol_serv"])
            gap = max(math.log1p(volume["low"]) - value, value - math.log1p(volume["high"]), 0)
            components.append(min(1, gap / volume_scale))
        return sum(components) / len(components)

    matches = sorted(valid, key=lambda row: (distance(row), row["id"]))[:10]
    return [{
        key: row[key] for key in ("id", "industry", "geo_fit", "pain", "outcome", "lost_reason")
    } | {"vol_serv": row["vol_serv"] if row["id"] not in excluded else None} for row in matches], used


def assess_win(profile, scope, reconciliation=None, *, history=None):
    """Model a stated planning case and vary unconfirmed inputs for sensitivity."""
    if scope.get("bid_blocker", {}).get("kind") == "mandatory_lot":
        return {"probability": None, "hold": "Win probability is on hold for the current bundled award.", "follow_ups": []}
    history = load_history() if history is None else history
    geo = (scope["geo_fit"]["low"], scope["geo_fit"]["high"])
    inputs = []

    def evidence(field, name, convert=lambda value: value):
        fact = _reported(field, reconciliation)
        if fact is None or (value := convert(fact.value)) is None:
            return None
        inputs.append({"feature": name, "value": value, "document": fact.source_doc,
                       "section": fact.source_section, "quote": fact.quote})
        return value

    def binary(value):
        return int(value) if isinstance(value, bool) else None

    categories = {}
    for fact in profile.pain_points:
        if _usable_fact(fact):
            categories.setdefault(fact.value.category, []).append(fact)
    price_only = any(price_is_only_reason(fact.quote) for fact in categories.get("Price / cost", ()))
    price_pain = None
    if price_only or set(categories) == {"Price / cost"}:
        price_pain = 1
    elif categories and "Price / cost" not in categories:
        price_pain = 0
    severity = None
    if len(categories) == 1:
        group = next(iter(categories.values()))
        ratings = {fact.value.severity for fact in group}
        if len(ratings) == 1 and None not in ratings:
            severity = group[0].value.severity
            fact = group[0]
            inputs.append({"feature": "pain_sev", "value": severity, "document": fact.source_doc,
                           "section": fact.source_section, "quote": fact.quote})
    if categories:
        for category, group in categories.items():
            fact = group[0]
            inputs.append({"feature": "pain_price", "value": category, "document": fact.source_doc,
                           "section": fact.source_section, "quote": fact.quote})

    known = {
        "pudo_f": evidence(profile.needs_pudo, "pudo_f", binary),
        "b2b_f": evidence(profile.b2b_share, "b2b_f", lambda value: int(value > 0) if value <= 100 else None),
        "weekend_f": evidence(profile.needs_weekend, "weekend_f", binary),
        "pain_price": price_pain,
        "pain_sev": severity,
        "comp": evidence(profile.competitive_intensity, "comp"),
    }
    for source in scope.get("sources", []):
        if source["field"] == "Geography":
            inputs.append({"feature": "geo_fit", "value": f"{geo[0]:.1%}–{geo[1]:.1%}",
                           **{key: source[key] for key in ("document", "section", "quote")}})
    premium = evidence(profile.price_vs_incumbent_pct, "price_vs")
    ranges = {"geo_fit": geo}
    for name, value in known.items():
        ranges[name] = (value, value) if value is not None else (1, 5) if name in ("pain_sev", "comp") else (0, 1)
    coefficients = dict(zip(M["features"], M["coef"]))

    def bounds(model_ranges, premium_bounds):
        values = {**model_ranges, "price_vs": premium_bounds}
        effects = [sorted(coefficients[key] * item for item in values[key]) for key in coefficients]
        low, high = (round(_sigmoid(M["intercept"] + sum(effect[index] for effect in effects)), 3) for index in (0, 1))
        return {"low": low, "high": high}

    unknown = [key for key, (low, high) in ranges.items() if low != high]
    if premium is None:
        unknown.append("price_vs")
    history_features = [_row_features(row) for row in history.rows]
    base_inputs = {"geo_fit": scope.get("base_case", {}).get("geo_fit", sum(geo) / 2)}
    base_assumptions = {}
    for key in coefficients:
        value = premium if key == "price_vs" else known.get(key)
        if key == "geo_fit":
            if key in unknown:
                base_assumptions[key] = "Use the covered share from the feasibility base case."
            continue
        if key == "weekend_f" and value is None and profile.needs_weekend.value == "likely" and profile.needs_weekend.quote:
            value = 1
            base_assumptions[key] = "Treat the cited likely weekend need as required for base-case modeling."
            fact = profile.needs_weekend
            inputs.append({"feature": key, "value": "likely", "document": fact.source_doc,
                           "section": fact.source_section, "quote": fact.quote})
        if value is None:
            observations = [row[key] for row in history_features]
            if key in ("pain_sev", "comp", "price_vs"):
                limits = (1, 5) if key != "price_vs" else (PREMIUMS[0], PREMIUMS[-1])
                value = max(limits[0], min(limits[1], median(observations)))
                base_assumptions[key] = "Use the historical median within the sensitivity bounds."
            else:
                value = mode(observations)
                base_assumptions[key] = "Use the most frequent response in the historical deals."
        base_inputs[key] = value

    def base_probability(values):
        return bounds({key: (value, value) for key, value in values.items()}, (values["price_vs"],) * 2)["low"]
    drivers = []
    for name, coefficient in coefficients.items():
        observed = [row[name] for row in history_features]
        change = abs(coefficient) * (max(observed) - min(observed))
        drivers.append({"feature": name, "direction": "raises" if coefficient > 0 else "lowers" if coefficient < 0 else "neutral",
                        "log_odds_span": change})
    matches, dimensions = _nearest(history, evidence(profile.sector_match, "industry"), geo, categories, scope["serviceable"])
    premium_bounds = (premium, premium) if premium is not None else (PREMIUMS[0], PREMIUMS[-1])
    follow_ups = [_QUESTIONS[key] for key in unknown]
    clean_ranges = {**ranges, "geo_fit": (1, 1), "pudo_f": (0, 0), "b2b_f": (0, 0)}
    eligible = scope["serviceable"]
    clean_lot = None
    if scope.get("offer", {}).get("lot") and eligible and eligible["low"] > 0 and clean_ranges != ranges:
        clean_lot = {
            "probability": bounds(clean_ranges, premium_bounds),
            "base_probability": base_probability({**base_inputs, "geo_fit": 1, "pudo_f": 0, "b2b_f": 0}),
            "assumption": "The buyer accepts a separate lot for eligible B2C home delivery, with covered destinations and no locker or B2B requirement.",
            "follow_up": "Will the buyer accept a separate award for the eligible home-delivery lot?",
        }
        follow_ups.append(clean_lot["follow_up"])
    return {
        "probability": bounds(ranges, premium_bounds), "clean_lot": clean_lot,
        "base_probability": base_probability(base_inputs), "base_inputs": base_inputs,
        "base_assumptions": [{"feature": key, "reason": text, "follow_up": _QUESTIONS[key]}
                             for key, text in base_assumptions.items()],
        "premium": premium, "premium_is_assumption": premium is None or is_bd_assumption(profile.price_vs_incumbent_pct),
        "premium_warning": premium is not None and premium > PREMIUM_WARNING,
        "price_pain_warning": known["pain_price"] == 1,
        "sensitivity": [{"premium": value, "warning": value > PREMIUM_WARNING, **bounds(ranges, (value, value))} for value in PREMIUMS],
        "unconfirmed_inputs": unknown, "follow_ups": follow_ups, "sources": inputs,
        "drivers": sorted(drivers, key=lambda item: (-item["log_odds_span"], item["feature"])),
        "comparables": matches, "matching_dimensions": dimensions,
    }


def backtest(history):
    """Refit the existing eight-feature specification per fold and calibrate held-out predictions."""
    import numpy as np
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import accuracy_score, roc_auc_score
    from sklearn.model_selection import StratifiedKFold

    rows = [_row_features(row) for row in history.rows]
    x = np.array([[row[key] for key in M["features"]] for row in rows])
    y = np.array([int(row["outcome"] == "Won") for row in history.rows])
    held_out = np.empty(len(y))
    folds = []
    for fold, (train, test) in enumerate(StratifiedKFold(n_splits=5).split(x, y), 1):
        model = LogisticRegression(max_iter=2000).fit(x[train], y[train])
        predicted = model.predict_proba(x[test])[:, 1]
        held_out[test] = predicted
        folds.append({"fold": fold, "auc": float(roc_auc_score(y[test], predicted)),
                      "accuracy": float(accuracy_score(y[test], predicted >= .5))})

    calibration = []
    for index in range(5):
        low, high = index / 5, (index + 1) / 5
        mask = (held_out >= low) & (held_out < high if index < 4 else held_out <= high)
        count = int(mask.sum())
        calibration.append({"band": f"{low:.0%}–{high:.0%}", "count": count,
                            "predicted": float(held_out[mask].mean()) if count else None,
                            "observed": float(y[mask].mean()) if count else None})
    return {"auc": float(np.mean([fold["auc"] for fold in folds])),
            "accuracy": float(np.mean([fold["accuracy"] for fold in folds])),
            "folds": folds, "calibration": calibration, "n": len(y), "date_granularity": "year"}
