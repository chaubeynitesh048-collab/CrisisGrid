"""CrisisGrid engine: deterministic, dependency-free analysis modules (no external AI/API)."""
import math
import random

SIZE = 6
ROWS = "ABCDEF"
REACH = {"flood": 1.0, "earthquake": 0.9, "fire": 0.6}
RESOURCES = ("ambulances", "food_kits", "boats")
SOURCE_WEIGHT = {"citizen": 0.4, "sensor": 0.7, "official": 0.9}
# node -> {dependency: weight}; a failing dependency drags the node down (butterfly effect)
DEPENDS = {
    "water": {"power": 0.5},
    "comms": {"power": 0.6},
    "hospitals": {"power": 0.7, "water": 0.3, "roads": 0.4},
    "shelters": {"power": 0.3, "roads": 0.4},
}
PHASES = ("Immediate (0-3 days)", "Stabilize (4-14 days)", "Rebuild (15+ days)")
NODES = ("power", "roads", "water", "comms", "hospitals", "shelters")
REPAIR_DAYS = {"power": 6, "roads": 20, "water": 10, "comms": 4, "hospitals": 30, "shelters": 14}
SCENARIOS = {
    "river-surge": ("flood", 7, 4, 2),
    "night-quake": ("earthquake", 8, 2, 3),
}


def build_city(seed=7):
    """Digital city: a SIZE x SIZE grid of zones, reproducible from a seed."""
    rng = random.Random(seed)
    zones = []
    for r in range(SIZE):
        for c in range(SIZE):
            elev = round(9 - r * 1.3 + rng.uniform(-2, 2))
            zones.append({
                "id": f"{ROWS[r]}{c + 1}", "r": r, "c": c,
                "pop": rng.randint(800, 5000),
                "elevation": max(1, min(10, elev)),
                "hospital": rng.random() < 0.12,
                "shelter": rng.random() < 0.2,
            })
    return zones


def simulate(zones, kind, severity, r, c):
    """What-if simulator: impact (0..1) and affected people per zone."""
    if kind not in REACH:
        raise ValueError("kind must be flood, earthquake or fire")
    if not 1 <= severity <= 10:
        raise ValueError("severity must be between 1 and 10")
    reach = severity * REACH[kind] * 0.6 + 0.5
    out = []
    for z in zones:
        base = max(0.0, 1 - math.hypot(z["r"] - r, z["c"] - c) / reach)
        if kind == "flood":
            base *= min(1.5, 1.6 - z["elevation"] / 10)  # low ground floods first
        impact = round(min(1.0, base * (0.5 + severity / 20)), 3)
        out.append({"id": z["id"], "impact": impact, "affected": int(z["pop"] * impact)})
    return out


def cascade(zones, impacts, rounds=4):
    """Butterfly effect engine: first-order damage spreads through dependencies."""
    total = sum(z["pop"] for z in zones)
    hit = min(1.0, 3 * sum(i["affected"] for i in impacts) / total)
    dmg = {n: 0.0 for n in NODES}
    dmg.update(power=hit * 0.9, roads=hit, comms=hit * 0.5, water=hit * 0.4)
    history = [dict(dmg)]
    for _ in range(rounds):
        for node, deps in DEPENDS.items():
            loss = sum(w * dmg[d] for d, w in deps.items())
            dmg[node] = max(dmg[node], min(1.0, loss))
        history.append(dict(dmg))
    return {"rounds": [{k: round(v, 2) for k, v in h.items()} for h in history], "final": history[-1]}


def optimize(impacts, resources):
    """Resource optimizer: proportional split by need, largest-remainder rounding."""
    need = {i["id"]: i["affected"] for i in impacts if i["affected"] > 0}
    total = sum(need.values())
    if total == 0:
        return {}
    plan = {z: {} for z in need}
    for res, qty in resources.items():
        raw = {z: qty * n / total for z, n in need.items()}
        base = {z: int(v) for z, v in raw.items()}
        extra = sorted(raw, key=lambda z: raw[z] - base[z], reverse=True)[: qty - sum(base.values())]
        for z in extra:
            base[z] += 1
        for z, v in base.items():
            if v:
                plan[z][res] = v
    return plan


def explain(zones, impacts, top=3):
    """AI decision explainer: transparent weighted factors behind each priority."""
    by_id = {z["id"]: z for z in zones}
    hit = [i for i in impacts if i["affected"] > 0]
    if not hit:
        return []
    peak = max(i["affected"] for i in hit)
    rows = []
    for i in hit:
        z = by_id[i["id"]]
        f = {"people affected": 0.6 * i["affected"] / peak,
             "low-lying ground": 0.25 * (10 - z["elevation"]) / 10,
             "no hospital in zone": 0.15 * (0 if z["hospital"] else 1)}
        rows.append((sum(f.values()), i, f))
    rows.sort(key=lambda t: t[0], reverse=True)
    out = []
    for score, i, f in rows[:top]:
        lead = max(f, key=f.get)
        out.append({"zone": i["id"], "score": round(score, 2),
                    "factors": {k: round(v, 2) for k, v in f.items()},
                    "text": f"Zone {i['id']} ranks high (score {score:.2f}) mainly because of {lead}; "
                            f"{i['affected']} people are affected."})
    return out


def trust(reports):
    """Trust engine: combine independent reports per zone (noisy-OR)."""
    miss = {}
    for rep in reports:
        miss[rep["zone"]] = miss.get(rep["zone"], 1.0) * (1 - SOURCE_WEIGHT[rep["source"]])
    out = []
    for zone, m in miss.items():
        score = round(1 - m, 2)
        label = "verified" if score >= 0.85 else "likely" if score >= 0.6 else "unverified"
        out.append({"zone": zone, "score": score, "label": label})
    return sorted(out, key=lambda t: t["score"], reverse=True)


def recovery(final_damage):
    """Recovery planner: repairs ordered by dependency (power first), grouped in phases."""
    tasks = []
    for node in NODES:
        d = final_damage.get(node, 0)
        if d >= 0.1:
            days = max(1, math.ceil(d * REPAIR_DAYS[node]))
            phase = PHASES[0] if days <= 3 else PHASES[1] if days <= 14 else PHASES[2]
            tasks.append({"phase": phase, "task": f"Restore {node}", "days": days})
    return sorted(tasks, key=lambda t: (PHASES.index(t["phase"]), NODES.index(t["task"].split()[1])))


def rehearsal_brief(key, zones, top=5):
    """Crisis rehearsal mode: a drill scenario and the units each hot zone needs."""
    kind, sev, r, c = SCENARIOS[key]
    hot = sorted(simulate(zones, kind, sev, r, c), key=lambda i: i["affected"], reverse=True)[:top]
    return {"kind": kind, "severity": sev,
            "zones": [{"id": i["id"], "needed": math.ceil(i["affected"] / 600)} for i in hot]}


def rehearsal_score(key, zones, plan):
    """Score a responder plan {zone: units}: reward coverage, penalise waste."""
    brief = rehearsal_brief(key, zones)
    need = sum(z["needed"] for z in brief["zones"])
    covered = sum(min(plan.get(z["id"], 0), z["needed"]) for z in brief["zones"])
    waste = sum(max(0, plan.get(z["id"], 0) - z["needed"]) for z in brief["zones"])
    score = max(0, round(100 * covered / need - 3 * waste)) if need else 100
    grade = "Ready" if score >= 85 else "Needs work" if score >= 50 else "Not ready"
    return {"score": score, "grade": grade, "covered": covered, "needed": need, "wasted": waste}
