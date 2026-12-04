"""Historical comparisons for display only. They are separate from the win calculation."""

from copilot.historical import load_history


CAUTION = "Few comparable wins in our history - treat the win estimate with caution."
METHOD = (
    "A deal must match at least 3 of 4 checks. The share in our delivery area must be within 15 percentage points "
    "and daily parcel volume must be between half and twice as large. The other checks are the same industry "
    "and at least one of the same delivery problems."
)


def similar_wins(verdict, scope, win, *, history=None):
    if verdict not in ("GO", "GO PARTIAL"):
        return []
    base = scope["base_case"]
    count, geography = base.get("serviceable"), base.get("geo_fit")
    if not count or geography is None:
        return []
    industries = {row["value"] for row in win["sources"] if row["feature"] == "industry"}
    problems = {row["value"] for row in win["sources"] if row["feature"] == "pain_price"}
    if not industries and not problems:
        return []

    history = load_history() if history is None else history
    suspect = {row["id"] for row in history.oversize_flags}
    matches = []
    for row in history.rows:
        if row["outcome"] != "Won" or row["id"] in suspect:
            continue
        volume_ratio = row["vol_serv"] / count
        coverage_gap = abs(row["geo_fit"] - geography)
        if not .5 <= volume_ratio <= 2 or coverage_gap > .15 + 1e-9:
            continue
        reasons = ["Similar share in our delivery area", "Similar daily parcel volume"]
        if row["industry"] in industries:
            reasons.append("Same industry")
        if row["pain"] in problems:
            reasons.append("Same delivery problem")
        if len(reasons) < 3:
            continue
        match = {key: row[key] for key in ("id", "industry", "vol_serv", "geo_fit", "pain")}
        match.update(similarity=len(reasons) / 4, reasons=reasons)
        matches.append((match, coverage_gap, abs(volume_ratio - 1)))

    matches.sort(key=lambda hit: (-hit[0]["similarity"], hit[1], hit[2], hit[0]["id"]))
    return [match for match, _, _ in matches]
