"""Shared presentation styles and a responsive map of the copilot pipeline."""

from html import escape


WORKSPACE_STYLE = """
<style>
    .st-key-mobile-navigation { display: none; }
    [data-testid="stText"] p { white-space: pre-wrap; overflow-wrap: anywhere; }
    .copilot-flow { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 1.65rem; }
    .copilot-flow section {
        position: relative; min-width: 0; padding: 1rem; border: 1px solid #d6e0e9;
        border-top: 3px solid #df7500; border-radius: .55rem; background: #f7f9fb; color: #172a3e;
    }
    .copilot-flow section:not(:last-child)::after {
        content: "→"; position: absolute; right: -1.42rem; top: .8rem; color: #50637a;
        font-weight: 700;
    }
    .copilot-flow h3 { margin: 0 0 .75rem; padding: 0; font-size: 1rem; }
    .copilot-flow ol { margin: 0; padding: 0; list-style: none; }
    .copilot-flow li { padding: .5rem 0; }
    .copilot-flow li + li { border-top: 1px solid #d6e0e9; }
    .copilot-flow strong, .copilot-flow span { display: block; }
    .copilot-flow span { font-size: .86rem; line-height: 1.35; color: #42566e; }
    @media (max-width: 820px) {
        .copilot-flow { grid-template-columns: 1fr; gap: 1.45rem; }
        .copilot-flow section:not(:last-child)::after {
            content: "↓"; top: auto; right: auto; bottom: -1.35rem; left: 1rem;
        }
    }
    @media (max-width: 640px) {
        .st-key-mobile-navigation { display: block; }
        .st-key-workspace_tab [role="tablist"] { display: none; }
        [data-testid="stMainBlockContainer"] { padding-inline: 1rem; }
        [data-testid="stHorizontalBlock"] { flex-wrap: wrap; }
        [data-testid="stColumn"] { flex: 1 1 100%; min-width: 0; }
        [data-testid="stMetricValue"] { font-size: 1.4rem; }
        [data-testid="stMetricValue"] > div, [data-testid="stMetricLabel"] p {
            white-space: normal; overflow-wrap: anywhere; text-overflow: clip;
        }
    }
</style>
"""

STAGES = (
    ("Read the opportunity", (
        ("Ingest", "Read uploaded documents and preserve source locations."),
        ("Extract", "Use the language model to identify evidence and cite quotes."),
        ("Reconcile", "Compare conflicting claims and check dates and figures."),
    )),
    ("Calculate the offer", (
        ("Feasibility", "Estimate the eligible parcel volume."),
        ("Pricing", "Price the eligible scope using workbook costs."),
        ("Win model", "Estimate win probability and find historical comparables."),
    )),
    ("Assess the decision", (
        ("Scoring", "Combine revenue, win probability, margin headroom and service fit."),
        ("Risk", "Assess operational, commercial and financial risks."),
    )),
    ("Prepare the proposal", (
        ("Strategist", "Draft a cited recommendation and follow-up questions."),
        ("Deck", "Export the client proposal as PowerPoint or PDF."),
    )),
)


def architecture_diagram():
    sections = []
    for heading, stages in STAGES:
        steps = "".join(f"<li><strong>{escape(name)}</strong><span>{escape(detail)}</span></li>"
                        for name, detail in stages)
        sections.append(f"<section><h3>{escape(heading)}</h3><ol>{steps}</ol></section>")
    return '<div class="copilot-flow" role="group" aria-label="Copilot architecture">' + "".join(sections) + "</div>"
