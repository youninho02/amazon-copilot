"""Render the existing opportunity decision as a single sheet for internal review."""

from io import BytesIO

from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle

from copilot.deck import ACADEMIC_FOOTER, INK, NAVY, ORANGE, PRESS_FONT, SLATE, WHITE, Text, _text_lines
from copilot.display import ESTIMATE_LABEL, euro_price, percent, plain, range_text, volume, whole
from copilot.manager_view import bid_reason, main_risks, missing_information, recommended_option, shown_prices
from copilot.similar_wins import CAUTION


def _key_sources(scope, pricing, risks, draft, evidence):
    refs = []
    if blocker := pricing.get("bid_blocker"):
        refs.append(blocker["source"])
    refs.extend(row for row in scope.get("sources", ()) if row["field"] in ("Declared parcel volume", "Geography"))
    if draft:
        refs.extend(evidence[key] for reason in draft.reasons for key in reason.evidence_ids if key in evidence)
    refs.extend(source for risk in risks for source in risk.get("sources", ()))
    refs.extend(scope.get("sources", ()))
    return list(dict.fromkeys(f"{row['document']} · {row['section']}" for row in refs if row.get("document")))[:3]


def internal_summary_pdf(company, verdict, scope, pricing, win, risk, draft, matches, evidence, *, deadline=None):
    width, height, margin = 8.27, 11.69, .65
    content = width - 2 * margin
    fig = Figure(figsize=(width, height), facecolor="white")
    fig.add_artist(Rectangle((0, 1 - 1.96 / height), 1, 1.96 / height, facecolor=f"#{NAVY}",
                             edgecolor="none", transform=fig.transFigure))
    fig.add_artist(Rectangle((margin / width, 1 - .40 / height), .58 / width, .035 / height,
                             facecolor=f"#{ORANGE}", edgecolor="none", transform=fig.transFigure))

    def write(value, y, *, size=11, lines=1, bold=False, color=INK):
        area = lines * size * 1.13 / 72
        item = Text(value, margin, y, content, area, size, color, bold, "Internal summary")
        rendered, leading = _text_lines(item)
        for index, line in enumerate(rendered):
            fig.text(margin / width, 1 - (y + index * leading / 72) / height, line,
                     fontsize=size, va="top", color=f"#{color}", family=PRESS_FONT, fontweight="bold" if bold else "regular",
                     parse_math=False)

    def section(title, y):
        fig.add_artist(Line2D((margin / width, 1 - margin / width), [1 - y / height] * 2,
                              color="#D6E0E9", linewidth=.7, transform=fig.transFigure))
        write(title, y + .09, bold=True, size=12, color=NAVY)

    write("Internal - Amazon Shipping", .55, bold=True, size=11, color="FFE6BD")
    write(company or "Opportunity summary", .90, size=28, bold=True, color=WHITE)
    write(verdict, 1.53, size=14, bold=True, color=WHITE)

    advancing = verdict in ("GO", "GO PARTIAL")
    section("Deliveries we can offer", 2.22)
    if advancing:
        write(plain(scope["offer"]["lot"] or "Confirm the proposed deliveries."), 2.55, lines=2)
        if (count := scope["base_case"].get("serviceable")) is not None:
            write(f"Most likely volume · {volume(count)}", 2.97, bold=True)
    elif revised := scope.get("count_evidence", {}).get("revised_scope"):
        counts = scope["count_evidence"]
        write(f"Only if the tender changes · {plain(revised)}, {range_text(counts['serviceable_count'], whole)} parcels/{counts['period']}",
              2.55, lines=2)
    else:
        write("Confirm the delivery scope with the buyer." if verdict == "NURTURE"
              else "There is no offer for the current terms.", 2.55)

    section("Prices per parcel" if advancing else ("Information needed" if verdict == "NURTURE" else "Why we should not bid"), 3.33)
    if advancing:
        scenarios = shown_prices(pricing)
        recommended = recommended_option(verdict, draft, pricing)
        labels = {"aggressive": "Lower price", "balanced": "Balanced price", "conservative": "Higher price"}
        prices = [f"{labels[name]} {euro_price(scenario['price_eur'])}" + (" (suggested)" if name == recommended else "")
                  for name, scenario in scenarios.items()]
        write("  /  ".join(prices) or "Confirm the parcel details before estimating a price.", 3.66, bold=True, lines=2)
        notes = [ESTIMATE_LABEL] if pricing.get("base_case", {}).get("indicative") else []
        if pricing.get("export_hold"):
            notes.append("Keep these prices internal until the shipment details are confirmed.")
        if notes:
            write(". ".join(notes), 4.07, size=9.5, color=SLATE)
    else:
        explanation = (f"Confirm {missing_information(scope)}." if verdict == "NURTURE" else bid_reason(pricing, risk, draft))
        write(explanation, 3.66, lines=3)

    section("Chance of winning", 4.49)
    probability = win.get("base_probability")
    if verdict == "NURTURE" and (scope.get("missing_core") or scope.get("read_questions")):
        estimate = "Not enough data"
    else:
        estimate = "On hold" if probability is None else f"{percent(probability)} estimated chance"
    write(estimate, 4.81, bold=True)
    if advancing:
        if matches:
            write("Similar deals we won", 5.10, size=9.5, bold=True, color=SLATE)
        for index, deal in enumerate(matches[:3]):
            write(f"{percent(deal['similarity'])} similar  ·  {deal['id']}  ·  {deal['industry']}  ·  {volume(deal['vol_serv'])}  ·  "
                  f"{percent(deal['geo_fit'])} covered  ·  {plain(deal['pain'])}",
                  5.31 + index * .30, size=9.5, lines=2)
        if len(matches) < 3:
            write(CAUTION, 6.02, size=9.5, color=SLATE)

    risks = main_risks(risk)
    section("Main risks", 6.38)
    if not risks:
        write("No major risk stands out in the available evidence.", 6.71)
    for index, item in enumerate(risks):
        write(f"{index + 1}. {plain(item['name'])}", 6.71 + index * .29)

    section("Next steps", 7.78)
    questions = [plain(step.question) for step in (draft.follow_ups if draft else ())]
    if deadline and advancing and not any("still open" in question.casefold() for question in questions[:2]):
        questions.insert(0, "Confirm the tender is still open.")
    if not questions:
        questions = [{"GO": "Confirm the parcel mix and delivery postcodes.", "GO PARTIAL": "Confirm whether the client can award only the proposed deliveries.",
                      "NO-GO": "Ask whether the buyer can revise the requirements.",
                      "NURTURE": "Ask the client for the missing shipment details."}[verdict]]
    for index, question in enumerate(questions[:2]):
        write(f"{index + 1}. {question}", 8.11 + index * .40, lines=2)

    section("Key sources", 9.30)
    sources = _key_sources(scope, pricing, risks, draft, evidence)
    if matches and advancing:
        sources = [*sources[:2], "Historical Opportunities · Historical Opportunities sheet"]
    if not sources:
        sources = ["No verified source references to list yet."]
    for index, source in enumerate(sources):
        write(source, 9.64 + index * .39, size=9.5, lines=2, color=SLATE)
    write(ACADEMIC_FOOTER, 11.13, size=8.5, color=SLATE)

    output = BytesIO()
    fig.savefig(output, format="pdf", metadata={"Title": "Internal - Amazon Shipping"})
    return output.getvalue()
