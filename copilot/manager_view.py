"""Plain-language presentation of an already calculated opportunity."""

from copilot.display import euro_price, percent, plain, volume


_MISSING = {"volume": "parcel volumes", "weights": "parcel weights", "geography": "delivery destinations"}


def recommended_option(verdict, draft, pricing):
    """Keep the recommendation already shown by the Decision tab."""
    option = draft.recommended_scenario if draft else None
    if verdict in ("GO", "GO PARTIAL"):
        return "aggressive" if pricing.get("soft_target_gap") else option or "balanced"
    return option


def shown_prices(pricing):
    base = pricing.get("base_case", {})
    return (base if base.get("indicative") else pricing).get("scenarios", {})


def main_risks(risk, limit=3):
    ranked = sorted(risk.get("rules", ()), key=lambda row: -row["base_points"])
    return [row for row in ranked if row["base_points"] > 0][:limit]


def missing_information(scope):
    fields = [_MISSING[field] for field in scope.get("missing_core", ())]
    if scope.get("read_questions"):
        fields.append("details in the files that could not be read or verified")
    return ", ".join(fields) or "the parcel mix and delivery postcodes"


def bid_reason(pricing, risk, draft):
    if blocker := pricing.get("bid_blocker"):
        return plain(blocker["reason"])
    if risk.get("auto_no_go"):
        return "Profit after costs is below the 9.0% minimum for pursuing this bid."
    if draft and draft.reasons:
        return plain(draft.reasons[0].text)
    return "There is no delivery scope we can offer under the current terms."


def manager_sentences(verdict, draft, scope, pricing, win, risk, *, deadline=None):
    if verdict == "NURTURE":
        return [
            "Ask for more information before bidding.",
            f"We need to confirm {missing_information(scope)}.",
            "A price and a dependable win estimate can wait until those details are clear.",
            "Next, send the client the questions in Strategy & Follow-ups.",
        ]
    if verdict == "NO-GO":
        return [
            "Do not bid on the current request.",
            bid_reason(pricing, risk, draft),
            "Hold off on sending prices to the client.",
            "Next, check whether the buyer can revise the requirements.",
        ]
    offered = scope.get("offer", {}).get("lot")
    bid = "Bid for the delivery services we can support." if verdict == "GO" else "Bid only for the part we can deliver."
    if offered:
        bid = ("Bid for " if verdict == "GO" else "Bid only for ") + plain(offered).rstrip(".") + "."
    if (count := scope.get("base_case", {}).get("serviceable")) is not None:
        bid = bid.rstrip(".") + f", about {volume(count)}."
    scenario = shown_prices(pricing).get(recommended_option(verdict, draft, pricing))
    price = "Confirm the parcel details before proposing a price."
    if scenario:
        qualifier = "The estimated price to confirm" if pricing.get("base_case", {}).get("indicative") else "The suggested starting price"
        price = f"{qualifier} is {euro_price(scenario['price_eur'])} per parcel."
        if pricing.get("export_hold"):
            price = price.rstrip(".") + " for internal planning only."
    probability = win.get("base_probability")
    chance = "The chance of winning is on hold." if probability is None else f"The estimated chance of winning is {percent(probability)}."
    risks = main_risks(risk, 1)
    concern = f"Main risk — {plain(risks[0]['name']).rstrip('.')}." if risks else "No major risk stands out in the available evidence."
    if deadline:
        next_step = "Next, confirm the tender is still open."
    elif draft and draft.follow_ups:
        next_step = plain(draft.follow_ups[0].question)
    else:
        next_step = "Next, confirm the parcel mix and delivery postcodes with the buyer."
    return [bid, price, chance, concern, next_step]
