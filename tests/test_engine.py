import pytest
from crisisgrid import engine

ZONES = engine.build_city()


def test_city_is_deterministic_and_sized():
    assert len(ZONES) == engine.SIZE ** 2
    assert ZONES == engine.build_city()


def test_simulation_bounds_and_epicentre_is_worst():
    out = engine.simulate(ZONES, "earthquake", 8, 2, 3)
    assert all(0 <= i["impact"] <= 1 for i in out)
    worst = max(out, key=lambda i: i["impact"])
    assert worst["id"] == "C4"


@pytest.mark.parametrize("kind,sev", [("meteor", 5), ("flood", 0), ("fire", 11)])
def test_simulation_rejects_bad_input(kind, sev):
    with pytest.raises(ValueError):
        engine.simulate(ZONES, kind, sev, 0, 0)


def test_cascade_reaches_hospitals_through_dependencies():
    casc = engine.cascade(ZONES, engine.simulate(ZONES, "flood", 8, 3, 3))
    assert casc["rounds"][0]["hospitals"] == 0
    assert casc["final"]["hospitals"] > 0


def test_optimizer_uses_every_unit_exactly():
    impacts = engine.simulate(ZONES, "flood", 7, 4, 2)
    plan = engine.optimize(impacts, {"ambulances": 13, "food_kits": 1000, "boats": 0})
    assert sum(p.get("ambulances", 0) for p in plan.values()) == 13
    assert sum(p.get("food_kits", 0) for p in plan.values()) == 1000
    assert engine.optimize([{"id": "A1", "impact": 0, "affected": 0}], {"boats": 3}) == {}


def test_explainer_factors_sum_to_score():
    for item in engine.explain(ZONES, engine.simulate(ZONES, "fire", 8, 1, 1)):
        assert abs(sum(item["factors"].values()) - item["score"]) < 0.02


def test_trust_grows_with_corroboration():
    one = engine.trust([{"zone": "B3", "source": "citizen"}])[0]["score"]
    two = engine.trust([{"zone": "B3", "source": "citizen"}, {"zone": "B3", "source": "official"}])[0]
    assert two["score"] > one and two["label"] == "verified"


def test_recovery_restores_power_before_hospitals():
    tasks = engine.recovery({"power": 0.9, "hospitals": 0.9})
    names = [t["task"] for t in tasks]
    assert names.index("Restore power") < names.index("Restore hospitals")


def test_rehearsal_perfect_plan_scores_100_and_empty_plan_fails():
    brief = engine.rehearsal_brief("river-surge", ZONES)
    perfect = {z["id"]: z["needed"] for z in brief["zones"]}
    assert engine.rehearsal_score("river-surge", ZONES, perfect)["score"] == 100
    assert engine.rehearsal_score("river-surge", ZONES, {})["grade"] == "Not ready"
