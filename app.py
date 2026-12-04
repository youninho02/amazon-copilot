"""Streamlit entry point for the Amazon Shipping opportunity workflow."""

import csv
import json
import re
from datetime import date, datetime, timezone
from hashlib import sha256
from io import StringIO
from pathlib import Path

import plotly.graph_objects as go
import streamlit as st
from pydantic import ValidationError

from copilot.assumptions import BD_SOURCE, FIELDS, MIX_FIELDS, apply_overrides
from copilot.audit import accepted_traps, source_trap_flags
from copilot.deck import ACADEMIC_FOOTER, client_deck, client_deck_pdf, proposal_slides
from copilot.demo import DEMO_FILES, cached_strategy, load_demo_snapshot
from copilot.display import euro_price, euro_total, percent, percent_points, profile_value, prose, range_text, score_text, volume, whole
from copilot.extract import OpportunityEvidence, OpportunityProfile, ReportedFact, extract_profile
from copilot.feasibility import _mix, _reported, assess_profile
from copilot.historical import HIST, PERCENT_UNITS, load_history
from copilot.ingest import FILE_TYPES, IngestError, ingest_file
from copilot.llm import GeminiAuthenticationError, GeminiRateLimitError, MissingAPIKeyError, configured_model
from copilot.pipeline import explain_ranking, rank_entries, ranking_metrics, snapshot
from copilot.pricing import ADDONS, BANDS, FX_ASSUMPTION, GUARDRAILS, MAX_KG, SCENARIOS, TIERS, WORKBOOK_FX, _RATIONALE, fx_sensitivity, price_opportunity, volume_tier
from copilot.reconcile import (
    OpportunityChecks, Reconciliation, collect_follow_up_questions, reconcile_profile, refresh_reconciliation_dates, run_checks,
)
from copilot.risk import CATEGORIES, LEVEL_THRESHOLDS, assess_risk
from copilot.scoring import historical_revenue_reference, opportunity_score
from copilot.sources import build_sources
from copilot.strategist import build_strategy_input, resolve_strategy
from copilot.ui import WORKSPACE_STYLE, architecture_diagram
from copilot.win_model import LABELS, M, assess_win, backtest


DEMO_DIR = Path(__file__).resolve().parent / "data" / "raw"
EVALUATION_FILE = DEMO_DIR.parent / "evaluation.json"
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
            if contents:
                chunks.append({"doc": filename, "section": "Document", "text": "", "date_if_any": None,
                               "read_question": f"Can you resend {filename} as a readable, supported file?"})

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


def _show_profile(profile: OpportunityProfile) -> None:
    rows = []
    fields = (*OpportunityEvidence.model_fields, "daily_volume_total")
    for name in fields:
        field = getattr(profile, name)
        observations = field if isinstance(field, list) else [field]
        if isinstance(field, ReportedFact):
            observations = [field, *field.alternatives]
        for observation in observations:
            rows.append({
                "Field": name.replace("_", " ").capitalize(),
                "Value": profile_value(observation.value, name),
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
                             "Field": _assumption_label(field), "Before": profile_value(previous, field),
                             "After": profile_value(candidate.get(field, original), field),
                             "Action": "Restored source" if reset else "changed by BD", "Reason": reason.strip()}
                    entries = [entry]
                    if replaced_volume:
                        other, discarded = replaced_volume
                        entries.append({"When (UTC)": changed_at, "Field": _assumption_label(other),
                                        "Before": profile_value(discarded, other),
                                        "After": profile_value(_original_input(profile, other, reconciliation), other),
                                        "Action": "Restored source", "Reason": "Replaced by the new volume input"})
                    edits[file_key] = {"values": candidate, "log": [*log, *entries]}
                    st.rerun()
        if values:
            st.badge("changed by BD", color="orange")
            st.dataframe([{"Assumption": _assumption_label(key), "Scenario value": profile_value(value, key)}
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
                "Reported total": percent_points(issue.value.total_pct),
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
            st.write(f"Reported {percent_points(issue.reported_value)}. Implied {percent_points(issue.implied_value)}.")
            st.text(prose(issue.calculation))
            st.text(f"ASSUMPTION · {prose(issue.assumption)}")
            for source in issue.sources:
                st.text(f"{source.source_doc} · {source.source_section}")
                st.text(source.quote)


def _show_suspicious_instructions(flags) -> None:
    for item in flags:
        if item.trap.id == "T51":
            st.warning("Suspicious instruction excluded from model input.")
            st.text(f"{item.source_doc} · {item.source_section}\n“{item.quote}”")


def _show_audit_follow_ups(flags) -> None:
    _show_suspicious_instructions(flags)
    if flags:
        with st.expander("Audit follow-ups for these documents"):
            st.dataframe([
                {
                    "ID": item.trap.id,
                    "Flag": prose(item.trap.title),
                    "Matched source": f"{item.source_doc} · {item.source_section}",
                    "Quote": item.quote,
                    "Follow-up": prose(item.trap.follow_up),
                } for item in flags
            ], hide_index=True)


def _show_audit_catalog() -> None:
    with st.expander("Accepted trap checks"):
        st.dataframe([
            {"ID": trap.id, "Flag": prose(trap.title), "Source": trap.source, "Follow-up": prose(trap.follow_up)}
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
        st.text(f"Five-fold validation · ROC AUC {percent(validation['auc'])} · Accuracy {percent(validation['accuracy'])}")
        st.caption(f"Saved model’s original cross-validation AUC · {percent(M['cv_auc'])}")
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
        tier = st.selectbox("Serviceable parcels/day", TIERS, index=len(TIERS) - 1)
    with right:
        band = st.selectbox(
            "Workbook weight band", [band for band in BANDS if band <= MAX_KG],
            format_func=lambda weight: f"Up to {weight:g} kg",
        )
    prices = fx_sensitivity(tier, band)
    st.caption(
        f"Illustrative Peninsula price per parcel at {percent(SCENARIOS['balanced'])} margin · "
        + " · ".join(f"FX {fx:.2f} {euro_price(price)}" for fx, price in prices.items())
    )


def _show_assumptions(assumptions, follow_ups, *, expanded=False) -> None:
    if assumptions or follow_ups:
        with st.expander("Assumptions and follow-up questions", expanded=expanded):
            for assumption in assumptions:
                st.text(f"ASSUMPTION · {prose(assumption)}")
            for question in follow_ups:
                st.text(prose(question))


def _show_feasibility(scope) -> None:
    if scope is None:
        st.info("Extract an opportunity profile to see the serviceable parcel range.")
        return
    columns = st.columns(2)
    columns[0].metric("Declared parcels/day", range_text(scope["declared"], whole))
    base = scope["base_case"]
    counted = scope.get("count_evidence", {})
    revised_scope = counted.get("revised_scope")
    label = "Revised-scope parcels/day" if revised_scope is not None else "Serviceable parcels/day"
    columns[1].metric(label, whole(base["serviceable"]) if base["serviceable"] is not None else "Pending")
    if scope.get("provisional_sizing"):
        columns[1].caption("ASSUMPTION · Confirm the eligible shipment mix before quoting.")
    if scope["serviceable"] is not None:
        columns[1].caption(f"Sensitivity · {range_text(scope['serviceable'], whole, suffix=' parcels/day')}")
    if scope["conversion"]:
        st.text(prose(scope["conversion"]))
    if dispatch := scope.get("weekly_dispatch"):
        st.caption(
            f"Sensitivity at {dispatch['days']} dispatch days/week · {whole(dispatch['volume'])} parcels per dispatch day "
            f"· tier {volume_tier(dispatch['volume'])}. Planning uses seven delivery days."
        )
    if scope.get("read_questions"):
        st.warning("Some evidence needs clarification before a bid can be sized.")
        for question in scope["read_questions"]:
            st.text(question)
    if counted:
        amount = range_text(counted["serviceable_count"], whole)
        if revised_scope is not None:
            names = revised_scope or "No eligible groups"
            st.caption(f"Revised scope only · {names} · {amount} parcels / {counted['period']}. A new award is required.")
        else:
            st.caption(f"Eligible count · {amount} parcels / {counted['period']}")
        st.dataframe([{
            "Group": row["name"], "Parcels in planning period": whole(row["count"]),
            "Share of counted volume": percent(row["share"]), "Eligibility": row["status"],
        } for row in counted["rows"]], hide_index=True)
    st.caption(f"Base-case geographic fit · {percent(base['geo_fit'])} · Sensitivity {range_text(scope['geo_fit'], percent)}")
    if scope["not_served_regions"]:
        st.text("Not served · " + ", ".join(scope["not_served_regions"]))

    if scope["declared"] is not None and not scope.get("read_questions"):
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
            hovertemplate="%{y} · %{x:,.0f} parcels/day<extra></extra>",
        ))
        waterfall.update_layout(xaxis={"title": "Parcels/day", "tickformat": ",d", "automargin": True},
                                yaxis={"autorange": "reversed", "automargin": True},
                                height=370, margin={"t": 12, "b": 12, "l": 8, "r": 12})
        st.plotly_chart(waterfall, width="stretch", config={"displayModeBar": False})
    if scope["separate_returns"] is not None:
        st.caption(f"Returns excluded from the offer · {range_text(scope['separate_returns'], whole, suffix=' parcels/day')}")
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
            key: euro_price(value)[1:].replace(",", "") if key == "EUR per parcel" and isinstance(value, (int, float)) else
            "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")) else value
            for key, value in row.items()
        })
    return output.getvalue().encode("utf-8-sig")


def _revenue_sensitivity_text(scenario, scope) -> str:
    bounds = scenario.get("annual_revenue_eur")
    if bounds is None:
        volumes = scope.get("serviceable") or {}
        if volumes.get("low") is not None and volumes.get("high") is not None:
            evidence = scope.get("count_evidence", {})
            days = evidence["days"] if evidence.get("partial_year") else 365
            bounds = {key: round(volumes[key] * scenario["price_eur"] * days) for key in ("low", "high")}
    return range_text(bounds, euro_total)


def _show_opportunity_pricing(report, scope, verdict=None) -> None:
    if report is None:
        st.info("Extract an opportunity profile to see the scenarios and rate card.")
        _show_fx_sensitivity()
        return
    if verdict == "NURTURE":
        st.info(report.get("export_hold") or "Confirm the shipment profile before pricing.")
        return
    if report.get("bid_blocker", {}).get("kind") == "mandatory_lot":
        st.warning(report["export_hold"])
        return
    st.write(report["message"])
    show_table = st.table if verdict == "NO-GO" else lambda rows: st.dataframe(rows, hide_index=True)
    if report.get("bd_fx") is not None:
        st.badge("changed by BD", color="orange")
        st.caption(f"ASSUMPTION · Using {report['bd_fx']:g} USD per EUR for this scenario. Confirm with Finance.")
    base = report.get("base_case", {})
    indicative = base.get("indicative")
    if indicative:
        st.warning("INDICATIVE, based on assumptions · Internal planning estimate. Confirm the parcel and postcode mix before issuing rates.")
        st.caption(f"Base-case pricing tier · {base['tier']} · {volume(base['serviceable'])}")
    elif report["tier"] is not None:
        st.caption(f"Pricing tier · {report['tier']} · serviceable floor of {volume(report['tier_basis_daily'])}")
    display = base if indicative else report
    if gap := report.get("soft_target_gap"):
        st.warning(
            f"Buyer target {euro_price(gap['target_eur'])} per parcel is {euro_price(gap['gap_eur'])} below "
            f"the 13% margin floor of {euro_price(gap['floor_eur'])}. Keep the floor and confirm the buyer’s flexibility."
        )
    if comparison := report.get("tier_comparison"):
        st.warning("Tier boundary risk. The service-period average is used for planning. The normal-day prices show the cost if dispatch stays below the boundary.")
        st.table([{"Basis": label, "Parcels/day": whole(row["daily"]), "Tier": row["tier"],
                   **{name.title(): euro_price(price) for name, price in row["prices"].items()}}
                  for label, row in (("Service-period average", comparison["planning"]), ("Normal day", comparison["normal"]))])
    if comparison := report.get("premium_comparison"):
        st.caption("Eligible lots are costed separately. Verification fees are modelled as pass-through.")
        st.table([{"Lot": lot["lot"], "Parcels": whole(lot["count"]), "Tier": lot["tier"],
                   "Verification": ", ".join(f"{whole(count)} × {service} at {euro_price(ADDONS[service])}"
                                             for service, count, _ in lot["fee_items"]),
                   "Total verification fees": euro_total(lot["fees_eur"]),
                   **{name.title(): euro_price(price) for name, price in lot["prices"].items()}}
                  for lot in comparison["lots"]])
        target = comparison["target_eur"]
        st.table([{"Scenario": name.title(), "Blended price incl. fees": euro_price(price),
                   "Buyer target": euro_price(target) if target is not None else "Pending",
                   "Difference per parcel": euro_price(price - target) if target is not None else "Pending"}
                  for name, price in comparison["with_fees_eur"].items()])
    if comparison := report.get("pilot_comparison"):
        reference = f"{euro_price(comparison['reference_eur'])} per {comparison['unit']}"
        floor = f"{euro_price(comparison['floor_eur'])} per parcel"
        message = f"Pilot floor {floor}. Buyer reference {reference}. Confirm the invoice and parcels per order before comparing."
        if comparison["floor_eur"] > comparison["reference_eur"]:
            st.warning("Pilot pricing risk. " + message)
        else:
            st.caption(message)
    if display["scenarios"]:
        st.caption(f"Blended cost · {euro_price(display['cost']['cost_blended'])} per parcel · Pricing Workbook")
        show_table([
            {
                "Scenario": name.capitalize(),
                "Price per parcel": euro_price(item["price_eur"]),
                "Target margin": percent(item["target_margin"]),
                "Guardrail": item["guardrail"],
                ("Service-period revenue" if scope.get("count_evidence", {}).get("partial_year") else "Annual revenue"):
                euro_total(base['scenarios'][name]['base_annual_revenue_eur']) if base else
                range_text(item["annual_revenue_eur"], euro_total),
                **({"Revenue sensitivity": _revenue_sensitivity_text(item, scope)} if base else {}),
                "Annual contribution": range_text(item["annual_contribution_eur"], euro_total),
                "Total contract value (flat-rate estimate)": range_text(
                    item["contract_value_eur"], euro_total, missing="Contract term unconfirmed",
                ),
                "Negotiation use": item["rationale"],
            } for name, item in display["scenarios"].items()
        ])
    if report["margin_at_risk"]:
        st.markdown("**Margin at risk if quoted on declared volume**")
        risk = report["margin_at_risk"]
        if any(item["guardrail"] == "AUTO NO-GO" for item in risk.values()):
            st.error("At least one declared-volume quote triggers automatic no-go.")
        show_table([
            {
                "Scenario": name.capitalize(),
                "Declared tier": item["declared_tier"],
                "Serviceable tier": item["serviceable_tier"],
                "Hypothetical quote": euro_price(item["wrong_quote_eur"]),
                "Real margin": percent(item["real_margin"]),
                "Guardrail": item["guardrail"],
            } for name, item in risk.items()
        ])
    if not display["scenarios"]:
        st.warning("Blended scenarios and the margin-at-risk check need confirmed pricing inputs.")
        show_table([{
            "Scenario": name.capitalize(), "Target margin": percent(margin),
            "Price per parcel": "Pending", "Negotiation use": _RATIONALE[name],
        } for name, margin in SCENARIOS.items()])
    if example := report.get("wrong_tier_example"):
        st.markdown("**Wrong-tier example · 0.75–1 kg workbook band**")
        message = f"{example['status']} · {percent(example['margin'])} real margin"
        if example["status"] == "AUTO NO-GO":
            st.error(message)
        else:
            st.info(message)
        st.caption(f"A {percent(SCENARIOS['conservative'])} target on {volume(example['declared'])} ({example['declared_tier']}) "
                   f"produces a {euro_price(example['quote'])} quote. Delivering {volume(example['serviceable'])} "
                   f"({example['serviceable_tier']}) gives the margin above for this band.")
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

    if verdict == "NO-GO" or report.get("export_hold"):
        st.warning(report.get("export_hold") or "Pricing export is unavailable for a NO-GO opportunity.")
        return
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
        if report["tier"] is not None and any(row["Region"] in offered_regions and row["Status"] == "served" for row in client_rates):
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
            st.dataframe([{"Deal ID": row["id"], "Source row": row["source_row"],
                           "Reported parcels/day": whole(row["reported"]), "Ceiling parcels/day": whole(row["ceiling"])}
                          for row in history.oversize_flags], hide_index=True)
    with st.expander("Historical percentage units"):
        st.dataframe([{"Column": name, "Workbook storage unit": unit, "Display": "Percentage, one decimal"}
                      for name, unit in PERCENT_UNITS.items()], hide_index=True)


def _probability_label(values):
    return range_text(values, percent)


def _show_win_probability(result) -> None:
    if result is None:
        st.info("Extract an opportunity profile to see the win estimate and historical comparables.")
        return
    if hold := result.get("hold"):
        st.info(hold)
        return
    st.metric("Modelled win probability", percent(result["base_probability"]), help="Base-case estimate")
    st.caption(f"Sensitivity · {_probability_label(result['probability'])}")
    if clean_lot := result.get("clean_lot"):
        st.metric("Eligible lot what-if", percent(clean_lot["base_probability"]))
        st.caption(f"Sensitivity · {_probability_label(clean_lot['probability'])}")
        st.caption(f"ASSUMPTION · {clean_lot['assumption']}")
    if result["premium_is_assumption"] and result["premium"] is not None:
        st.caption(f"ASSUMPTION · Premium changed by BD to {percent_points(result['premium'])}. Confirm the incumbent comparison.")
    elif result["premium_is_assumption"]:
        st.caption("ASSUMPTION · The incumbent premium is unknown. The estimate spans the 0.0%–20.0% sensitivity scenarios.")
    else:
        st.caption(f"Reported price premium · {percent_points(result['premium'])}")
    if result["unconfirmed_inputs"]:
        inputs = ", ".join(LABELS[key] for key in result["unconfirmed_inputs"])
        st.caption(f"Conditional range · Unconfirmed inputs vary across their model ranges: {inputs}.")
    with st.expander("Base-case win inputs", expanded=True):
        assumptions = {row["feature"]: row for row in result["base_assumptions"]}
        st.dataframe([{
            "Input": LABELS[key],
            "Base case": percent(value) if key == "geo_fit" else percent_points(value) if key == "price_vs" else
            ("Yes" if value else "No") if key in {"pudo_f", "b2b_f", "weekend_f", "pain_price"} else str(value),
            "Basis": f"ASSUMPTION · {assumptions[key]['reason']}" if key in assumptions else "Cited or BD-confirmed scenario input",
            "Follow-up": assumptions[key]["follow_up"] if key in assumptions else "",
        } for key, value in result["base_inputs"].items()], hide_index=True)
    if result["premium_warning"]:
        st.warning("Price premium above 15.0%. Confirm the incumbent comparison and commercial rationale.")
    if result["price_pain_warning"]:
        st.warning("Price is the cited primary reason for switching and lowers the modelled win estimate. Confirm the like-for-like rate comparison.")
    st.markdown("**Price premium sensitivity**")
    st.dataframe([{
        "Price premium": percent_points(row["premium"]),
        "Modelled win probability": _probability_label({"low": row["low"], "high": row["high"]}),
        "Flag": "Price premium above 15.0%" if row["warning"] else "",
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
                "Deal ID": row["id"], "Industry": row["industry"], "Geographic fit": percent(row["geo_fit"]),
                "Primary pain": row["pain"], "Serviceable parcels/day": whole(row["vol_serv"]) if row["vol_serv"] is not None else "—",
                "Outcome": row["outcome"], "Lost reason": row["lost_reason"] or "—",
            } for row in result["comparables"]], hide_index=True)
        else:
            st.caption("Add a verified matching input to rank comparable deals.")
    _show_assumptions([], result["follow_ups"])
    if result["sources"]:
        with st.expander("Win model inputs and citations"):
            st.dataframe([{**row, "value": percent_points(row["value"]) if row["feature"] == "price_vs" else prose(str(row["value"])),
                           "feature": LABELS.get(row["feature"], "Historical industry")}
                          for row in result["sources"]], hide_index=True)


@st.cache_data(show_spinner=False)
def _revenue_reference(history_revision):
    return historical_revenue_reference(load_history())


def _show_opportunity_score(result, scope, pricing) -> None:
    st.metric("Score out of 100", score_text(result["base_score"]), help="Base-case opportunity score")
    st.caption(f"Sensitivity · {range_text(result['sensitivity'], whole, suffix='/100')}")
    if result["indicative"]:
        st.caption("INDICATIVE, based on assumptions · Uses the base-case economics in Pricing.")
    st.caption(prose(result["formula"]))
    points = result["components"]
    missing = [row["name"] for row in result["components"] if row["points"] is None]
    if missing:
        st.info("Components without evidence contribute zero base points and vary across their full point scale in sensitivity · " + ", ".join(missing))
    if points:
        names = [row["name"] for row in points]
        chart = go.Figure()
        chart.add_bar(x=[row["base_points"] for row in points], y=names, orientation="h", name="Base case", marker_color="#213B54",
                      hovertemplate="%{y} · %{x:.0f} points<extra></extra>")
        chart.update_layout(xaxis={"title": "Base-case score points", "range": [0, 30], "tickformat": ".0f"},
                            yaxis={"autorange": "reversed", "automargin": True}, height=300,
                            margin={"t": 12, "b": 55, "l": 8, "r": 12}, legend={"orientation": "h", "y": -0.25})
        st.plotly_chart(chart, width="stretch", config={"displayModeBar": False})
    st.dataframe([{
        "Component": row["name"], "Maximum points": row["weight"],
        "Base points": whole(row["base_points"]),
        "Sensitivity": range_text(row["points"] or {"low": 0, "high": row["weight"]}, whole),
        "Basis": prose(row["basis"]),
    } for row in result["components"]], hide_index=True)
    if reference := result["reference"]:
        st.caption(
            f"Historical revenue reference · {reference['count']} deals, "
            f"{range_text(reference, euro_total)} per year. "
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
    st.text(prose(claim.text))
    if citations:
        _show_citations(claim.evidence_ids, evidence)
    else:
        st.caption("Evidence · " + ", ".join(dict.fromkeys(claim.evidence_ids)))


def _analyse_strategy(strategy_input, offline_snapshot, analyse):
    if strategy_input is None:
        return None, False
    current = st.session_state.get("opportunity_strategy")
    if current is not None and current[0] == strategy_input:
        return current[1], current[2] if len(current) > 2 else False

    draft = None
    used_template = False
    if offline_snapshot is not None:
        draft = cached_strategy(offline_snapshot, strategy_input)
    elif analyse or strategy_input["pricing"]["strategy_constraints"]["required_verdict"] == "NURTURE":
        try:
            draft, used_template = resolve_strategy(strategy_input)
        except (MissingAPIKeyError, GeminiAuthenticationError, GeminiRateLimitError) as error:
            st.error(str(error))
        except (ValidationError, RuntimeError, OSError):
            st.error("The strategy could not be generated. Select Analyse opportunity to retry.")
    if draft is not None:
        st.session_state.opportunity_strategy = (strategy_input, draft, used_template)
    return draft, used_template


def _passed_deadline_warning(findings) -> str | None:
    passed = [item for item in findings if item["kind"] == "deadline" and item["status"] == "passed"]
    if not passed:
        return None

    milestones = []
    for label, pattern in (
        ("Submission deadline", r"\b(?:submission deadline|offer submission)\b"),
        ("award date", r"\baward (?:date|decision)\b"),
    ):
        days = sorted({date.fromisoformat(item["date"]) for item in passed if re.search(pattern, item["event"], re.I)})
        if days:
            display_dates = ", ".join(f"{day.day} {day:%b %Y}" for day in days)
            milestones.append(f"{label} ({display_dates})")

    follow_up = "Confirm the tender is still open."
    if not milestones:
        return f"A tender deadline has passed. {follow_up} See Profile & Contradictions for dates."
    summary = " and ".join(milestones)
    verb = "has" if len(milestones) == 1 else "have"
    return f"{summary[0].upper()}{summary[1:]} {verb} passed. {follow_up}"


def _decision_tab(strategy_input, draft, score, scope, pricing, win, risk, changed_by_bd, flags, used_template):
    _show_suspicious_instructions(flags)
    if strategy_input is None:
        st.info("Analyse an opportunity to see the decision.")
        return

    required = strategy_input["pricing"]["strategy_constraints"]["required_verdict"]
    verdict = required or (draft.verdict if draft else "NURTURE")
    missing_data = verdict == "NURTURE" and bool(scope.get("missing_core") or scope.get("read_questions"))
    evidence = strategy_input["evidence"]
    with st.container(border=True):
        st.markdown("**Verdict**")
        if changed_by_bd:
            st.badge("changed by BD", color="orange")
        st.subheader(verdict, anchor=False)
        reconciliation = strategy_input.get("reconciliation", {})
        checks = reconciliation.get("checks", reconciliation)
        if notice := strategy_input.get("profile", {}).get("extraction_notice"):
            st.warning(notice)
        if notice := reconciliation.get("reconciliation_notice"):
            st.info(notice)
        if warning := _passed_deadline_warning(checks.get("date_findings", ())):
            st.warning(warning)
        for question in scope.get("read_questions", ()):
            st.text(question)
        if required == "NO-GO" and (blocker := pricing.get("bid_blocker")):
            st.warning(blocker["reason"])
            st.caption(f"{blocker['source']['document']} · {blocker['source']['section']} · “{blocker['source']['quote']}”")
        elif required == "NO-GO" and risk.get("auto_no_go"):
            st.warning("Actual contribution margin is below the automatic no-go threshold of 9.0%.")
        if draft is None and verdict in ("GO", "GO PARTIAL"):
            st.text(scope["offer"]["lot"])
        if used_template:
            st.caption("Decision and summary prepared from verified inputs and business rules.")
        if draft is not None and draft.lot:
            st.text(draft.lot)

        metrics = st.columns(4)
        if missing_data:
            for column, label in zip(metrics, ("Opportunity score", "Win probability", "Risk score")):
                column.markdown(f"**{label}**")
                column.markdown("Not enough data")
        else:
            metrics[0].metric("Opportunity score", score_text(score["base_score"]))
            metrics[0].caption(f"Sensitivity · {range_text(score['sensitivity'], whole, suffix='/100')}")
            if score["indicative"]:
                metrics[0].caption("INDICATIVE, based on assumptions")
            if win.get("hold"):
                metrics[1].metric("Win probability", "Held")
            else:
                metrics[1].metric("Win probability", percent(win["base_probability"]))
                metrics[1].caption(f"Sensitivity · {_probability_label(win['probability'])}")
            metrics[2].metric("Risk score", score_text(risk["base_score"]))
            metrics[2].caption(f"{risk['base_level']} · Sensitivity {range_text(risk['score'], whole, suffix='/100')}")
        recommended = draft.recommended_scenario if draft is not None else None
        if verdict in ("GO", "GO PARTIAL") and not recommended:
            recommended = "aggressive" if pricing.get("soft_target_gap") else "balanced"
        if verdict in ("GO", "GO PARTIAL") and pricing.get("soft_target_gap"):
            recommended = "aggressive"
        metrics[3].metric("Recommended scenario", recommended.capitalize() if recommended else "—")
        if recommended and not pricing["scenarios"]:
            metrics[3].caption("Planning recommendation · confirm eligible pricing before quoting.")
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
    if not missing_data:
        st.subheader("Opportunity score breakdown", anchor=False)
        _show_opportunity_score(score, scope, pricing)


def _show_strategy(draft, strategy_input, pricing) -> None:
    if draft is None:
        st.info("Select Analyse opportunity to generate the strategy.")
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
        with st.expander(f"{plan.scenario.capitalize()} · {euro_price(quote)} per parcel"):
            st.caption(f"Minimum blended rate for the current scope · {euro_price(pricing['walk_away_eur'])} per parcel")
            for label, claim in (("When to use", plan.when_to_use), ("Concessions", plan.concessions),
                                 ("Walk-away point", plan.walk_away)):
                st.markdown(f"**{label}**")
                _show_evidence_text(claim, evidence)

    st.subheader("Ranked follow-ups", anchor=False)
    for rank, step in enumerate(draft.follow_ups, 1):
        with st.expander(f"{rank}. {prose(step.action)}", expanded=rank == 1):
            st.text(f"Owner · {step.owner}")
            st.text(prose(step.question))
            _show_citations(step.evidence_ids, evidence)

    st.subheader("Client email draft", anchor=False)
    st.code(prose(f"Subject: {draft.client_email.subject}\n\n{draft.client_email.body}"), language=None, wrap_lines=True)


def _show_pipeline(entries, current_analysis) -> None:
    if not entries:
        st.info("Extract an opportunity profile to start the session pipeline.")
        return

    sections = {"NO-GO": [], "NURTURE": []}
    ranking = []
    for row in entries.values():
        if row["verdict"] in sections:
            sections[row["verdict"]].append(row)
        else:
            ranking.append(row)
    if current_analysis:
        _show_sources_link("Pipeline", "View current opportunity sources")
    _show_contribution_ranking(rank_entries(ranking))

    for verdict, heading in (("NO-GO", "Not pursued"), ("NURTURE", "Qualify first")):
        if not sections[verdict]:
            continue
        st.subheader(heading, anchor=False)
        st.dataframe([{
            "Opportunity": row["name"], "Verdict": row["verdict"],
            **({"Blocker": prose(row.get("blocker") or row["main_risk"])} if verdict == "NO-GO" else {}),
            "Next action": prose(row["next_action"]),
        } for row in sections[verdict]], hide_index=True)


def _show_contribution_ranking(rows):
    if not rows:
        st.info("There are no opportunities in the contribution ranking yet.")
        return
    st.caption("Expected annual contribution = balanced serviceable annual revenue × win probability × actual balanced margin. "
               "The ranking uses the base case. Indicative economics are marked and remain subject to confirmation.")
    st.dataframe([{
        "Rank": row["rank"], "Opportunity": row["name"], "Verdict": row["verdict"],
        "Expected annual contribution": euro_total(row["base_expected"]) if row["base_expected"] is not None else "Pending",
        "Contribution sensitivity": range_text(row["expected"], euro_total),
        "Pricing basis": "Indicative" if row["indicative"] else "Modeled" if row["base_revenue"] is not None else "Pending",
        "Opportunity score": score_text(row["base_score"]) if row["base_score"] is not None else "Pending",
        "Risk level": row["base_risk_level"] or row["risk_level"],
        "Serviceable annual revenue": euro_total(row["base_revenue"]) if row["base_revenue"] is not None else "Pending",
        "Win probability": percent(row["base_probability"]) if row["base_probability"] is not None else _probability_label(row["probability"]),
        "Balanced margin": percent(row["margin"]) if row["margin"] is not None else "Pending",
        "Main risk": row["main_risk"], "Next action": prose(row["next_action"]),
    } for row in rows], hide_index=True, column_config={"Rank": st.column_config.NumberColumn(format="%d")})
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
        st.text(prose(explanation))


def _show_risk(report) -> None:
    if report is None:
        st.info("Extract an opportunity profile to see the risk assessment.")
        return

    score = report["score"]
    st.metric("Risk out of 100", score_text(report["base_score"]), help="Base-case risk. Higher scores indicate greater risk.")
    st.caption(f"{report['base_level']} · Sensitivity {range_text(score, whole, suffix='/100')} ({report['level']})")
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
    st.caption(f"Low below {score_text(medium)} · Medium from {score_text(medium)} to below {score_text(high)} · High from {score_text(high)}")
    st.caption("The three categories have equal weight, and rules have equal weight within a category.")

    if report["auto_no_go"]:
        st.error("Automatic no-go. The balanced contribution margin is below 9.0%.")
    for column, category in zip(st.columns(len(CATEGORIES)), CATEGORIES):
        with column:
            st.metric(category, score_text(report["base_sub_scores"][category]))
            st.caption(f"Sensitivity · {range_text(report['sub_scores'][category], whole, suffix='/100')}")

    for category in CATEGORIES:
        with st.expander(f"{category} risk rules"):
            for rule in report["rules"]:
                if rule["category"] != category:
                    continue
                points = range_text(rule["points"], whole, suffix="/100")
                st.markdown(f"**{rule['name']}** · {score_text(rule['base_points'])} base score · Sensitivity {points} · {rule['status']}")
                st.write(prose(rule["reason"]))
                if rule["base_basis"]:
                    st.caption(f"ASSUMPTION · {prose(rule['base_basis'])}")
                for source in rule["sources"]:
                    st.text(f"{source['document']} · {source['section']}\n“{source['quote']}”")
                if rule["follow_up"]:
                    st.text(f"Follow-up · {prose(rule['follow_up'])}")


@st.cache_data(show_spinner=False)
def _backtest_results(history_revision):
    return backtest(load_history())


def _show_backtest() -> None:
    result = _backtest_results(HIST.stat().st_mtime_ns)
    columns = st.columns(2)
    columns[0].metric("Mean ROC AUC", percent(result["auc"]))
    columns[1].metric("Mean accuracy", percent(result["accuracy"]))
    st.caption(
        f"Five stratified folds on {result['n']:,} historical deals. Accuracy uses a 50.0% threshold. "
        f"The starter benchmark is about {percent(M['cv_auc'])} AUC. This check uses held-out folds in dataset order."
    )
    st.caption(f"Historical timing has {result['date_granularity']} granularity. Exact bid dates are needed for point-in-time validation.")
    with st.expander("Calibration · held-out predictions", expanded=True):
        st.dataframe([{
            "Probability band": prose(row["band"]), "Deals": row["count"],
            "Mean predicted": percent(row["predicted"]) if row["count"] else "—",
            "Observed win rate": percent(row["observed"]) if row["count"] else "—",
        } for row in result["calibration"]], hide_index=True)
    if EVALUATION_FILE.is_file():
        evaluation = json.loads(EVALUATION_FILE.read_text(encoding="utf-8"))
        st.subheader("Evaluation", anchor=False)
        st.caption(f"Recorded live Gemini results · {evaluation['model']} · {evaluation['as_of']} · Synthetic uploads")
        st.dataframe(evaluation["rows"], hide_index=True, width="stretch",
                     column_order=("Case", "Expected", "Actual", "Pass/fail"))
    with st.expander("Historical EDA figures"):
        figures = Path(__file__).resolve().parent / "analysis" / "figures"
        for path in sorted(figures.glob("*.png")):
            st.image(str(path))


@st.cache_data(show_spinner=False, max_entries=8)
def _client_deck_downloads(slides):
    return client_deck(slides=slides), client_deck_pdf(slides)


def _show_client_deck(profile, scope, pricing, reconciliation, checks, verdict=None):
    if profile is None:
        st.info("Extract the opportunity profile to prepare the client proposal.")
        return
    if verdict in ("NO-GO", "NURTURE"):
        st.info("A client proposal is unavailable for this verdict. Use the client email draft for follow-up.")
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
                        st.text(prose(statement.what))
                        location = [statement.source_doc, statement.source_section]
                        if statement.source_date is not None:
                            location.append(statement.source_date)
                        st.text(" · ".join(location))
                        st.text(statement.quote)
            st.markdown("**Why this position**")
            st.text(prose(conflict.reason))
            st.markdown("**Follow-up question**")
            st.text(prose(conflict.follow_up_question))


def _analyse_profile(chunks, analyse, stage):
    profile = st.session_state.get("opportunity_profile")
    today = date.today()
    result = st.session_state.get("opportunity_reconciliation")
    if result is not None:
        result = refresh_reconciliation_dates(result, profile, today)
        st.session_state.opportunity_reconciliation = result
    if analyse:
        operation = "extract the profile"
        try:
            stage(15, "Extracting the profile and validating citations")
            if profile is None:
                profile = extract_profile(chunks)
                st.session_state.opportunity_profile = profile
                st.session_state.pop("opportunity_checks", None)
            operation = "reconcile the evidence"
            stage(30, "Reconciling evidence and checking dates and figures")
            if result is None:
                result = reconcile_profile(profile, chunks, as_of=today)
                st.session_state.opportunity_reconciliation = result
        except (MissingAPIKeyError, GeminiAuthenticationError, GeminiRateLimitError) as error:
            st.error(str(error))
        except (ValidationError, RuntimeError, OSError):
            st.error(f"Could not {operation}. Select Analyse opportunity to retry.")
    if not chunks:
        return profile, result, None

    checks = result.checks if result is not None else st.session_state.get("opportunity_checks")
    if checks is None or checks.as_of != today:
        checks = run_checks(chunks, profile, as_of=today)
        st.session_state.opportunity_checks = checks
    return profile, result, checks


def _profile_tab(flags, profile, result, checks):
    _show_audit_follow_ups(flags)
    if checks is None:
        st.write("Upload opportunity files or load a demo to view a cited profile.")
        return {}
    _show_source_checks(checks)
    if result is not None:
        st.markdown("**Contradictions**")
        _show_contradictions(result)
    if profile is not None:
        if notice := getattr(profile, "extraction_notice", None):
            st.warning(notice)
        _show_profile(profile)
    overrides = _show_assumption_editor(profile, result) if profile is not None else {}
    questions = (
        result.follow_up_questions if result is not None else collect_follow_up_questions(checks, profile)
    )
    if overrides:
        questions = list(dict.fromkeys([*questions, *apply_overrides(profile, overrides).follow_up_questions]))
    if questions:
        with st.expander("Follow-up questions"):
            st.dataframe({"Question": [prose(question) for question in questions]}, hide_index=True)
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
    st.caption(f"Gemini model · {configured_model()} · Code build · {_code_build()}")


def _code_build():
    root = Path(__file__).resolve().parent
    digest = sha256()
    paths = [root / "app.py", root / "requirements.txt", root / "TRAP_LOG.md", *sorted((root / "copilot").glob("*.py"))]
    for path in paths:
        digest.update(path.relative_to(root).as_posix().encode() + b"\0")
        digest.update(path.read_text(encoding="utf-8").encode() + b"\0")
    return digest.hexdigest()[:12]


def main() -> None:
    st.set_page_config(
        page_title="Enterprise Opportunity Copilot | Amazon Shipping",
        page_icon=":material/local_shipping:",
        layout="wide",
    )
    build = _code_build()
    if st.session_state.get("analysis_build") != build:
        st.session_state.clear()
        st.session_state["analysis_build"] = build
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
    _read_selected_files(files, demo_snapshot)
    chunks = st.session_state.ingest_chunks
    flags = source_trap_flags(chunks)
    if files:
        with st.container(border=True):
            st.markdown(f"**{source_label}**")
            for filename, _ in files:
                st.text(filename)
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

    edits = st.session_state.get("assumption_edits", {}).get(st.session_state.assumption_key, {}).get("values")
    offline_baseline = demo_snapshot if not edits else None
    analyse = bool(chunks and offline_baseline is None and st.button("Analyse opportunity", type="primary"))
    demo_loading = st.session_state.pop("demo_loading", False)
    progress = None
    if analyse or demo_loading:
        progress = st.progress(5, text="Loading cached evidence" if demo_loading else "Preparing source evidence")

    def stage(percent, label):
        if progress is not None:
            progress.progress(percent, text=label)

    original, reconciliation, checks = _analyse_profile(chunks, analyse, stage)
    if analyse and reconciliation is None:
        progress.empty()
        progress = None

    tabs = _show_workspace_navigation()
    with tabs[1], st.container(border=True):
        st.subheader(TABS[1][1], anchor=False)
        st.caption(TABS[1][2])
        _show_sources_link(TABS[1][0])
        overrides = _profile_tab(flags, original, reconciliation, checks)
    profile = original
    if overrides:
        profile = apply_overrides(profile, overrides)
    stage(40, "Assessing service feasibility")
    scope = assess_profile(profile, reconciliation, chunks=chunks) if profile is not None else None
    stage(52, "Calculating pricing scenarios")
    pricing = price_opportunity(scope, chunks, fx=overrides.get("fx", WORKBOOK_FX)) if scope is not None else None
    if pricing is not None and "fx" in overrides:
        pricing["bd_fx"] = overrides["fx"]
        pricing["follow_ups"].append("Can Finance confirm the BD's USD-per-EUR scenario rate?")
    stage(64, "Estimating win probability and finding comparables")
    win = assess_win(profile, scope, reconciliation) if scope is not None else None
    stage(76, "Calculating opportunity and risk scores")
    risk = assess_risk(profile, scope, pricing, checks, reconciliation, win=win) if scope is not None and checks is not None else None
    score = opportunity_score(scope, pricing, win, _revenue_reference(HIST.stat().st_mtime_ns)) if scope is not None else None
    strategy_input = build_strategy_input(profile, reconciliation or checks, scope, pricing, win, score, risk) if risk is not None else None
    stage(88, "Checking the cached strategy" if offline_baseline else "Preparing the decision and validating the strategy")
    draft, used_template = _analyse_strategy(strategy_input, offline_baseline, analyse and reconciliation is not None)
    verdict = strategy_input["pricing"]["strategy_constraints"]["required_verdict"] if strategy_input else None
    if analyse and progress is not None and draft is None:
        progress.empty()
        progress = None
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
                _decision_tab(strategy_input, draft, score, scope, pricing, win, risk, bool(overrides), flags, used_template)
                _show_sources_link(label)
                if strategy_input is not None:
                    company_fact = _reported(profile.company, reconciliation)
                    company = company_fact.value if company_fact is not None else (demo[0] if demo else files[0][0])
                    entry = snapshot(company, verdict, score, pricing, win, risk, strategy=draft, scope=scope)
                    if verdict == "NO-GO":
                        blocker = pricing.get("bid_blocker")
                        margins = [score.get("margin"), *(s["actual_margin"] for s in pricing["scenarios"].values())]
                        threshold = GUARDRAILS["auto_no_go_below"]
                        if blocker:
                            entry["blocker"] = blocker["reason"]
                        elif risk.get("auto_no_go") or any(v is not None and round(v, 12) < threshold for v in margins):
                            entry["blocker"] = f"Actual margin is below the {percent(threshold)} automatic no-go threshold."
                        else:
                            entry["blocker"] = "No serviceable lot."
                    entries[st.session_state.assumption_key] = entry
            elif label == "Feasibility":
                _show_feasibility(scope)
            elif label == "Pricing":
                _show_opportunity_pricing(pricing, scope, verdict)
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
                    _show_client_deck(profile, scope, pricing, reconciliation, checks, verdict)
            elif label == "Sources":
                if tab.open:
                    _show_source_register(build_sources(
                        chunks=st.session_state.ingest_chunks, original=original, profile=profile, checks=checks,
                        reconciliation=reconciliation, scope=scope, pricing=pricing, win=win, score=score, risk=risk,
                        strategy=draft, evidence=strategy_input["evidence"] if strategy_input else None,
                        audit_flags=flags,
                    ))
            elif label == "Pipeline":
                if tab.open:
                    _show_pipeline(entries, strategy_input is not None)
            elif label == "About / How it works":
                if tab.open:
                    _show_about()

    stage(100, "Demo ready" if demo_loading else "Analysis complete · decision, strategy and sources ready")
    st.caption(ACADEMIC_FOOTER)


if __name__ == "__main__":
    main()
