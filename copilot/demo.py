"""Read and validate the two curated offline demo snapshots."""

from pathlib import Path
from typing import Literal

from copilot.extract import OpportunityProfile, StrictModel
from copilot.reconcile import Reconciliation
from copilot.strategist import Strategy, validate_strategy


CACHE_DIR = Path(__file__).resolve().parents[1] / "data" / "cache"
DEMO_FILES = {
    "Tecnomania": "Opportunity1_Tecnomania.docx",
    "Pink Papaya": "Opportunity2_PinkPapaya.docx",
}


class DemoSnapshot(StrictModel):
    version: Literal[1]
    filename: str
    source_sha256: str
    chunks: list[dict[str, str | None]]
    profile: OpportunityProfile
    reconciliation: Reconciliation
    results: dict[str, dict]
    strategy: Strategy
    evidence: dict[str, dict[str, str]]


def load_demo_snapshot(name):
    filename = DEMO_FILES[name]
    path = CACHE_DIR / f"demo-{name.casefold().replace(' ', '-')}.json"
    snapshot = DemoSnapshot.model_validate_json(path.read_bytes())
    if snapshot.filename != filename or not {"scope", "pricing", "win", "score", "risk"} <= snapshot.results.keys():
        raise ValueError("The cached demo is incomplete or belongs to a different case.")
    return snapshot


def cached_strategy(snapshot, payload):
    """Reconnect saved evidence references after refreshing dated checks."""
    live = {tuple(sorted(source.items())): key for key, source in payload["evidence"].items()}
    data = snapshot.strategy.model_dump()

    def replace(node):
        if isinstance(node, dict):
            if "evidence_ids" in node:
                node["evidence_ids"] = [live[tuple(sorted(snapshot.evidence[key].items()))] for key in node["evidence_ids"]]
            for value in node.values():
                replace(value)
        elif isinstance(node, list):
            for value in node:
                replace(value)

    try:
        replace(data)
    except KeyError:
        return None
    draft = Strategy.model_validate(data)
    return draft if validate_strategy(draft, payload) else None
