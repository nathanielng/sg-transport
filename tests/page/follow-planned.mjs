// Rides every journey in a JSON file (argv 2) from the planner through the progress logic, and prints how each went.
// Used by tests/test_follow.py.
import { readFileSync } from "node:fs";

const source = readFileSync(new URL("../../bus-index.html", import.meta.url), "utf8").split("// <follow>")[1].split("// </follow>")[0];
const F = new Function(`${source}; return { followLegs, followStart, followFix, followTap, followView, flat };`)();
let seed = 11;
const rnd = () => (seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648;

// tunnels: trains give no fixes, and you tap as you board; bend: how far roads leave the straight line, as a share of its length
function follow(journey, { tunnels, bend, acc, every }) {
  const legs = F.followLegs(journey);
  let t = 1.8e12, state = F.followStart(legs, t), next = 0;
  const alerts = new Set(), early = [];
  const see = (p, silent) => {
    t += 1000;
    if (!silent && t >= next) {
      next = t + every * 1000;
      const a = rnd() * 6.283, r = acc * 0.7 * Math.sqrt(rnd());
      state = F.followFix(state, legs, { lat: p[0] + r * Math.cos(a) / 110570, lon: p[1] + r * Math.sin(a) / 111270, acc, t });
    }
    const v = F.followView(state, legs, t);
    if (v.alert) alerts.add(`${v.leg} ${v.alert}`);
    return v;
  };
  journey.legs.forEach((l, li) => {
    const riding = l.mode !== "walk", silent = tunnels && l.mode === "rail";
    const speed = !riding ? 1.3 : l.mode === "rail" ? 16 : 9;
    if (riding) for (let i = 0; i < 100; i++) see(l.path[0], silent);
    if (silent) while (state.leg < li) state = F.followTap(state, legs, "next", t);
    if (silent && state.leg === li && state.phase === "wait") state = F.followTap(state, legs, "next", t);
    for (let i = 1; i < l.path.length; i++) {
      const [a, b] = [l.path[i - 1], l.path[i]], long = F.flat(a, b), n = Math.max(1, Math.round(long / speed));
      const side = l.mode === "bus" && long ? bend * (rnd() < 0.5 ? -1 : 1) : 0;
      for (let k = 1; k <= n; k++) {
        const f = k / n, off = side * Math.sin(Math.PI * f);
        const v = see([a[0] + (b[0] - a[0]) * f - (b[1] - a[1]) * off, a[1] + (b[1] - a[1]) * f + (b[0] - a[0]) * off], silent);
        if (riding && !silent && v.leg === li && v.phase === "ride" && v.stopsLeft != null) early.push(v.stopsLeft - (l.path.length - 1 - i + (f < 1 ? 1 : 0)));
      }
      if (riding) for (let k = 0; k < 15; k++) see(b, silent);
    }
    if (riding) for (let i = 0; i < 60; i++) see(l.path.at(-1), silent && i < 30);
  });
  for (let i = 0; i < 20; i++) see(journey.legs.at(-1).path.at(-1));
  const warned = journey.legs.every((l, i) => l.mode === "walk" || ["next", "now"].some((a) => alerts.has(`${i} ${a}`)));
  return { phase: state.phase, leg: state.leg, of: legs.length, false: [...alerts].filter((a) => /missed|off|wrongway/.test(a)), warned,
    late: early.filter((e) => e > 1).length, wrong: early.filter((e) => Math.abs(e) > 1).length, seen: early.length };
}
const options = JSON.parse(process.argv[3] || "{}");
const journeys = JSON.parse(readFileSync(process.argv[2], "utf8"));
console.log(JSON.stringify(journeys.map((j) => follow(j, { tunnels: false, bend: 0.1, acc: 15, every: 2, ...options }))));
