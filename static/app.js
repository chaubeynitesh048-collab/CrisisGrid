(() => {
  "use strict";
  const csrf = document.querySelector('meta[name="csrf-token"]').content;
  const $ = (id) => document.getElementById(id);
  const state = { r: 2, c: 2, zones: [], impact: {} };

  async function api(path, body) {
    const res = await fetch(path, {
      method: body ? "POST" : "GET",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
      body: body ? JSON.stringify(body) : undefined,
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Request failed");
    return data;
  }
  const el = (tag, text, cls) => {
    const n = document.createElement(tag);
    if (text !== undefined) n.textContent = text;
    if (cls) n.className = cls;
    return n;
  };
  const put = (id, ...nodes) => $(id).replaceChildren(...nodes);
  const fail = (id, e) => put(id, el("p", e.message, "error"));
  function table(heads, rows) {
    const t = el("table"), h = el("tr");
    heads.forEach((x) => { const th = el("th", x); th.scope = "col"; h.append(th); });
    t.append(h);
    rows.forEach((r) => { const tr = el("tr"); r.forEach((x) => tr.append(el("td", x))); t.append(tr); });
    return t;
  }
  async function loadHistory() {
    try {
      const d = await api("/api/history");
      if (d.demo) return put("out-history", el("p", "Demo sessions do not save history. Create an account to keep your simulations.", "hint"));
      put("out-history", d.items.length
        ? table(["When", "Disaster", "Severity", "Epicentre", "People affected"], d.items.map((i) => [i.when, i.kind, String(i.severity), i.zone, i.people.toLocaleString()]))
        : el("p", "No simulations yet. Run one above and it will appear here.", "hint"));
    } catch (err) { fail("out-history", err); }
  }
  const level = (v) => (v >= 0.6 ? 3 : v >= 0.3 ? 2 : v > 0 ? 1 : 0);
  const pct = (v) => Math.round(v * 100) + "%";

  function drawMap() {
    const map = $("map");
    map.replaceChildren();
    for (const z of state.zones) {
      const imp = state.impact[z.id] || 0;
      const tags = (z.hospital ? " H" : "") + (z.shelter ? " S" : "");
      const b = el("button", z.id + tags + (imp ? " " + pct(imp) : ""), "cell l" + level(imp));
      b.type = "button";
      const picked = z.r === state.r && z.c === state.c;
      b.setAttribute("aria-pressed", picked);
      b.setAttribute("aria-label", `Zone ${z.id}, population ${z.pop}, elevation ${z.elevation}` +
        (z.hospital ? ", hospital" : "") + (z.shelter ? ", shelter" : "") +
        (imp ? `, impact ${pct(imp)}` : "") + (picked ? ", epicentre" : ""));
      b.addEventListener("click", () => {
        state.r = z.r; state.c = z.c;
        $("epi").textContent = "Epicentre: " + z.id;
        drawMap();
      });
      map.append(b);
    }
  }

  function render(d) {
    state.impact = Object.fromEntries(d.impacts.map((i) => [i.id, i.impact]));
    drawMap();
    $("summary").textContent = d.people
      ? `${d.people.toLocaleString()} people affected in ${d.impacts.filter((i) => i.affected).length} zones.`
      : "No zones affected. Try a higher severity or another epicentre.";
    const last = d.cascade.rounds.length - 1;
    const box = el("div");
    Object.keys(d.cascade.final).forEach((n) => {
      const lab = el("label", `${n}: ${pct(d.cascade.final[n])} damaged (round 0: ${pct(d.cascade.rounds[0][n])})`);
      const p = el("progress"); p.max = 100; p.value = Math.round(d.cascade.final[n] * 100);
      lab.htmlFor = "p-" + n; p.id = "p-" + n; box.append(lab, p);
    });
    put("out-cascade", box, el("p", `Spread settled after ${last} rounds.`, "hint"));
    const rows = Object.entries(d.plan).map(([z, r]) => [z, Object.entries(r).map(([k, v]) => `${v} ${k.replace("_", " ")}`).join(", ")]);
    put("out-plan", rows.length ? table(["Zone", "Send"], rows) : el("p", "Nothing to allocate."));
    put("out-why", ...(d.explain.length ? d.explain.map((x) => el("p", x.text)) : [el("p", "No priorities yet.")]));
    const rec = d.recovery.map((t) => [t.phase, t.task, t.days + " days"]);
    loadHistory();
    put("out-recovery", rec.length ? table(["Phase", "Task", "Estimate"], rec) : el("p", "No repairs needed."));
  }

  $("sim-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      render(await api("/api/analyze", {
        kind: $("kind").value, severity: +$("sev").value, r: state.r, c: state.c,
        resources: { ambulances: +$("amb").value, food_kits: +$("food").value, boats: +$("boats").value },
      }));
    } catch (err) { $("summary").textContent = err.message; }
  });

  $("trust-btn").addEventListener("click", async () => {
    const reports = $("reports").value.split("\n").map((l) => l.trim()).filter(Boolean).map((l) => {
      const [zone, source] = l.split(",").map((s) => s.trim());
      return { zone: (zone || "").toUpperCase(), source: (source || "").toLowerCase() };
    });
    try {
      const d = await api("/api/trust", { reports });
      put("out-trust", table(["Zone", "Trust", "Status"], d.results.map((r) => [r.zone, pct(r.score), r.label])));
    } catch (err) { fail("out-trust", err); }
  });

  $("drill-btn").addEventListener("click", async () => {
    try {
      const d = await api("/api/rehearsal/" + $("scenario").value);
      const f = $("drill-form");
      f.hidden = false; f.replaceChildren(el("p", `${d.kind} drill, severity ${d.severity}. Assign response teams (0-100) per zone.`));
      d.zones.forEach((z) => {
        const lab = el("label", `Zone ${z.id}`); lab.htmlFor = "u-" + z.id;
        const i = el("input"); i.id = "u-" + z.id; i.type = "number"; i.min = 0; i.max = 100; i.value = 0; i.dataset.zone = z.id;
        f.append(lab, i);
      });
      const b = el("button", "Score my plan", "btn"); b.type = "submit"; f.append(b);
    } catch (err) { fail("out-drill", err); }
  });
  $("drill-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const plan = {};
    e.target.querySelectorAll("input").forEach((i) => { plan[i.dataset.zone] = parseInt(i.value, 10) || 0; });
    try {
      const d = await api("/api/rehearsal/" + $("scenario").value, { plan });
      put("out-drill", el("p", `${d.score}/100`, "score"), el("p", `${d.grade}: covered ${d.covered} of ${d.needed} needed teams, ${d.wasted} sent where not needed.`));
    } catch (err) { fail("out-drill", err); }
  });

  $("chat-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const q = $("chat-q").value.trim();
    if (!q) return;
    const log = $("chat-log");
    log.append(el("p", "You: " + q, "me"));
    $("chat-q").value = "";
    try {
      const d = await api("/api/chat", { question: q, scenario: {
        kind: $("kind").value, severity: +$("sev").value, r: state.r, c: state.c,
        resources: { ambulances: +$("amb").value, food_kits: +$("food").value, boats: +$("boats").value } } });
      log.append(el("p", "Assistant: " + d.answer, "bot"));
    } catch (err) { log.append(el("p", err.message, "error")); }
    log.scrollTop = log.scrollHeight;
  });

  loadHistory();
  api("/api/city").then((d) => { state.zones = d.zones; drawMap(); }).catch((e) => fail("summary", e));
})();
