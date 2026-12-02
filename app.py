"""Streamlit entry point for the Amazon Shipping opportunity workflow."""

import csv
import json
from datetime import date, datetime, timezone
from hashlib import sha256
from io import StringIO
from pathlib import Path

import plotly.graph_objects as go
import streamlit as st
from pydantic import BaseModel, ValidationError

from copilot.assumptions import BD_SOURCE, FIELDS, MIX_FIELDS, apply_overrides, provisional_verdict
from copilot.audit import accepted_traps, source_trap_flags
from copilot.deck import ACADEMIC_FOOTER, client_deck, client_deck_pdf, proposal_slides
from copilot.demo import DEMO_FILES, cached_strategy, load_demo_snapshot
from copilot.extract import DailyVolume, OpportunityEvidence, OpportunityProfile, ReportedFact, extract_profile
from copilot.feasibility import _mix, _reported, assess_profile
from copilot.historical import HIST, PERCENT_UNITS, load_history
from copilot.ingest import FILE_TYPES, IngestError, ingest_file
from copilot.llm import GeminiAuthenticationError, GeminiRateLimitError, MissingAPIKeyError
from copilot.pipeline import explain_ranking, rank_entries, ranking_metrics, snapshot
from copilot.pricing import BANDS, FX_ASSUMPTION, MAX_KG, SCENARIOS, TIERS, WORKBOOK_FX, _RATIONALE, fx_sensitivity, price_opportunity
from copilot.reconcile import (
    OpportunityChecks, Reconciliation, collect_follow_up_questions, reconcile_profile, refresh_reconciliation_dates, run_checks,
)
from copilot.risk import CATEGORIES, LEVEL_THRESHOLDS, assess_risk
from copilot.scoring import historical_revenue_reference, opportunity_score
from copilot.sources import build_sources
from copilot.strategist import StrategyValidationError, build_strategy_input, generate_strategy
from copilot.ui import WORKSPACE_STYLE, architecture_diagram
from copilot.win_model import LABELS, M, assess_win, backtest


DEMO_DIR = Path(__file__).resolve().parent / "data" / "raw"
TABS = (
    ("Decision", "Opportunity decision", "Review the verdict, recommended pricing scenario and the evidence behind the decision."),
    ("Profile & Contradictions", "Opportunity profile", "Check extracted facts against their sources, resolve disagreements and edit scenario assumptions."),
    ("Feasibility", "Serviceable volume", "Review coverage, parcel limits, and how much of the declared volume can be served."),
    ("Pricing", "Pricing scenarios", "Compare aggressive, balanced, and conservative scenarios and see the margin impact."),
    ("Win Probability", "Win estimate", "Review the estimated probability, pricing sensitivity, and comparable historical deals."),
    ("Risk", "Risk assessment", "Review operational, commercial, and financial risks and what drives each rating."),
    ("Strategy & Follow-ups", "Commercial strategy", "Find negotiation guidance and the questions to resolve with the client."),
    ("Client Deck", "Client proposal", "Download an editable PowerPoint or a PDF based on the current opportunity."),
    ("Sources", "Evidence and citations", "Trace claims to their source documents and quotes."),
    ("Pipeline", "Opportunity ranking", "Compare analyzed opportunities by expected contribution."),
    ("Backtest & EDA", "Model validation", "Explore historical deal patterns and the results of the model backtest."),
    ("About / How it works", "About / How it works", "Follow the pipeline from source documents to the client proposal."),
)

HERO = """
<style>
    .copilot-hero {
        position: relative;
        overflow: hidden;
        padding: clamp(1.35rem, 3.2vw, 2.8rem);
        border-radius: 0.9rem;
        border-left: 0.28rem solid #ff9900;
        background:
            radial-gradient(ellipse at 100% 100%, #2f4865 0%, transparent 58%),
            #15263a;
        color: #fff;
    }
    .copilot-hero .brand {
        margin: 0 0 0.6rem;
        color: #ffb659;
        font-size: 0.8rem;
        font-weight: 700;
        letter-spacing: 0.1em;
        text-transform: uppercase;
    }
    .copilot-hero h1 {
        margin: 0;
        padding: 0;
        color: #fff;
        font-size: clamp(1.75rem, 4vw, 2.9rem);
        line-height: 1.1;
    }
    .copilot-hero .intro {
        margin: 0.85rem 0 0;
        color: #dbe5f0;
        max-width: 39rem;
    }
</style>
<header class="copilot-hero">
    <p class="brand">Amazon Shipping</p>
    <h1>Enterprise Opportunity Copilot</h1>
    <p class="intro">Review service fit, pricing, and risk for enterprise shipping opportunities.</p>
</header>
"""


def _load_demo(name: str, filename: str) -> None:
    snapshot = None
    try:
        snapshot = load_demo_snapshot(name)
        contents = f"cached-demo:{snapshot.source_sha256}".encode()
    except (OSError, ValueError):
        try:
            contents = (DEMO_DIR / filename).read_bytes()
        except OSError:
            st.session_state.demo_error = f"The {name} demo cache is unavailable."
            return

    st.session_state.demo = (name, filename, contents, snapshot)
    st.session_state.demo_loading = snapshot is not None
    st.session_state.demo_error = None
    st.session_state.upload_revision += 1


def _use_uploads() -> None:
    st.session_state.demo = None
    st.session_state.demo_error = None
    st.session_state.demo_loading = False


def _read_selected_files(files: list[tuple[str, bytes]], demo_snapshot=None) -> None:
    if files == st.session_state.get("ingest_files"):
        return

    chunks = list(demo_snapshot.chunks) if demo_snapshot is not None else []
    errors = []
    for filename, contents in files if demo_snapshot is None else ():
        try:
            chunks.extend(ingest_file(filename, contents))
        except IngestError as error:
            errors.append(str(error))

    analysis_fields = ("opportunity_profile", "opportunity_checks", "opportunity_reconciliation", "opportunity_strategy")
    analyses = st.session_state.setdefault("saved_analyses", {})
    if st.session_state.get("opportunity_profile") is not None:
        analyses[st.session_state.assumption_key] = {field: st.session_state[field] for field in analysis_fields
                                                     if field in st.session_state}
    st.session_state.ingest_files = files
    st.session_state.assumption_key = tuple(sorted((name, sha256(data).hexdigest()) for name, data in files))
    st.session_state.ingest_chunks = chunks
    st.session_state.ingest_errors = errors
    existing = analyses.get(st.session_state.assumption_key, {})
    for field in analysis_fields:
        st.session_state.pop(field, None)
        if field in existing:
            st.session_state[field] = existing[field]
    if demo_snapshot is not None and "opportunity_profile" not in st.session_state:
        st.session_state.opportunity_profile = demo_snapshot.profile
        st.session_state.opportunity_reconciliation = demo_snapshot.reconciliation


def _value_text(value) -> str:
    if isinstance(value, DailyVolume):
        amounts = []
        if value.point is not None:
            amounts.append(f"{value.point:,.2f}")
        if value.low is not None and value.high is not None:
            amounts.append(f"{value.low:,.2f}–{value.high:,.2f}")
        elif value.low is not None:
            amounts.append(f"at least {value.low:,.2f}")
        elif value.high is not None:
            amounts.append(f"up to {value.high:,.2f}")
        return f"{' · '.join(amounts)} parcels/day · {value.conversion}"
    if isinstance(value, BaseModel):
        items = value.model_dump(mode="json", exclude_none=True)
        return " · ".join(f"{key.replace('_', ' ')}: {item}" for key, item in items.items())
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, (int, float)):
        return _number(value)
    return str(value) if value is not None else "—"


def _show_profile(profile: OpportunityProfile) -> None:
    rows = []
    fields = (*OpportunityEvidence.model_fields, "daily_volume_total")
    for name in fields:
        field = getattr(profile, name)
        observations = field if isinstance(field, list) else [field]
        if isinstance(field, ReportedFact):
            observations = [field, *field.alternatives]
        for observation in observations:
            value = _value_text(observation.value)
            if name in ("b2b_share", "returns_share") and observation.value is not None:
                value += "%"
            rows.append({
                "Field": name.replace("_", " ").capitalize(),
                "Value": value,
                "Status": observation.status.upper(),
                "Confidence": observation.confidence,
                "Source document": observation.source_doc,
                "Section": observation.source_section,
                "Quote": observation.quote,
            })

    if profile.unverified_citations:
        st.warning("Some proposed facts lacked matching source evidence and were marked missing.")
    st.dataframe(
        rows,
        hide_index=True,
        column_config={"Value": st.column_config.TextColumn(width="large")},
    )


_ASSUMPTION_LABELS = {
    "daily_volume_total": "Daily parcel volume", "declared_volume": "Volume in original units",
    "geo_split": "Destination mix (%)", "weight_mix": "Weight mix (%)", "dimension_mix": "Carton dimensions (%)",
    "price_vs_incumbent_pct": "Premium over incumbent (%)", "fx": "USD per EUR exchange rate",
}
_ASSUMPTION_EXAMPLES = {
    "daily_volume_total": '3000 or {"low": 2500, "high": 3500}',
    "declared_volume": '{"point": 900000, "low": null, "high": null, "scale": "units", "period": "year", "context": null}',
    "geo_split": '[{"label": "Spanish Peninsula", "share_pct": 100}]',
    "weight_mix": '[{"label": "0–1 kg", "share_pct": 100}]',
    "dimension_mix": '[{"label": "Standard cartons", "dimensions": "30 × 20 × 10 cm", "share_pct": 100}]',
    "deadlines": '[{"event": "Submission", "date_text": "1 February 2027", "iso_date": "2027-02-01"}]',
}


def _assumption_label(field):
    return _ASSUMPTION_LABELS.get(field, field.replace("_", " ").capitalize())


def _original_input(profile, field, reconciliation):
    if field == "fx":
        return WORKBOOK_FX
    item = getattr(profile, field)
    if isinstance(item, list):
        observations = _mix(item, reconciliation) if field in MIX_FIELDS else item
        return [fact.model_dump(mode="json")["value"] for fact in observations if fact.value is not None] or None
    fact = _reported(item, reconciliation) or item
    value = fact.model_dump(mode="json")["value"]
    if field == "daily_volume_total" and value is not None:
        return {key: value[key] for key in ("low", "high")} if value["low"] is not None and value["high"] is not None else value["point"]
    return value


def _show_assumption_editor(profile, reconciliation):
    edits = st.session_state.setdefault("assumption_edits", {})
    file_key = st.session_state.assumption_key
    session = edits.get(file_key, {"values": {}, "log": []})
    values, log = session["values"], session["log"]
    with st.expander("Edit BD assumptions", expanded=bool(values)):
        st.caption("Apply scenario inputs to recalculate the decision. Source evidence stays in the profile and contradiction panels.")
        field = st.selectbox("Assumption to edit", FIELDS, format_func=_assumption_label, key=f"assumption_field_{file_key}")
        original = _original_input(profile, field, reconciliation)
        previous = values.get(field, original)
        if field in values:
            st.badge("changed by BD", color="orange")
        with st.form(key=f"assumption_{file_key}_{field}_{len(log)}"):
            help_text = f"Example: {_ASSUMPTION_EXAMPLES[field]}" if field in _ASSUMPTION_EXAMPLES else 'Enter JSON. Use quoted text, true or false, or a number as appropriate.'
            text = st.text_area("Scenario value", value=json.dumps(previous, ensure_ascii=False, indent=2) if previous is not None else "",
                                placeholder=_ASSUMPTION_EXAMPLES.get(field, ""), help=help_text)
            reason = st.text_input("Reason for change (optional)")
            apply = st.form_submit_button("Apply assumption", type="primary")
            reset = st.form_submit_button("Restore source input", disabled=field not in values)
        if apply or reset:
            try:
                candidate = dict(values)
                replaced_volume = None
                if reset:
                    candidate.pop(field)
                else:
                    candidate[field] = json.loads(text)
                    volume_fields = {"declared_volume", "daily_volume_total"}
                    if field in volume_fields:
                        other = (volume_fields - {field}).pop()
                        if other in candidate:
                            replaced_volume = other, candidate.pop(other)
                apply_overrides(profile, candidate)
            except json.JSONDecodeError:
                st.error("Enter a valid JSON value. Use the field example as a guide.")
            except ValidationError as error:
                st.error("The scenario does not match the field format. " + error.errors()[0]["msg"])
            except (ValueError, OverflowError) as error:
                st.error(str(error))
            else:
                if candidate != values:
                    changed_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
                    entry = {"When (UTC)": changed_at,
                             "Field": _assumption_label(field), "Before": json.dumps(previous, ensure_ascii=False),
                             "After": json.dumps(candidate.get(field, original), ensure_ascii=False),
                             "Action": "Restored source" if reset else "changed by BD", "Reason": reason.strip()}
                    entries = [entry]
                    if replaced_volume:
                        other, discarded = replaced_volume
                        entries.append({"When (UTC)": changed_at, "Field": _assumption_label(other),
                                        "Before": json.dumps(discarded, ensure_ascii=False),
                                        "After": json.dumps(_original_input(profile, other, reconciliation), ensure_ascii=False),
                                        "Action": "Restored source", "Reason": "Replaced by the new volume input"})
                    edits[file_key] = {"values": candidate, "log": [*log, *entries]}
                    st.rerun()
        if values:
            st.badge("changed by BD", color="orange")
            st.dataframe([{"Assumption": _assumption_label(key), "Scenario value": json.dumps(value, ensure_ascii=False)}
                          for key, value in values.items()], hide_index=True)
    if log:
        with st.expander("BD change log"):
            st.dataframe(list(reversed(log)), hide_index=True)
    return values


def _show_source_checks(checks: OpportunityChecks) -> None:
    if checks.table_issues:
        st.warning("Some percentage tables need confirmation. The original shares are preserved.")
        st.dataframe(
            [{
                "Column": issue.value.column,
                "Reported total": f"{issue.value.total_pct:g}%",
                "Source document": issue.source_doc,
                "Section": issue.source_section,
                "Quote": issue.quote,
            } for issue in checks.table_issues],
            hide_index=True,
        )

    attention = {"passed", "due_today", "due_soon"}
    urgent = [finding for finding in checks.date_findings if finding.status in attention]
    if urgent:
        st.warning(f"Review {len(urgent)} passed or upcoming deadlines and milestones.")
    if checks.date_findings:
        with st.expander(f"Dates and milestones as of {checks.as_of:%d %b %Y}", expanded=bool(urgent)):
            st.dataframe(
                [{
                    "Event": finding.event,
                    "Date": finding.date.isoformat(),
                    "Status": finding.status.replace("_", " ").capitalize(),
                    "Days from today": finding.days_from_today,
                    "Source document": finding.source.source_doc,
                    "Section": finding.source.source_section,
                    "Quote": finding.source.quote,
                } for finding in [*urgent, *(item for item in checks.date_findings if item.status not in attention)]],
                hide_index=True,
            )

    for issue in checks.figure_issues:
        with st.expander(issue.topic):
            st.write(f"Reported {issue.reported_value:g}%. Implied {issue.implied_value:.2f}%.")
            st.text(issue.calculation)
            st.text(f"ASSUMPTION · {issue.assumption}")
            for source in issue.sources:
                st.text(f"{source.source_doc} · {source.source_section}")
                st.text(source.quote)


def _show_audit_follow_ups(chunks) -> None:
    flags = source_trap_flags(chunks)
    if flags:
        with st.expander("Audit follow-ups for these documents"):
            st.dataframe([
                {
                    "ID": item.trap.id,
                    "Flag": item.trap.title,
                    "Matched source": f"{item.source_doc} · {item.source_section}",
                    "Quote": item.quote,
                    "Follow-up": item.trap.follow_up,
                } for item in flags
            ], hide_index=True)


def _show_audit_catalog() -> None:
    with st.expander("Accepted trap checks"):
        st.dataframe([
            {"ID": trap.id, "Flag": trap.title, "Source": trap.source, "Follow-up": trap.follow_up}
            for trap in accepted_traps()
        ], hide_index=True)


def _open_sources(output):
    st.session_state.workspace_tab = "Sources"
    st.session_state.sources_output = output


def _show_sources_link(output, label="View sources"):
    st.button(label, key=f"sources_link_{output}", on_click=_open_sources, args=(output,))


def _show_source_register(register):
    output = st.selectbox("Output", ["All outputs", *(label for label, _, _ in TABS if label not in {"Sources", "About / How it works"})],
                          key="sources_output")
    search = st.text_input("Search claims and quotes").strip().casefold()

    def matching(rows):
        return [row for row in rows if (output == "All outputs" or row["Output"] == output)
                and (not search or any(search in str(value).casefold() for value in row.values()))]

    st.markdown("**Documents and sections used**")
    if output == "All outputs":
        inventory = register["documents"]
    else:
        sections = {}
        for row in matching([*register["claims"], *register["assumptions"]]):
            if row["Document"] and row["Document"] != BD_SOURCE:
                sections.setdefault(row["Document"], set()).add(row["Section"])
        inventory = [{"Document": document, "Sections used": "\n".join(sorted(names))}
                     for document, names in sorted(sections.items())]
    if inventory:
        st.dataframe(inventory, hide_index=True)
    else:
        st.caption("No cited documents for this selection yet.")

    st.markdown("**Claims and source quotes**")
    claims = matching(register["claims"])
    if claims:
        st.dataframe(claims, hide_index=True, column_config={
            "Claim": st.column_config.TextColumn(width="large"),
            "Quote or source excerpt": st.column_config.TextColumn(width="large"),
        })
    else:
        st.caption("No cited claims match this selection.")

    st.markdown("**Assumptions**")
    assumptions = matching(register["assumptions"])
    if assumptions:
        st.dataframe(assumptions, hide_index=True)
    else:
        st.caption("No assumptions match this selection.")
    follow_ups = [{"Output": name, "Question": question} for name, questions in register["follow_ups"].items()
                  for question in questions]
    if rows := matching(follow_ups):
        with st.expander("Follow-up questions for this evidence"):
            st.dataframe(rows, hide_index=True)

    if output in {"All outputs", "Decision", "Win Probability", "Backtest & EDA"}:
        st.markdown("**Win model and validation**")
        validation = _backtest_results(HIST.stat().st_mtime_ns)
        st.text(f"Logistic regression · {len(M['features'])} inputs · {validation['n']} historical deals")
        st.text(f"Five-fold validation · ROC AUC {validation['auc']:.3f} · Accuracy {validation['accuracy']:.1%}")
        st.caption(f"Saved model’s original cross-validation AUC · {M['cv_auc']:.2f}")
        st.caption(f"Historical timing has {validation['date_granularity']} granularity. Exact bid dates are needed for point-in-time validation.")
    if output in {"All outputs", "Decision", "Win Probability"}:
        st.markdown("**Historical deal IDs used as comparables**")
        if register["comparables"]:
            st.dataframe([{"Deal ID": row["id"], "Outcome": row["outcome"],
                           "Source": "Historical_Opportunities.xlsx · Historical Opportunities"}
                          for row in register["comparables"]], hide_index=True)
        else:
            st.caption("No comparable deals selected for the current opportunity.")
    if output == "All outputs":
        st.markdown("**External references**")
        if register["external"]:
            st.dataframe(register["external"], hide_index=True)
        else:
            st.caption("No external references used.")
        _show_audit_catalog()


def _show_fx_sensitivity() -> None:
    st.caption(FX_ASSUMPTION)
    left, right = st.columns(2)
    with left:
        tier = st.selectbox("Serviceable parcels per day", TIERS, index=len(TIERS) - 1)
    with right:
        band = st.selectbox(
            "Workbook weight band", [band for band in BANDS if band <= MAX_KG],
            format_func=lambda weight: f"Up to {weight:g} kg",
        )
    prices = fx_sensitivity(tier, band)
    st.caption(
        "Illustrative Peninsula price per parcel at 17% margin · "
        + " · ".join(f"FX {fx:.2f} €{price:.3f}" for fx, price in prices.items())
    )


def _number(value, decimals=None):
    if decimals is not None:
        return f"{value:,.{decimals}f}"
    return f"{value:,}" if isinstance(value, int) else f"{value:,.2f}".rstrip("0").rstrip(".")


def _range_text(values, prefix="", *, decimals=None):
    if values is None:
        return "Pending"
    low, high = (prefix + _number(value, decimals) if isinstance(value, (int, float)) else str(value)
                 for value in (values["low"], values["high"]))
    return low if low == high else f"{low}–{high}"


def _show_assumptions(assumptions, follow_ups, *, expanded=False) -> None:
    if assumptions or follow_ups:
        with st.expander("Assumptions and follow-up questions", expanded=expanded):
            for assumption in assumptions:
                st.text(f"ASSUMPTION · {assumption}")
            for question in follow_ups:
                st.text(question)


def _show_feasibility(scope) -> None:
    if scope is None:
        st.info("Extract an opportunity profile to see the serviceable parcel range.")
        return
    columns = st.columns(2)
    columns[0].metric("Declared parcels/day", _range_text(scope["declared"]))
    base = scope["base_case"]
    columns[1].metric("Serviceable parcels/day", _number(base["serviceable"]) if base["serviceable"] is not None else "Pending")
    if scope["serviceable"] is not None:
        columns[1].caption(f"Sensitivity · {_range_text(scope['serviceable'])}")
    if scope["conversion"]:
        st.text(scope["conversion"])
    geo = {key: f"{value:.0%}" for key, value in scope["geo_fit"].items()}
    st.caption(f"Base-case geographic fit · {base['geo_fit']:.1%} · Sensitivity {_range_text(geo)}")
    if scope["not_served_regions"]:
        st.text("Not served · " + ", ".join(scope["not_served_regions"]))

    if scope["declared"] is not None:
        has_range = any(item["remaining"]["low"] != item["remaining"]["high"] for item in scope["stages"])
        bound = st.radio("Volume bound", ("Low", "High"), horizontal=True).lower() if has_range else "low"
        remaining = [row["remaining"][bound] for row in scope["stages"]]
        labels = [row["stage"] for row in scope["stages"]]
        waterfall = go.Figure(go.Waterfall(
            orientation="h",
            y=[*labels, "Serviceable"], measure=["absolute", *["relative"] * (len(labels) - 1), "total"],
            x=[remaining[0], *(right - left for left, right in zip(remaining, remaining[1:])), 0],
            connector={"line": {"color": "#A0AFC0"}},
            decreasing={"marker": {"color": "#C46810"}},
            increasing={"marker": {"color": "#007F79"}},
            totals={"marker": {"color": "#213B54"}},
        ))
        waterfall.update_layout(xaxis={"title": "Parcels per day", "tickformat": ",d", "automargin": True},
                                yaxis={"autorange": "reversed", "automargin": True},
                                height=370, margin={"t": 12, "b": 12, "l": 8, "r": 12})
        st.plotly_chart(waterfall, width="stretch", config={"displayModeBar": False})
    if scope["separate_returns"] is not None:
        st.caption(f"Returns excluded from the offer · {_range_text(scope['separate_returns'])} parcels/day")
    _show_assumptions(base["assumption_questions"], list(dict.fromkeys([*base["assumption_questions"].values(), *scope["follow_ups"]])))
    if scope["sources"]:
        with st.expander("Feasibility and pricing inputs"):
            st.dataframe(scope["sources"], hide_index=True)


def _rate_card_csv(client_rates, add_ons, offered_regions):
    output = StringIO(newline="")
    columns = ["Region", "Weight band", "Status", "EUR per parcel", "Reason"]
    writer = csv.DictWriter(output, fieldnames=columns)
    writer.writeheader()
    rows = [row for row in client_rates if row["Region"] in offered_regions]
    rows += [{**row, "Region": region} for region in offered_regions for row in add_ons]
    for row in rows:
        writer.writerow({
            key: "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")) else value
            for key, value in row.items()
        })
    return output.getvalue().encode("utf-8-sig")


def _show_opportunity_pricing(report, scope) -> None:
    if report is None:
        st.info("Extract an opportunity profile to see the scenarios and rate card.")
        _show_fx_sensitivity()
        return
    st.write(report["message"])
    if report.get("bd_fx") is not None:
        st.badge("changed by BD", color="orange")
        st.caption(f"ASSUMPTION · Using {report['bd_fx']:g} USD per EUR for this scenario. Confirm with Finance.")
    base = report.get("base_case", {})
    indicative = base.get("indicative")
    if indicative:
        st.warning("INDICATIVE, based on assumptions · Internal planning estimate. Confirm the parcel and postcode mix before issuing rates.")
        st.caption(f"Base-case pricing tier · {base['tier']} · {base['serviceable']:,} serviceable parcels/day")
    elif report["tier"] is not None:
        st.caption(f"Pricing tier · {report['tier']} · floor of {report['tier_basis_daily']:,} serviceable parcels/day")
    display = base if indicative else report
    if display["scenarios"]:
        st.caption(f"Blended cost · €{display['cost']['cost_blended']:.3f} per parcel · Pricing Workbook")
        st.dataframe([
            {
                "Scenario": name.capitalize(),
                "Price per parcel": f"€{item['price_eur']:.3f}",
                "Target margin": f"{item['target_margin']:.0%}",
                "Guardrail": item["guardrail"],
                "Annual revenue": f"€{base['scenarios'][name]['base_annual_revenue_eur']:,.0f}" if base else
                _range_text(item["annual_revenue_eur"], "€"),
                **({"Revenue sensitivity": _range_text(item["annual_revenue_eur"], "€")} if base else {}),
                "Annual contribution": _range_text(item["annual_contribution_eur"], "€"),
                "Total contract value (flat-rate estimate)": _range_text(item["contract_value_eur"], "€"),
                "Negotiation use": item["rationale"],
            } for name, item in display["scenarios"].items()
        ], hide_index=True)
    if report["margin_at_risk"]:
        st.markdown("**Margin at risk if quoted on declared volume**")
        risk = report["margin_at_risk"]
        if any(item["guardrail"] == "AUTO NO-GO" for item in risk.values()):
            st.error("At least one declared-volume quote triggers automatic no-go.")
        st.dataframe([
            {
                "Scenario": name.capitalize(),
                "Declared tier": item["declared_tier"],
                "Serviceable tier": item["serviceable_tier"],
                "Hypothetical quote": f"€{item['wrong_quote_eur']:.3f}",
                "Real margin": f"{item['real_margin']:.1%}",
                "Guardrail": item["guardrail"],
            } for name, item in risk.items()
        ], hide_index=True)
    if not display["scenarios"]:
        st.warning("Blended scenarios and the margin-at-risk check need confirmed pricing inputs.")
        st.dataframe([{
            "Scenario": name.capitalize(), "Target margin": f"{margin:.0%}",
            "Price per parcel": "Pending", "Negotiation use": _RATIONALE[name],
        } for name, margin in SCENARIOS.items()], hide_index=True)
    if example := report.get("wrong_tier_example"):
        st.markdown("**Wrong-tier example · 0.75–1 kg workbook band**")
        message = f"{example['status']} · {example['margin']:.1%} real margin"
        if example["status"] == "AUTO NO-GO":
            st.error(message)
        else:
            st.info(message)
        st.caption(f"A 21% target on {example['declared']:,}/day ({example['declared_tier']}) produces a €{example['quote']:.3f} quote. "
                   f"Delivering {example['serviceable']:,}/day ({example['serviceable_tier']}) gives the margin above for this band.")
    if indicative:
        assumptions = base["assumption_questions"]
        _show_assumptions(assumptions, list(dict.fromkeys([*assumptions.values(), *report["follow_ups"]])), expanded=True)
        with st.expander("Evidence for the base case"):
            citations = dict.fromkeys((item["document"], item["section"], item["quote"]) for item in scope["sources"]
                                      if item["field"] in {"Declared parcel volume", "Geography", "Base-case parcel profile"})
            for document, section, quote in citations:
                st.text(f"{document} · {section}\n“{quote}”")
    else:
        _show_assumptions(report["assumptions"], report["follow_ups"])

    with st.expander("Draft client rate card · balanced scenario", expanded=True):
        source = report["rate_band_source"]
        if isinstance(source, dict):
            st.text(f"{source['document']} · {source['section']}")
            st.text(source["quote"])
        else:
            st.text(source)
        client_rates = [{
            "Region": row["region"], "Weight band": row["band"], "Status": row["status"],
            "EUR per parcel": row["price_eur"], "Reason": row["reason"],
        } for row in report["rate_card"]]
        st.dataframe(
            client_rates, hide_index=True,
            column_config={"EUR per parcel": st.column_config.NumberColumn(format="€%.2f")},
        )
        st.dataframe(report["add_ons"], hide_index=True,
                     column_config={"price_eur": st.column_config.NumberColumn("EUR per parcel", format="€%.2f")})
        st.caption("ASSUMPTION · Premium charges pass through at cost. Confirm with Finance.")
        offered_regions = scope["offer"]["regions"]
        if hold := report.get("export_hold"):
            st.warning(hold)
        elif report["tier"] is not None and any(row["Region"] in offered_regions and row["Status"] == "served" for row in client_rates):
            add_ons = [{
                "Weight band": addon["service"], "Status": "add-on",
                "EUR per parcel": addon["price_eur"], "Reason": ACADEMIC_FOOTER,
            } for addon in report["add_ons"]]
            st.download_button("Download draft rate card CSV", data=_rate_card_csv(client_rates, add_ons, offered_regions),
                               file_name="academic-draft-rate-card.csv", mime="text/csv")
    _show_fx_sensitivity()


def _show_historical_checks() -> None:
    history = load_history()
    if history.oversize_flags:
        st.warning(
            f"{len(history.oversize_flags)} of {len(history.rows)} historical rows exceed "
            "the non-oversize volume ceiling by more than two parcels."
        )
        with st.expander("Flagged historical rows"):
            st.dataframe(history.oversize_flags, hide_index=True)
    with st.expander("Historical percentage units"):
        st.dataframe([{"Column": name, "Unit": unit} for name, unit in PERCENT_UNITS.items()], hide_index=True)


def _probability_label(values):
    return _range_text({key: f"{value:.1%}" for key, value in values.items()})


def _show_win_probability(result) -> None:
    if result is None:
        st.info("Extract an opportunity profile to see the win estimate and historical comparables.")
        return
    st.metric("Modelled win probability", f"{result['base_probability']:.1%}", help="Base-case estimate")
    st.caption(f"Sensitivity · {_probability_label(result['probability'])}")
    if clean_lot := result.get("clean_lot"):
        st.metric("Eligible lot what-if", f"{clean_lot['base_probability']:.1%}")
        st.caption(f"Sensitivity · {_probability_label(clean_lot['probability'])}")
        st.caption(f"ASSUMPTION · {clean_lot['assumption']}")
    if result["premium_is_assumption"] and result["premium"] is not None:
        st.caption(f"ASSUMPTION · Premium changed by BD to {result['premium']:g}%. Confirm the incumbent comparison.")
    elif result["premium_is_assumption"]:
        st.caption("ASSUMPTION · The incumbent premium is unknown. The estimate spans the 0%–20% sensitivity scenarios.")
    else:
        st.caption(f"Reported price premium · {result['premium']:g}%")
    if result["unconfirmed_inputs"]:
        inputs = ", ".join(LABELS[key] for key in result["unconfirmed_inputs"])
        st.caption(f"Conditional range · Unconfirmed inputs vary across their model ranges: {inputs}.")
    with st.expander("Base-case win inputs", expanded=True):
        assumptions = {row["feature"]: row for row in result["base_assumptions"]}
        st.dataframe([{
            "Input": LABELS[key],
            "Base case": f"{value:.1%}" if key == "geo_fit" else f"{value:g}%" if key == "price_vs" else
            ("Yes" if value else "No") if key in {"pudo_f", "b2b_f", "weekend_f", "pain_price"} else str(value),
            "Basis": f"ASSUMPTION · {assumptions[key]['reason']}" if key in assumptions else "Cited or BD-confirmed scenario input",
            "Follow-up": assumptions[key]["follow_up"] if key in assumptions else "",
        } for key, value in result["base_inputs"].items()], hide_index=True)
    if result["premium_warning"]:
        st.warning("Price premium above 15%. Confirm the incumbent comparison and commercial rationale.")
    if result["price_pain_warning"]:
        st.warning("Price is the cited primary reason for switching and lowers the modelled win estimate. Confirm the like-for-like rate comparison.")
    st.markdown("**Price premium sensitivity**")
    st.dataframe([{
        "Price premium": f"{row['premium']}%",
        "Modelled win probability": _probability_label({"low": row["low"], "high": row["high"]}),
        "Flag": "Price premium above 15%" if row["warning"] else "",
    } for row in result["sensitivity"]], hide_index=True)
    with st.expander("Model drivers"):
        st.caption("Ranked by the change in model log-odds across each input’s historical range.")
        st.dataframe([{
            "Input": LABELS[row["feature"]], "Direction as input rises": row["direction"].capitalize(),
            "Log-odds span": round(row["log_odds_span"], 3),
        } for row in result["drivers"]], hide_index=True)
    with st.expander("Most similar historical deals", expanded=True):
        if result["comparables"]:
            st.caption("Matched on " + ", ".join(result["matching_dimensions"]).lower()
                       + ". Source: Historical Opportunities workbook, Historical Opportunities sheet.")
            st.dataframe([{
                "Deal ID": row["id"], "Industry": row["industry"], "Geographic fit": f"{row['geo_fit']:.1%}",
                "Primary pain": row["pain"], "Serviceable parcels/day": _number(row["vol_serv"], 0) if row["vol_serv"] is not None else "—",
                "Outcome": row["outcome"], "Lost reason": row["lost_reason"] or "—",
            } for row in result["comparables"]], hide_index=True)
        else:
            st.caption("Add a verified matching input to rank comparable deals.")
    _show_assumptions([], result["follow_ups"])
    if result["sources"]:
        with st.expander("Win model inputs and citations"):
            st.dataframe([{**row, "value": str(row["value"]), "feature": LABELS.get(row["feature"], "Historical industry")}
                          for row in result["sources"]], hide_index=True)


@st.cache_data(show_spinner=False)
def _revenue_reference(history_revision):
    return historical_revenue_reference(load_history())


def _show_opportunity_score(result, scope, pricing) -> None:
    st.metric("Score out of 100", _number(result["base_score"], 2), help="Base-case opportunity score")
    st.caption(f"Sensitivity · {_range_text(result['sensitivity'])}")
    if result["indicative"]:
        st.caption("INDICATIVE, based on assumptions · Uses the base-case economics in Pricing.")
    st.caption(result["formula"])
    points = result["components"]
    missing = [row["name"] for row in result["components"] if row["points"] is None]
    if missing:
        st.info("Components without evidence contribute zero base points and vary across their full point scale in sensitivity · " + ", ".join(missing))
    if points:
        names = [row["name"] for row in points]
        chart = go.Figure()
        chart.add_bar(x=[row["base_points"] for row in points], y=names, orientation="h", name="Base case", marker_color="#213B54")
        chart.update_layout(xaxis={"title": "Base-case score points", "range": [0, 30]},
                            yaxis={"autorange": "reversed", "automargin": True}, height=300,
                            margin={"t": 12, "b": 55, "l": 8, "r": 12}, legend={"orientation": "h", "y": -0.25})
        st.plotly_chart(chart, width="stretch", config={"displayModeBar": False})
    st.dataframe([{
        "Component": row["name"], "Maximum points": row["weight"],
        "Base points": round(row["base_points"], 2),
        "Sensitivity": _range_text({key: f"{value:.2f}" for key, value in (row["points"] or {"low": 0, "high": row["weight"]}).items()}),
        "Basis": row["basis"],
    } for row in result["components"]], hide_index=True)
    if reference := result["reference"]:
        st.caption(
            f"Historical revenue reference · {reference['count']} deals, "
            f"€{reference['low']:,.0f}–€{reference['high']:,.0f} per year. "
            "Source: Historical Opportunities and Pricing Workbook."
        )
        st.caption("ASSUMPTION · The historical reference prices each deal at its observed average weight and the balanced Peninsula rate. Confirm the historical weight and lane mixes with Finance.")
    if missing:
        _show_assumptions([], list(dict.fromkeys([*scope["follow_ups"], *pricing["follow_ups"]])))


def _show_citations(evidence_ids, evidence) -> None:
    for key in dict.fromkeys(evidence_ids):
        source = evidence[key]
        st.text(f"{key} · {source['document']} · {source['section']}\n“{source['quote']}”")


def _show_evidence_text(claim, evidence, *, citations=True) -> None:
    st.text(claim.text)
    if citations:
        _show_citations(claim.evidence_ids, evidence)
    else:
        st.caption("Evidence · " + ", ".join(dict.fromkeys(claim.evidence_ids)))


def _decision_tab(strategy_input, score, scope, pricing, win, risk, changed_by_bd):
    if strategy_input is None:
        st.info("Extract a cited opportunity profile to assess the decision.")
        return None

    current = st.session_state.get("opportunity_strategy")
    draft = current[1] if current is not None and current[0] == strategy_input else None
    card = st.container(border=True)
    if draft is None and st.button("Generate decision and strategy", type="primary"):
        try:
            with st.spinner("Drafting the strategy and checking its evidence…"):
                draft = generate_strategy(strategy_input)
                st.session_state.opportunity_strategy = (strategy_input, draft)
        except (MissingAPIKeyError, GeminiAuthenticationError, GeminiRateLimitError) as error:
            st.error(str(error))
        except StrategyValidationError as error:
            st.error(str(error))
        except (ValidationError, RuntimeError, OSError):
            st.error("The strategy could not be generated. Retry to continue.")

    required = strategy_input["pricing"]["strategy_constraints"]["required_verdict"]
    evidence = strategy_input["evidence"]
    with card:
        st.markdown("**Verdict**")
        if changed_by_bd:
            st.badge("changed by BD", color="orange")
        if required:
            st.error(f"{required} · Actual contribution margin is below the automatic no-go threshold of "
                     f"{pricing['guardrails']['auto_no_go_below']}.")
        elif draft is not None:
            st.subheader(draft.verdict, anchor=False)
        else:
            verdict = provisional_verdict(scope, pricing, risk)
            st.subheader(verdict, anchor=False)
            st.caption("Provisional verdict from the current scenario. Generate the decision and strategy for the cited narrative.")
            if verdict in ("GO", "GO PARTIAL"):
                st.text(scope["offer"]["lot"])
        if draft is not None and draft.lot:
            st.text(draft.lot)

        metrics = st.columns(4)
        metrics[0].metric("Opportunity score", _number(score["base_score"], 2))
        metrics[0].caption(f"Sensitivity · {_range_text(score['sensitivity'])}")
        if score["indicative"]:
            metrics[0].caption("INDICATIVE, based on assumptions")
        metrics[1].metric("Win probability", f"{win['base_probability']:.1%}")
        metrics[1].caption(f"Sensitivity · {_probability_label(win['probability'])}")
        metrics[2].metric("Risk score", _number(risk["base_score"], 2))
        metrics[2].caption(f"{risk['base_level']} · Sensitivity {_range_text(risk['score'])}")
        recommended = draft.recommended_scenario.capitalize() if draft is not None and draft.recommended_scenario else "—"
        metrics[3].metric("Recommended scenario", recommended)
        if draft is not None:
            st.markdown("**Reasons**")
            for reason in draft.reasons:
                _show_evidence_text(reason, evidence, citations=False)
            with st.expander("Verdict sources"):
                _show_citations([key for reason in draft.reasons for key in reason.evidence_ids], evidence)

    if draft is not None:
        st.markdown("**Executive summary**")
        for line in draft.executive_summary:
            _show_evidence_text(line, evidence, citations=False)
        with st.expander("Executive summary sources"):
            _show_citations([key for line in draft.executive_summary for key in line.evidence_ids], evidence)
    st.subheader("Opportunity score breakdown", anchor=False)
    _show_opportunity_score(score, scope, pricing)
    return draft


def _show_strategy(draft, strategy_input, pricing) -> None:
    if draft is None:
        st.info("Generate the decision and strategy in the Decision tab.")
        return
    evidence = strategy_input["evidence"]
    _show_evidence_text(draft.commercial_strategy, evidence)
    st.markdown("**Risk assessment**")
    _show_evidence_text(draft.risk_assessment, evidence)

    st.subheader("Negotiation plan", anchor=False)
    if not draft.negotiation:
        st.info("Confirm the pricing basis to prepare negotiation plans for eligible scenarios.")
    for plan in draft.negotiation:
        quote = pricing["scenarios"][plan.scenario]["price_eur"]
        with st.expander(f"{plan.scenario.capitalize()} · €{quote:.3f} per parcel"):
            st.caption(f"Minimum blended rate for the current scope · €{pricing['walk_away_eur']:.3f} per parcel")
            for label, claim in (("When to use", plan.when_to_use), ("Concessions", plan.concessions),
                                 ("Walk-away point", plan.walk_away)):
                st.markdown(f"**{label}**")
                _show_evidence_text(claim, evidence)

    st.subheader("Ranked follow-ups", anchor=False)
    for rank, step in enumerate(draft.follow_ups, 1):
        with st.expander(f"{rank}. {step.action}", expanded=rank == 1):
            st.text(f"Owner · {step.owner}")
            st.text(step.question)
            _show_citations(step.evidence_ids, evidence)

    st.subheader("Client email draft", anchor=False)
    st.code(f"Subject: {draft.client_email.subject}\n\n{draft.client_email.body}", language=None, wrap_lines=True)


def _show_pipeline(entries, current_analysis) -> None:
    if not entries:
        st.info("Extract an opportunity profile to start the session pipeline.")
        return

    rows = rank_entries(entries.values())
    st.caption("Expected annual contribution = balanced serviceable annual revenue × win probability × actual balanced margin. "
               "The ranking uses the base case. Indicative economics are marked and remain subject to confirmation.")
    st.dataframe([{
        "Rank": row["rank"], "Opportunity": row["name"], "Verdict": row["verdict"],
        "Expected annual contribution": f"€{row['base_expected']:,.0f}" if row["base_expected"] is not None else "Pending",
        "Contribution sensitivity": _range_text(row["expected"], "€", decimals=0),
        "Pricing basis": "Indicative" if row["indicative"] else "Modeled" if row["base_revenue"] is not None else "Pending",
        "Opportunity score": _number(row["base_score"], 2) if row["base_score"] is not None else "Pending",
        "Risk level": row["base_risk_level"] or row["risk_level"],
        "Serviceable annual revenue": f"€{row['base_revenue']:,.0f}" if row["base_revenue"] is not None else "Pending",
        "Win probability": f"{row['base_probability']:.1%}" if row["base_probability"] is not None else _probability_label(row["probability"]),
        "Balanced margin": f"{row['margin']:.1%}" if row["margin"] is not None else "Pending",
        "Main risk": row["main_risk"], "Next action": row["next_action"],
    } for row in rows], hide_index=True, column_config={"Rank": st.column_config.NumberColumn(format="%d")})
    if current_analysis:
        _show_sources_link("Pipeline", "View current opportunity sources")
    metrics = ranking_metrics(rows)
    if not metrics:
        st.info("The ranking becomes available when an opportunity has balanced pricing and a win estimate.")
        return
    saved = st.session_state.get("pipeline_explanation")
    explanation = saved[1] if saved is not None and saved[0] == metrics else None
    if st.button("Explain the ranking"):
        try:
            with st.spinner("Explaining the ranked metrics…"):
                explanation = explain_ranking(metrics)
                st.session_state.pipeline_explanation = (metrics, explanation)
        except (MissingAPIKeyError, GeminiAuthenticationError, GeminiRateLimitError) as error:
            st.error(str(error))
        except (ValidationError, ValueError, RuntimeError, OSError):
            st.error("The ranking explanation could not be validated. Try generating it again.")
    if explanation:
        st.text(explanation)


def _show_risk(report) -> None:
    if report is None:
        st.info("Extract an opportunity profile to see the risk assessment.")
        return

    score = report["score"]
    st.metric("Risk out of 100", _number(report["base_score"], 2), help="Base-case risk. Higher scores indicate greater risk.")
    st.caption(f"{report['base_level']} · Sensitivity {_range_text(score)} ({report['level']})")
    medium, high = LEVEL_THRESHOLDS
    gauge = {
        "axis": {"range": [0, 100], "tickvals": [0, medium, high, 100]},
        "bar": {"color": "#213B54", "thickness": 0.3},
        "steps": [
            {"range": [0, medium], "color": "#CFE8D8"},
            {"range": [medium, high], "color": "#F8E3B4"},
            {"range": [high, 100], "color": "#F5C9CB"},
        ],
    }
    chart = go.Figure(go.Indicator(mode="gauge", value=report["base_score"], gauge=gauge))
    chart.update_layout(height=215, margin={"t": 16, "b": 24, "l": 30, "r": 30})
    st.plotly_chart(chart, width="stretch", config={"displayModeBar": False})
    st.caption(f"Low below {medium} · Medium from {medium} to below {high} · High from {high}")
    st.caption("The three categories have equal weight, and rules have equal weight within a category.")

    if report["auto_no_go"]:
        st.error("Automatic no-go. The balanced contribution margin is below 9%.")
    for column, category in zip(st.columns(len(CATEGORIES)), CATEGORIES):
        with column:
            st.metric(category, _number(report["base_sub_scores"][category], 2))
            st.caption(f"Sensitivity · {_range_text(report['sub_scores'][category])}")

    for category in CATEGORIES:
        with st.expander(f"{category} risk rules"):
            for rule in report["rules"]:
                if rule["category"] != category:
                    continue
                points = _range_text({bound: f"{value:.2f}" for bound, value in rule["points"].items()})
                st.markdown(f"**{rule['name']}** · {rule['base_points']:.2f} base points · Sensitivity {points} · {rule['status']}")
                st.write(rule["reason"])
                if rule["base_basis"]:
                    st.caption(f"ASSUMPTION · {rule['base_basis']}")
                for source in rule["sources"]:
                    st.text(f"{source['document']} · {source['section']}\n“{source['quote']}”")
                if rule["follow_up"]:
                    st.text(f"Follow-up · {rule['follow_up']}")


@st.cache_data(show_spinner=False)
def _backtest_results(history_revision):
    return backtest(load_history())


def _show_backtest() -> None:
    result = _backtest_results(HIST.stat().st_mtime_ns)
    columns = st.columns(2)
    columns[0].metric("Mean ROC AUC", f"{result['auc']:.3f}")
    columns[1].metric("Mean accuracy", f"{result['accuracy']:.1%}")
    st.caption(
        f"Five stratified folds on {result['n']} historical deals. Accuracy uses a 50% threshold. "
        "The starter benchmark is about 0.69 AUC. This check uses held-out folds in dataset order."
    )
    st.caption(f"Historical timing has {result['date_granularity']} granularity. Exact bid dates are needed for point-in-time validation.")
    with st.expander("Calibration · held-out predictions", expanded=True):
        st.dataframe([{
            "Probability band": row["band"], "Deals": row["count"],
            "Mean predicted": f"{row['predicted']:.1%}" if row["count"] else "—",
            "Observed win rate": f"{row['observed']:.1%}" if row["count"] else "—",
        } for row in result["calibration"]], hide_index=True)
    with st.expander("Historical EDA figures"):
        figures = Path(__file__).resolve().parent / "analysis" / "figures"
        for path in sorted(figures.glob("*.png")):
            st.image(str(path))


@st.cache_data(show_spinner=False, max_entries=8)
def _client_deck_downloads(slides):
    return client_deck(slides=slides), client_deck_pdf(slides)


def _show_client_deck(profile, scope, pricing, reconciliation, checks):
    if profile is None:
        st.info("Extract the opportunity profile to prepare the client proposal.")
        return
    if hold := pricing.get("export_hold"):
        st.warning(hold + " Proposal downloads omit prices.")
    else:
        st.caption("The proposal reflects the current scope and available pricing. Review it before sharing.")
    slides = proposal_slides(profile=profile, scope=scope, pricing=pricing, reconciliation=reconciliation, checks=checks)
    pptx, pdf = _client_deck_downloads(slides)
    powerpoint, printable = st.columns(2)
    powerpoint.download_button(
        "Download PowerPoint", data=pptx, file_name="enterprise-shipping-proposal.pptx",
        mime="application/vnd.openxmlformats-officedocument.presentationml.presentation", on_click="ignore",
    )
    printable.download_button("Download PDF", data=pdf, file_name="enterprise-shipping-proposal.pdf",
                              mime="application/pdf", on_click="ignore")


def _show_contradictions(result: Reconciliation) -> None:
    if result.unverified_contradictions:
        st.warning("Some proposed contradictions could not be verified against their citations.")
    if not result.contradictions:
        st.info("The reconciliation returned no verified contradictions.")
    for conflict in result.contradictions:
        with st.container(border=True):
            st.text(conflict.topic)
            for start in range(0, len(conflict.statements), 2):
                group = conflict.statements[start:start + 2]
                for index, (column, statement) in enumerate(zip(st.columns(len(group)), group), start):
                    with column:
                        if index == conflict.preferred_index:
                            st.badge("Preferred position", color="orange")
                        st.text(statement.who)
                        st.text(statement.what)
                        location = [statement.source_doc, statement.source_section]
                        if statement.source_date is not None:
                            location.append(statement.source_date)
                        st.text(" · ".join(location))
                        st.text(statement.quote)
            st.markdown("**Why this position**")
            st.text(conflict.reason)
            st.markdown("**Follow-up question**")
            st.text(conflict.follow_up_question)


def _profile_tab(demo_snapshot=None):
    chunks = st.session_state.ingest_chunks
    if not chunks:
        st.write("Upload opportunity files or load a demo to extract a cited profile.")
        return {}
    if "opportunity_profile" not in st.session_state and st.button("Extract profile", type="primary"):
        try:
            progress = st.progress(0, text="Extracting profile and validating citations")
            try:
                st.session_state.opportunity_profile = extract_profile(chunks)
                st.session_state.pop("opportunity_checks", None)
                progress.progress(100, text="Cited profile ready")
            except Exception:
                progress.empty()
                raise
        except (MissingAPIKeyError, GeminiAuthenticationError, GeminiRateLimitError) as error:
            st.error(str(error))
        except (ValidationError, RuntimeError, OSError):
            st.error("The profile could not be extracted. Retry the request to continue.")

    profile = st.session_state.get("opportunity_profile")
    today = date.today()
    result = st.session_state.get("opportunity_reconciliation")
    if result is not None and result.checks.as_of != today:
        if demo_snapshot is not None:
            result = refresh_reconciliation_dates(result, profile, today)
            st.session_state.opportunity_reconciliation = result
        else:
            st.session_state.pop("opportunity_reconciliation", None)
            result = None
    if profile is not None and result is None and st.button("Reconcile evidence", type="primary"):
        try:
            progress = st.progress(0, text="Reconciling sources and checking dates and figures")
            try:
                result = reconcile_profile(profile, chunks, as_of=today)
                st.session_state.opportunity_reconciliation = result
                progress.progress(100, text="Reconciliation ready")
            except Exception:
                progress.empty()
                raise
        except (MissingAPIKeyError, GeminiAuthenticationError, GeminiRateLimitError) as error:
            st.error(str(error))
        except (ValidationError, RuntimeError, OSError):
            st.error("The evidence could not be reconciled. Retry the request to continue.")

    checks = result.checks if result is not None else st.session_state.get("opportunity_checks")
    if checks is None or checks.as_of != today:
        checks = run_checks(chunks, profile, as_of=today)
        st.session_state.opportunity_checks = checks
    _show_source_checks(checks)
    _show_audit_follow_ups(chunks)
    if result is not None:
        st.markdown("**Contradictions**")
        _show_contradictions(result)
    if profile is not None:
        _show_profile(profile)
    overrides = _show_assumption_editor(profile, result) if profile is not None else {}
    questions = (
        result.follow_up_questions if result is not None else collect_follow_up_questions(checks, profile)
    )
    if overrides:
        questions = list(dict.fromkeys([*questions, *apply_overrides(profile, overrides).follow_up_questions]))
    if questions:
        with st.expander("Follow-up questions"):
            st.dataframe({"Question": questions}, hide_index=True)
    return overrides


def _show_workspace_navigation():
    labels = [label for label, _, _ in TABS]
    st.session_state.mobile_section = st.session_state.get("workspace_tab") or labels[0]

    def open_from_menu():
        st.session_state.workspace_tab = st.session_state.mobile_section

    with st.container(key="mobile-navigation"):
        st.selectbox("Open section", labels, key="mobile_section", on_change=open_from_menu)
    return st.tabs(labels, key="workspace_tab", on_change="rerun")


def _show_about():
    st.html(architecture_diagram())
    st.caption("The language model reads evidence and drafts recommendations. Python calculates feasibility, pricing, win probability and scores.")


def main() -> None:
    st.set_page_config(
        page_title="Enterprise Opportunity Copilot | Amazon Shipping",
        page_icon=":material/local_shipping:",
        layout="wide",
    )
    st.session_state.setdefault("upload_revision", 0)
    st.session_state.setdefault("demo", None)
    st.session_state.setdefault("demo_error", None)

    with st.sidebar:
        st.header("Opportunity inputs")
        uploads = st.file_uploader(
            "Upload files",
            type=FILE_TYPES,
            accept_multiple_files=True,
            key=f"opportunity_files_{st.session_state.upload_revision}",
            on_change=_use_uploads,
            help="Select all files that belong to one opportunity.",
        )
        st.divider()
        for name, filename in DEMO_FILES.items():
            st.button(
                f"Load demo: {name}",
                key=f"demo_{filename}",
                on_click=_load_demo,
                args=(name, filename),
                width="stretch",
            )
        if st.session_state.demo:
            st.button("Clear demo", on_click=_use_uploads, type="tertiary")
        if st.session_state.demo_error:
            st.warning(st.session_state.demo_error)

    demo = st.session_state.demo
    demo_snapshot = None
    if demo:
        name, filename, contents, demo_snapshot = demo
        source_label = f"{name} demo selected"
        files = [(filename, contents)]
    else:
        source_label = "Opportunity files selected"
        files = [(upload.name, upload.getvalue()) for upload in uploads]

    st.html(WORKSPACE_STYLE)
    st.html(HERO)
    progress = st.progress(5, text="Loading cached source evidence") if st.session_state.pop("demo_loading", False) else None

    def stage(percent, label):
        if progress is not None:
            progress.progress(percent, text=label)

    _read_selected_files(files, demo_snapshot)
    if files:
        with st.container(border=True):
            st.markdown(f"**{source_label}**")
            for filename, _ in files:
                st.text(filename)
            chunks = st.session_state.ingest_chunks
            if chunks:
                sections = "section" if len(chunks) == 1 else "sections"
                st.caption(f"Read {len(chunks)} source {sections}.")
            if demo_snapshot is not None:
                st.caption("Offline demo · curated, source-cited analysis")
            if st.session_state.ingest_errors:
                st.warning("Some files could not be read.")
                for error in st.session_state.ingest_errors:
                    st.text(error)
    else:
        st.info("Open Opportunity inputs to upload files for one opportunity or load an offline demo.")

    tabs = _show_workspace_navigation()
    stage(15, "Loading the cited profile")
    with tabs[1], st.container(border=True):
        st.subheader(TABS[1][1], anchor=False)
        st.caption(TABS[1][2])
        _show_sources_link(TABS[1][0])
        overrides = _profile_tab(demo_snapshot)
    original = st.session_state.get("opportunity_profile")
    profile = original
    if overrides:
        profile = apply_overrides(profile, overrides)
    reconciliation = st.session_state.get("opportunity_reconciliation")
    stage(30, "Reconciliation and deadline checks ready")
    offline_baseline = demo_snapshot is not None and not overrides
    chunks = st.session_state.ingest_chunks
    stage(40, "Loading service feasibility")
    scope = assess_profile(profile, reconciliation, chunks=chunks) if profile is not None else None
    stage(52, "Loading pricing scenarios")
    pricing = price_opportunity(scope, chunks, fx=overrides.get("fx", WORKBOOK_FX)) if scope is not None else None
    if pricing is not None and "fx" in overrides:
        pricing["bd_fx"] = overrides["fx"]
        pricing["follow_ups"].append("Can Finance confirm the BD's USD-per-EUR scenario rate?")
    stage(64, "Loading win probability and comparables")
    win = assess_win(profile, scope, reconciliation) if scope is not None else None
    checks = reconciliation.checks if reconciliation is not None else st.session_state.get("opportunity_checks")
    stage(76, "Loading opportunity and risk scores")
    risk = assess_risk(profile, scope, pricing, checks, reconciliation, win=win) if scope is not None and checks is not None else None
    score = opportunity_score(scope, pricing, win, _revenue_reference(HIST.stat().st_mtime_ns)) if scope is not None else None
    strategy_input = build_strategy_input(profile, reconciliation or checks, scope, pricing, win, score, risk) if risk is not None else None
    stage(88, "Validating the cached decision and strategy")
    if offline_baseline and strategy_input is not None:
        current = st.session_state.get("opportunity_strategy")
        if current is None or current[0] != strategy_input:
            saved_draft = cached_strategy(demo_snapshot, strategy_input)
            if saved_draft is not None:
                st.session_state.opportunity_strategy = (strategy_input, saved_draft)
    draft = None
    entries = st.session_state.setdefault("pipeline_entries", {})
    for tab, (label, heading, description) in zip(tabs, TABS):
        if label == "Profile & Contradictions":
            continue
        with tab, st.container(border=True):
            st.subheader(heading, anchor=False)
            st.caption(description)
            if label not in {"Decision", "Sources", "Pipeline", "About / How it works"}:
                _show_sources_link(label)
            if label == "Decision":
                draft = _decision_tab(strategy_input, score, scope, pricing, win, risk, bool(overrides))
                _show_sources_link(label)
                if strategy_input is not None:
                    company_fact = _reported(profile.company, reconciliation)
                    company = company_fact.value if company_fact is not None else (demo[0] if demo else files[0][0])
                    required = strategy_input["pricing"]["strategy_constraints"]["required_verdict"]
                    verdict = required or (draft.verdict if draft else f"{provisional_verdict(scope, pricing, risk)} (provisional)")
                    entries[st.session_state.assumption_key] = snapshot(company, verdict, score, pricing, win, risk,
                                                                        strategy=draft, scope=scope)
            elif label == "Feasibility":
                _show_feasibility(scope)
            elif label == "Pricing":
                _show_opportunity_pricing(pricing, scope)
            elif label == "Win Probability":
                _show_win_probability(win)
            elif label == "Risk":
                _show_risk(risk)
            elif label == "Strategy & Follow-ups":
                _show_strategy(draft, strategy_input, pricing)
            elif label == "Backtest & EDA":
                _show_backtest()
                _show_historical_checks()
            elif label == "Client Deck":
                if tab.open:
                    _show_client_deck(profile, scope, pricing, reconciliation, checks)
            elif label == "Sources":
                if tab.open:
                    _show_source_register(build_sources(
                        chunks=st.session_state.ingest_chunks, original=original, profile=profile, checks=checks,
                        reconciliation=reconciliation, scope=scope, pricing=pricing, win=win, score=score, risk=risk,
                        strategy=draft, evidence=strategy_input["evidence"] if strategy_input else None,
                        audit_flags=source_trap_flags(st.session_state.ingest_chunks), format_value=_value_text,
                    ))
            elif label == "Pipeline":
                if tab.open:
                    _show_pipeline(entries, strategy_input is not None)
            elif label == "About / How it works":
                if tab.open:
                    _show_about()

    stage(100, "Demo ready · decision, client exports and sources available")
    st.caption(ACADEMIC_FOOTER)


if __name__ == "__main__":
    main()
