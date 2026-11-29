"""Chat assistant: local intent engine over CrisisGrid data.
Optional LLM polish via Gemini REST (stdlib only). It is OFF unless GEMINI_API_KEY is set,
and any failure silently falls back to the local answer, so it can never break the app."""
import json
import os
import urllib.request

from . import engine

HELP = ("I can answer about the current scenario: how many people are affected, which zones are "
        "priority and why, where to send ambulances/boats/food, hospital and power risk, "
        "recovery order, and how report trust works. Try: 'Which zone needs help first?'")
INTENTS = {
    "people": ("people", "affected", "kitne", "population", "impact"),
    "priority": ("priority", "first", "pehle", "where", "kahan", "zone", "why", "kyun"),
    "resource": ("ambulance", "boat", "food", "resource", "send", "allocate"),
    "hospital": ("hospital", "power", "cascade", "butterfly", "spread"),
    "recovery": ("recover", "repair", "rebuild", "restore"),
    "trust": ("trust", "report", "fake", "verify"),
}


def local_answer(question, zones, scenario, resources):
    q = question.lower()
    kind, sev, r, c = scenario
    impacts = engine.simulate(zones, kind, sev, r, c)
    scores = {k: sum(w in q for w in ws) for k, ws in INTENTS.items()}
    intent = max(scores, key=scores.get)
    if scores[intent] == 0:
        return HELP
    head = f"For a {kind} of severity {sev} at {engine.ROWS[r]}{c + 1}: "
    hit = [i for i in impacts if i["affected"]]
    if not hit:
        return head + "no zones are affected. Try a higher severity or another epicentre."
    if intent == "people":
        return head + f"{sum(i['affected'] for i in hit):,} people are affected across {len(hit)} zones."
    if intent == "priority":
        return head + " ".join(x["text"] for x in engine.explain(zones, impacts))
    if intent == "resource":
        plan = engine.optimize(impacts, resources)
        top = sorted(plan.items(), key=lambda kv: sum(kv[1].values()), reverse=True)[:3]
        lines = [f"zone {z} gets " + ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in p.items()) for z, p in top]
        return head + "; ".join(lines) + "."
    casc = engine.cascade(zones, impacts)["final"]
    if intent == "hospital":
        return head + (f"power is {casc['power']:.0%} damaged, which pushes hospitals to "
                       f"{casc['hospitals']:.0%} damage through water and road dependencies.")
    if intent == "recovery":
        tasks = engine.recovery(casc)
        return head + "; ".join(f"{t['task']} (~{t['days']} days)" for t in tasks) + "."
    return ("Trust combines independent reports per zone. A citizen report counts 40%, a sensor 70%, "
            "an official 90%. Scores of 85% or more are verified, 60% or more likely.")


def _polish(key, question, facts):
    model = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash")
    prompt = ("You are a disaster-response assistant. Answer in at most 3 short sentences using ONLY "
              f"these facts; do not invent numbers.\nFacts: {facts}\nQuestion: {question}")
    req = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        data=json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode(),
        headers={"Content-Type": "application/json", "x-goog-api-key": key})
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.load(resp)
        return data["candidates"][0]["content"]["parts"][0]["text"].strip() or None
    except Exception:  # network, quota, bad key, bad JSON: never surface, just fall back
        return None


def reply(question, zones, scenario, resources):
    facts = local_answer(question, zones, scenario, resources)
    key = os.environ.get("GEMINI_API_KEY")
    text = _polish(key, question, facts) if key and facts != HELP else None
    return {"answer": text or facts, "source": "llm" if text else "local"}
