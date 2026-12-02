import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from copilot import pricing as p, feasibility as f, win_model as w

TEC_MIX = [(0, .5, 8), (.5, 1, 12), (1, 2, 25), (2, 5, 28), (5, 10, 17), (10, 15, 10), (15, 20, 6), (20, 30, 4)]
TEC_GEO = {"ES_PENINSULA": .80, "ES_BALEARIC": .04, "ES_CANARY_CEUTA_MELILLA": .02, "PT_MAINLAND": .12, "PT_ISLANDS": .02}

def test_tecnomania_serviceable_is_not_2_92m():
    s = f.serviceable(8000, TEC_GEO, over_15kg=10 / 110, over_dims=.10, b2b_share=.06)
    assert s["geo_fit"] == 0.84 and 5000 < s["low"] < s["high"] < 5800

def test_pink_papaya_tier_trap():
    assert p.volume_tier(3800) == "3001-4000"            # naive, wrong
    assert p.volume_tier(3800 * .76) == "2001-3000"      # serviceable, right

def test_all_costs_converted_from_usd():
    assert abs(p.COST[("4000+", .25)] - ((0.18 + 0.15 + 0.20 + 0.17) / 1.16)) < 0.00001
    with open(p.DATA, newline="", encoding="utf-8") as file:
        import csv

        rows = list(csv.DictReader(file))
    assert len(rows) == 240
    for row in rows:
        for component in ("first_mile", "middle_mile", "last_mile", "other_fixed"):
            assert abs(float(row[f"{component}_eur"]) - float(row[f"{component}_usd"]) / 1.16) < 1e-8
        assert abs(float(row["total_cost_eur"]) - sum(
            float(row[f"{component}_eur"]) for component in ("first_mile", "middle_mile", "last_mile", "other_fixed")
        )) < 1e-8


def test_fx_sensitivity_and_tier_boundary():
    assert p.volume_tier(4000) == "3001-4000"
    assert p.volume_tier(4000.1) == "4000+"
    prices = p.fx_sensitivity("4000+", .25)
    assert prices == {1.10: 0.767, 1.16: 0.727, 1.20: 0.703}
    for fx in prices:
        assert p.scenarios(5400, [(0, .25, 1)], fx=fx)["scenarios"]["balanced"]["avg_price_eur"] == prices[fx]

def test_guardrails():
    assert p.margin_status(.08) == "AUTO NO-GO" and p.margin_status(.12) == "VP APPROVAL REQUIRED"
    s = p.scenarios(5400, TEC_MIX, 4 / 84)["scenarios"]
    assert all(v["margin"] >= .13 for v in s.values())
    assert s["aggressive"]["avg_price_eur"] < s["balanced"]["avg_price_eur"] < s["conservative"]["avg_price_eur"]


def test_converted_tecnomania_qa_reference():
    quote = p.scenarios(5400, TEC_MIX, 4 / 84)
    assert quote["cost"]["cost_blended"] == 1.1732
    assert [scenario["avg_price_eur"] for scenario in quote["scenarios"].values()] == [1.349, 1.413, 1.485]

def test_win_prob_moves_the_right_way():
    a = w.win_probability(.95, 0, 0, 1, 0, 4, 8, 3); b = w.win_probability(.60, 1, 1, 0, 1, 2, 8, 3)
    assert a > b
