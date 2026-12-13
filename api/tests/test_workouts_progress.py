"""Progressie in een schema (app/workouts/progress.py)."""

from app.workouts import progress as P


def done(*pairs):
    return [{"reps": r, "weight": w} for r, w in pairs]


def test_bereik():
    assert P.rep_range("8-12") == (8, 12)
    assert P.rep_range("5") == (5, 5)
    assert P.rep_range("AMRAP") == (None, None)


def test_lineair_zoals_5x5():
    lin = {"mode": "linear", "weight_step": 2.5}
    assert P.plan(5, "5", 60, lin, [], None) == P.Plan(5, 60)
    assert P.plan(5, "5", 60, lin, done(*[(5, 60)] * 5), None) == P.Plan(5, 62.5, "up")
    # Eén set mislukt: hetzelfde gewicht nog eens
    assert P.plan(5, "5", 60, lin, done(*[(5, 60)] * 4, (3, 60)), None).weight == 60


def test_dubbel():
    dbl = {"mode": "double", "weight_step": 2.5}
    assert P.plan(3, "8-12", 20, dbl, done((9, 20), (8, 20), (8, 20)), None) == P.Plan(
        9, 20, "more"
    )
    assert P.plan(3, "8-12", 20, dbl, done((12, 20), (12, 20), (12, 20)), None) == P.Plan(
        8, 22.5, "up"
    )


def test_per_week_zoals_wger():
    wk = {"mode": "week", "weight_step": 5, "every": 2, "reps_step": 1}
    assert P.plan(3, "5", 100, wk, [], 5) == P.Plan(7, 110, "up")
    assert P.check({"mode": "x"}) is None
    assert P.check({"mode": "week", "weight_step": 999}) == {"mode": "week"}
