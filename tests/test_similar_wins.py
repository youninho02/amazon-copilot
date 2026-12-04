from types import SimpleNamespace

from copilot.similar_wins import similar_wins


def test_similar_wins_requires_a_real_win_comparable_volume_and_area():
    scope = {"base_case": {"serviceable": 2_000, "geo_fit": .85}}
    win = {"sources": [{"feature": "industry", "value": "Fashion"},
                       {"feature": "pain_price", "value": "Weekend delivery"}]}
    base = {"industry": "Fashion", "pain": "Weekend delivery", "geo_fit": .90,
            "vol_serv": 2_440, "outcome": "Won"}
    history = SimpleNamespace(oversize_flags=[{"id": "invalid volume"}], rows=[
        {**base, "id": "lost", "outcome": "Lost"},
        {**base, "id": "perfect"},
        {**base, "id": "different problem", "pain": "Peak"},
        {**base, "id": "different industry", "industry": "Books", "geo_fit": .84},
        {**base, "id": "different industry and problem", "industry": "Books", "pain": "Peak"},
        {**base, "id": "small", "vol_serv": 900},
        {**base, "id": "outside area", "geo_fit": .65},
        {**base, "id": "invalid volume"},
    ])
    matches = similar_wins("GO PARTIAL", scope, win, history=history)
    assert [row["id"] for row in matches] == ["perfect", "different industry", "different problem"]
    assert [row["similarity"] for row in matches] == [1, .75, .75]
    assert "Same delivery problem" in matches[1]["reasons"]
    assert "Same industry" in matches[2]["reasons"]
    assert similar_wins("NO-GO", scope, win, history=history) == []
    assert similar_wins("NURTURE", scope, win, history=history) == []
