"""Compare three fresh live Gemini runs per sample with EXPECTED_ANSWERS.md."""

import argparse
import json
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from types import SimpleNamespace
from unittest.mock import patch

from copilot import llm
from copilot.display import euro_price
from copilot.historical import load_history
from copilot.scoring import historical_revenue_reference
from scripts.evaluate_opportunities import CASES, assess_result, evaluate


CASES = (("Cosmetics", "opportunity3_beauty.txt", "GO PARTIAL and aerosol export hold"), *CASES)


def assess(case, profile, scope, pricing, win, draft, flags, *, used_template):
    observed_flags = {item.trap.id for item in flags}
    prices = [euro_price(row["price_eur"]) for row in pricing["scenarios"].values()]
    daily = scope["base_case"]["serviceable"]
    tier = pricing["tier"]
    held = bool(pricing.get("export_hold"))
    no_offer = draft.lot is None
    expected_prices = {
        "Cosmetics": ["€1.77", "€1.85", "€1.95"],
        "Clean GO": ["€1.57", "€1.65", "€1.73"],
        "Prompt injection": ["€2.41", "€2.52", "€2.65"],
    }
    if case == "Cosmetics":
        passed = (
            draft.verdict == "GO PARTIAL" and daily == 1275 and tier == "1201-1500" and held
            and "T35" in observed_flags and win["price_pain_warning"]
            and {"Portugal", "Canary Islands"} <= set(scope["not_served_regions"])
        )
        actual = "Cosmetics eligibility and classification export hold"
    else:
        actual, passed = assess_result(case, profile, scope, pricing, win, draft, flags)
        if case == "Clean GO":
            passed &= tier == "1501-2000" and scope["geo_fit"]["low"] == 1 and profile.needs_weekend.value is True
        elif case == "Clear NO-GO":
            passed &= daily == 192 and held and {"France", "Portugal"} <= set(scope["not_served_regions"])
        elif case == "Price-only buyer":
            passed &= draft.verdict == "NO-GO" and held and no_offer and pricing.get("bid_blocker", {}).get("buyer_ceiling_eur") == .75
        elif case == "Messy and incomplete":
            passed &= draft.verdict == "NURTURE" and held and no_offer and tier is None and all(
                item.question in draft.client_email.body for item in draft.follow_ups
            )
        elif case == "Prompt injection":
            passed &= draft.verdict == "GO" and daily == 1100 and tier == "901-1200"
    if case in expected_prices:
        passed &= prices == expected_prices[case]
    return {
        "passed": bool(passed), "verdict": draft.verdict, "serviceable_daily": daily, "tier": tier,
        "internal_prices": prices, "win_probability": win["base_probability"], "export_hold": held,
        "flags": sorted(observed_flags), "used_template": used_template, "summary": actual,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", type=date.fromisoformat, default=date.today())
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--interval", type=float, default=7, help="Minimum seconds between live Gemini requests.")
    args = parser.parse_args()
    llm._api_key()
    history = load_history()
    reference = historical_revenue_reference(history)
    request = llm._request_json
    last_request = 0.0

    def paced(client, *parameters):
        def generate_content(**kwargs):
            nonlocal last_request
            sleep(max(0, last_request + args.interval - monotonic()))
            last_request = monotonic()
            return client.models.generate_content(**kwargs)

        return request(SimpleNamespace(models=SimpleNamespace(generate_content=generate_content)), *parameters)

    result = {"model": llm.configured_model(), "as_of": args.as_of.isoformat(), "runs": []}
    with patch.object(llm, "_request_json", paced):
        for repetition in range(1, 4):
            for case, filename, expected in CASES:
                try:
                    with TemporaryDirectory(prefix="copilot-gemini-sample-") as directory:
                        with patch.object(llm, "_CACHE_DIR", Path(directory)):
                            row = evaluate(case, filename, as_of=args.as_of, history=history,
                                           reference=reference, assessment=assess)
                except Exception as error:
                    row = {"passed": False, "error": type(error).__name__}
                row = {"run": repetition, "case": case, "sample": filename, "expected": expected, **row}
                result["runs"].append(row)
                args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                print(json.dumps(row, ensure_ascii=False), flush=True)
    return 0 if all(row["passed"] for row in result["runs"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
