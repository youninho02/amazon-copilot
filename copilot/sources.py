"""Build a source register from the evidence and outputs already in use."""

from collections import defaultdict

from copilot.assumptions import BD_SOURCE
from copilot.display import euro_price, profile_value, prose, range_text, whole
from copilot.extract import OpportunityEvidence, ReportedFact
from copilot.win_model import LABELS, M


def _citation(document, section, quote):
    return {"document": document, "section": section, "quote": quote}


SERVICE = [
    _citation("Service_description.pptx", "Slide 3 · Pick up and Delivery",
              "Amazon Shipping provides delivery services throughout the Spanish Peninsula and Balearic Islands."),
    _citation("Service_description.pptx", "Slide 6 · What can you ship with Amazon Shipping?",
              "Max weight: 15 Kg\nMax dimension: 80x80x60 cm"),
    _citation("CONTEXT.md", "Service (Service Description)",
              "Home delivery only. NOT supported: PUDO/lockers, client returns, B2B palletised."),
]
WORKBOOK = "PL_Industry_Challenge.xlsx"
FX = _citation(WORKBOOK, "Sheet: Read Me · A6", "EUR/USD FX rate -> 1,16")
COSTS = [FX, _citation("CONTEXT.md", "Pricing (Pricing Workbook)", "Volume tier must use SERVICEABLE daily volume."), *(
    _citation(WORKBOOK, f"Sheet: {sheet} · A3", "Daily Volume of packages / Cube")
    for sheet in ("First Mile Cost", "Middle Mile Cost", "Home delivery Cost", "Other Fix Costs")
)]
HISTORY = _citation("Historical_Opportunities.xlsx", "Sheet: Data Dictionary · Opportunity ID",
                    "Unique identifier of the opportunity.")
MODEL = _citation("data/win_model.json", "Fitted logistic regression · cv_auc", f'"cv_auc": {M["cv_auc"]}')
SCORE = _citation("CODEX_PROMPTS.md", "Step 9 · Opportunity score",
                  "30% serviceable revenue (log-scaled vs the historical distribution) + 25% win probability")


def build_sources(*, chunks=(), original=None, profile=None, checks=None, reconciliation=None,
                  scope=None, pricing=None, win=None, score=None, risk=None, strategy=None, evidence=None,
                  audit_flags=(), external=()):
    sections = defaultdict(set)
    dates = {(chunk["doc"], chunk["section"]): chunk["date_if_any"] for chunk in chunks}
    claims, assumptions = [], []

    def location(source):
        source = source or {}
        doc = source.get("document") or source.get("source_doc")
        section = source.get("section") or source.get("source_section")
        quote = source.get("quote")
        if doc and section and quote and doc != BD_SOURCE:
            sections[doc].add(section)
        return {"Document": doc or "", "Section": section or "",
                "Date": source.get("source_date") or dates.get((doc, section)) or "",
                "Quote or source excerpt": quote or ""}

    def claim(output, name, refs):
        for ref in refs:
            row = location(ref)
            if row["Document"] and row["Quote or source excerpt"]:
                claims.append({"Output": output, "Claim": prose(name), **row})

    def assume(output, text, question=None, source=None):
        assumptions.append({"Output": output, "Assumption": prose(text), "Follow-up": prose(question or ""), **location(source)})

    for current in (original, profile):
        if current is None:
            continue
        for field in (*OpportunityEvidence.model_fields, "daily_volume_total", "table_issues"):
            value = getattr(current, field)
            observations = value if isinstance(value, list) else [value, *value.alternatives] if isinstance(value, ReportedFact) else [value]
            for fact in observations:
                name = field.replace("_", " ").capitalize()
                if fact.status == "assumption":
                    assume("Profile & Contradictions", f"{name} · {profile_value(fact.value, field)}",
                           fact.follow_up_question, fact.model_dump())
                elif fact.value is not None:
                    claim("Profile & Contradictions", f"{name} · {profile_value(fact.value, field)}", [fact.model_dump()])

    for flag in audit_flags:
        claim("Profile & Contradictions", f"{flag.trap.id} · {flag.trap.title}",
              [_citation(flag.source_doc, flag.source_section, flag.quote)])
    if checks is not None:
        for item in checks.table_issues:
            claim("Profile & Contradictions", f"Table total · {profile_value(item.value)}", [item.model_dump()])
        for item in checks.date_findings:
            claim("Profile & Contradictions", f"{item.event} · {item.date} · {item.status}", [item.source.model_dump()])
        for item in checks.figure_issues:
            refs = [source.model_dump() for source in item.sources]
            claim("Profile & Contradictions", f"{item.topic} · {item.calculation}", refs)
            for ref in refs:
                assume("Profile & Contradictions", item.assumption, item.follow_up_question, ref)
    if reconciliation is not None:
        for conflict in reconciliation.contradictions:
            for index, statement in enumerate(conflict.statements):
                position = "preferred" if index == conflict.preferred_index else "alternative"
                claim("Profile & Contradictions", f"{conflict.topic} · {statement.who} · {statement.what} ({position})",
                      [statement.model_dump()])

    claim("Feasibility", "Coverage, delivery mode and parcel limits", SERVICE)
    scope_refs = []
    if scope is not None:
        scope_refs = scope["sources"]
        for source in scope_refs:
            claim("Feasibility", source["field"], [source])
        for stage in scope["stages"]:
            if stage["remaining"] is not None:
                points = stage["remaining"]
                claim("Feasibility", f"{stage['stage']} · {range_text(points, whole, suffix=' parcels/day')}", [*scope_refs, *SERVICE])
        if scope["offer"]["lot"]:
            claim("Feasibility", scope["offer"]["lot"], [*scope["offer"]["sources"], *scope_refs])
        for text in scope["assumptions"]:
            assume("Feasibility", text, scope["assumption_questions"].get(text))
        for text, question in scope.get("base_case", {}).get("assumption_questions", {}).items():
            if text not in scope["assumptions"]:
                assume("Feasibility", text, question)

    claim("Pricing", "Workbook cost basis and FX sensitivity", COSTS)
    fx_question = "Can Finance confirm the USD-per-EUR rate for quoting?"
    if pricing is not None and pricing.get("bd_fx") is not None:
        rate = pricing["bd_fx"]
        assume("Pricing", f"BD scenario exchange rate · {rate:g} USD per EUR", fx_question,
               _citation(BD_SOURCE, "Exchange rate", str(rate)))
    else:
        assume("Pricing", "Use the workbook’s undated exchange rate of 1.16 USD per EUR.", fx_question, FX)
    assume("Pricing", "Use the higher-cost tier at the overlapping 4,000/day boundary.",
           "Can Finance confirm the workbook boundary and fractional-average rule?",
           _citation("CONTEXT.md", "Pricing (Pricing Workbook)", "the overlapping 4,000/day boundary provisionally uses the higher-cost 3001–4000 tier"))
    assume("Pricing", "Pass through SOD and OTP at cost.", "Can Finance confirm the premium-service charges?",
           _citation("CONTEXT.md", "Pricing (Pricing Workbook)", "pass-through at the same amount (zero margin) unless clarified."))
    price_refs = COSTS
    if pricing is not None:
        price_refs = [*COSTS, pricing["guardrails"]["source"], *scope_refs]
        rate_band_source = pricing["rate_band_source"]
        if isinstance(rate_band_source, dict):
            price_refs = [*price_refs, rate_band_source]
        claim("Pricing", "Draft rate card eligibility and bands", [*price_refs, *SERVICE])
        for name, scenario in pricing["scenarios"].items():
            claim("Pricing", f"{name.capitalize()} scenario · {euro_price(scenario['price_eur'])} per parcel and derived deal economics", price_refs)
        base_pricing = pricing.get("base_case", {})
        if base_pricing.get("indicative"):
            for name, scenario in base_pricing["scenarios"].items():
                claim("Pricing", f"{name.capitalize()} indicative base case · {euro_price(scenario['price_eur'])} per parcel", price_refs)
            for text, question in base_pricing["assumption_questions"].items():
                assume("Pricing", text, question)
        if pricing["margin_at_risk"]:
            claim("Pricing", "Margin-at-risk counterfactual using the declared-volume tier", price_refs)
        if pricing.get("wrong_tier_example"):
            claim("Pricing", "Wrong-tier counterfactual for the workbook’s 0.75–1 kg band", price_refs)
        for text in pricing["assumptions"]:
            assume("Pricing", text, pricing["assumption_questions"].get(text))

    comparables = win.get("comparables", []) if win is not None else []
    win_refs = [HISTORY, MODEL]
    claim("Backtest & EDA", "Training data and original cross-validation benchmark", win_refs)
    claim("Backtest & EDA", "Historical charts and model choice", [HISTORY, _citation(
        "analysis/EDA_FINDINGS.md", "Win-model choice",
        "Logistic regression suits the binary Won/Lost target and provides estimated win probabilities and interpretable coefficient directions in log-odds.",
    )])
    if win is not None and not win.get("hold"):
        win_refs = [*win_refs, *win["sources"]]
        claim("Win Probability", "Win probability, premium sensitivity and model drivers", win_refs)
        if clean_lot := win.get("clean_lot"):
            claim("Win Probability", "Eligible lot what-if", [*win_refs, *SERVICE])
            assume("Win Probability", clean_lot["assumption"], clean_lot["follow_up"], MODEL)
        for row in comparables:
            claim("Win Probability", f"Comparable · {row['id']} · {row['outcome']}",
                  [_citation(HISTORY["document"], "Sheet: Historical Opportunities · Opportunity ID", row["id"])])
        if win["premium_is_assumption"] and win["premium"] is None:
            assume("Win Probability", "Unknown incumbent premium spans the model’s 0%–20% sensitivity scenarios.",
                   "Can the client confirm the comparable incumbent rate?")
        for feature, question in zip(win["unconfirmed_inputs"], win["follow_ups"]):
            if feature != "price_vs":
                assume("Win Probability", f"{LABELS[feature]} varies across its model range.", question, MODEL)
        for item in win.get("base_assumptions", []):
            feature = item["feature"]
            cited = next((source for source in win["sources"] if source["feature"] == feature), HISTORY)
            assume("Win Probability", f"{LABELS[feature]} · {item['reason']}", item["follow_up"], cited)

    if score is not None:
        by_component = {
            "Serviceable revenue": [*price_refs, HISTORY], "Win probability": win_refs,
            "Margin headroom": price_refs, "Service fit": [*scope_refs, *SERVICE],
        }
        for row in score["components"]:
            claim("Decision", f"{row['name']} · {row['basis']}", [SCORE, *by_component[row["name"]]])
        if score["reference"] is not None:
            assume("Decision", "Historical revenue uses each deal’s observed average weight and the balanced Peninsula rate.",
                   "Can Finance confirm the historical weight and lane mixes?", HISTORY)
    if risk is not None:
        for rule in risk["rules"]:
            claim("Risk", f"{rule['category']} · {rule['name']} · {rule['reason']}", rule["sources"])
            claim("Decision", f"Risk level · {rule['name']}", rule["sources"])
            if rule.get("base_basis") and rule["follow_up"]:
                assume("Risk", f"{rule['name']} · {rule['base_basis']}", rule["follow_up"], rule["sources"][0])
        if risk["auto_no_go"]:
            claim("Decision", "Automatic NO-GO · contribution margin below 9%", price_refs)

    if score is not None:
        claim("Pipeline", "Expected annual contribution inputs", [
            _citation("CODEX_PROMPTS.md", "Step 16 · Pipeline",
                      "expected contribution = serviceable annual revenue x win probability x balanced margin"),
            *price_refs, *win_refs,
        ])
        for rule in risk["rules"] if risk is not None else ():
            claim("Pipeline", f"{rule['name']} · {rule['reason']}", rule["sources"])

    if strategy is not None:
        def narrative(output, text, refs):
            citations = [evidence[key] for key in refs]
            for key, citation in zip(refs, citations):
                claim(output, f"{text} · {key}", [citation])
            if "assumption" in text.casefold():
                assume(output, text)

        for item in [*strategy.reasons, *strategy.executive_summary]:
            narrative("Decision", item.text, item.evidence_ids)
        if strategy.recommended_scenario is not None:
            claim("Decision", f"Recommended scenario · {strategy.recommended_scenario.capitalize()}", price_refs)
        for item in (strategy.risk_assessment, strategy.commercial_strategy):
            narrative("Strategy & Follow-ups", item.text, item.evidence_ids)
        for plan in strategy.negotiation:
            for item in (plan.when_to_use, plan.concessions, plan.walk_away):
                narrative("Strategy & Follow-ups", f"{plan.scenario.capitalize()} · {item.text}", item.evidence_ids)
        for item in strategy.follow_ups:
            narrative("Strategy & Follow-ups", f"{item.action} · {item.question}", item.evidence_ids)

    claim("Client Deck", "Academic exercise disclosure", [
        _citation("README_Industry_Challenge.docx", "Disclaimer", "This challenge has been created for academic purposes only.")
    ])
    claim("Client Deck", "Proposed delivery scope and parcel limits", SERVICE)
    claim("Client Deck", "Service benchmarks and claims timing", [
        _citation("CONTEXT.md", "Service (Service Description)", "Up to 5 delivery attempts. Delivery accuracy 98.7%."),
        _citation("CONTEXT.md", "Service (Service Description)", "funds about 7 calendar days after approval"),
        _citation("CONTEXT.md", "Service (Service Description)", "Saturday and Sunday delivery included at no extra cost."),
    ])
    if scope is not None:
        claim("Client Deck", "Parcel volumes and proposed lot", scope_refs)
    if pricing is not None:
        claim("Client Deck", "Indicative rate card basis and weight bands", price_refs)
    if original is not None and original.company.value is not None:
        claim("Client Deck", f"Cover company · {original.company.value}", [original.company.model_dump()])

    def unique(rows):
        return list({tuple(row.items()): row for row in rows}.values())

    return {
        "documents": [{"Document": doc, "Sections used": "\n".join(sorted(names))} for doc, names in sorted(sections.items())],
        "claims": unique(claims), "assumptions": unique(assumptions), "comparables": comparables,
        "external": list(external),
        "follow_ups": {"Feasibility": scope["follow_ups"] if scope else [], "Pricing": pricing["follow_ups"] if pricing else [],
                       "Win Probability": win["follow_ups"] if win else []},
    }
