// Following a journey: the progress logic (between the <follow> marks in bus-index.html) on simulated trips.
// Needs only Node. Each trip is a true position second by second, seen through fixes with a chosen error.
// Run through pytest (tests/test_page.py), or: node --test tests/page/follow-logic.test.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const HTML = readFileSync(new URL("../../bus-index.html", import.meta.url), "utf8");
const source = HTML.split("// <follow>")[1].split("// </follow>")[0];
const F = new Function(`${source}; return { followLegs, followStart, followFix, followTap, followView, followText, followSaved, followRestored, followLimit, flat };`)();

// Places are given in metres east and north of a point in Singapore.
const at = ([x, y]) => [1.3 + y / 110570, 103.8 + x / 111270];
const stop = (name, xy, code = "") => ({ name, code, lat: at(xy)[0], lon: at(xy)[1] });
const walk = (from, to, distance) => ({ mode: "walk", route: "", from, to, wait: 0, duration: Math.round(distance / 1.1), distance, stops: 0, path: [[from.lat, from.lon], [to.lat, to.lon]] });
const ride = (route, places, { mode = "bus", road, duration, ...extra } = {}) => {
  const path = road ? road.map(at) : places.map((p) => [p.lat, p.lon]);
  return { mode, route, from: places[0], to: places.at(-1), wait: 300, duration: duration || places.length * 90, distance: 0, stops: places.length - 1, via: places.slice(1, -1), path, ...extra };
};
const journey = (...legs) => ({ duration: legs.reduce((t, l) => t + l.duration + l.wait, 0), legs });

// A repeatable random number, so a failing trip fails again
function random(seed) { return () => { seed = (seed * 1103515245 + 12345) % 2147483648; return seed / 2147483648; }; }

// Runs a trip. Parts: { to: [x, y], speed } moves there; { wait: s } stays; { silent: true } gives no fixes; { acc } sets the error;
// { tap } presses a button; { restore: true } closes and reopens the page; { jump: [x, y] } is one wild fix.
// Returns what the page would show at every second: { t, xy, view, state, text }.
function run(j, start, parts, { every = 1, acc = 10, seed = 7, service } = {}) {
  const legs = F.followLegs(j), rnd = random(seed), log = [];
  let t = 1_800_000_000_000, xy = start, state = F.followStart(legs, t), next = t;
  if (service) state = { ...state, service };
  const show = () => { const view = F.followView(state, legs, t); log.push({ t, xy, view, state, text: F.followText(view, legs, state, (p) => p.name, (l) => `${l} line`) }); };
  const second = (part) => {
    t += 1000;
    if (!part.silent && t >= next) {
      const e = part.acc || acc, a = rnd() * 2 * Math.PI, r = e * 0.7 * Math.sqrt(rnd()) ;
      const [lat, lon] = at([xy[0] + r * Math.cos(a), xy[1] + r * Math.sin(a)]);
      state = F.followFix(state, legs, { lat, lon, acc: e, t });
      next = t + every * 1000;
    }
    show();
  };
  for (const part of parts) {
    if (part.tap !== undefined) { state = F.followTap(state, legs, part.tap, t); show(); continue; }
    if (part.restore) { state = F.followRestored(JSON.parse(JSON.stringify(F.followSaved(state)))); show(); continue; }
    if (part.jump) { const [lat, lon] = at(part.jump); state = F.followFix(state, legs, { lat, lon, acc: 10, t: t + 1 }); show(); continue; }
    if (part.wait) { for (let i = 0; i < part.wait; i++) second(part); continue; }
    const [x0, y0] = xy, [x1, y1] = part.to, n = Math.max(1, Math.round(Math.hypot(x1 - x0, y1 - y0) / part.speed));
    for (let i = 1; i <= n; i++) { xy = [x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n]; second(part); }
  }
  return { log, legs, last: log.at(-1), alerts: (leg = 0) => log.filter((l) => l.view.leg === leg).map((l) => l.view.alert).filter((a, i, all) => a !== all[i - 1]),
    phases: log.map((l) => `${l.view.phase}${l.view.leg ?? ""}`).filter((p, i, all) => p !== all[i - 1]) };
}
// A bus calling at each point: drive, then halt
const drive = (points, speed = 9, halt = 15, extra = {}) => points.flatMap((to) => [{ to, speed, ...extra }, { wait: halt, ...extra }]);

const S = Array.from({ length: 8 }, (_, i) => stop(`S${i}`, [i * 400, 0], `1000${i}`));
const home = stop("Home", [0, -200]), work = stop("Work", [2800, 180]);
const simple = journey(walk(home, S[0], 200), ride("14", S), walk(S[7], work, 180));
const toStop = [{ to: [0, 0], speed: 1.3 }, { wait: 120 }];
const onBus = drive([1, 2, 3, 4, 5, 6, 7].map((i) => [i * 400, 0]));
const offBus = [{ to: [2800, 180], speed: 1.3, }, { wait: 5 }];

for (const [name, options] of [["a good signal", {}], ["a fix every 10 s", { every: 10 }], ["35 m of error", { acc: 35, every: 3 }], ["80 m of error", { acc: 80, every: 3 }]]) {
  test(`a bus trip from door to door, with ${name}`, () => {
    for (const seed of [1, 2, 3, 4, 5]) {
      const trip = run(simple, [0, -200], [...toStop, ...onBus, { wait: 25 }, ...offBus, { wait: 20 }], { ...options, seed });
      assert.deepEqual(trip.phases, ["walk0", "wait1", "ride1", "alight1", "walk2", "done"], `seed ${seed}`);
      assert.deepEqual(trip.alerts(1), [null, "soon", "next", "now"]);
    }
  });
}

test("the stops left are right, or one low for a moment, all along the ride", () => {
  const trip = run(simple, [0, -200], [...toStop, ...onBus]);
  for (const { xy, view } of trip.log.filter((l) => l.view.phase === "ride" && l.view.sure === "gps")) {
    const true_ = 7 - Math.floor(xy[0] / 400 + 1e-6);
    assert.ok([true_, true_ - 1, true_ + 1].includes(view.stopsLeft), `at ${xy[0]} m: ${view.stopsLeft} left, really ${true_}`);
    if (view.stopsLeft === true_ + 1) assert.ok(xy[0] % 400 < 60, `behind at ${xy[0]}`);
    if (view.stopsLeft === true_ - 1) assert.ok(400 - xy[0] % 400 < 60, `ahead at ${xy[0]}`);
  }
});

test("the warning to get off comes at least a stop ahead", () => {
  const trip = run(simple, [0, -200], [...toStop, ...onBus]);
  assert.ok(trip.log.find((l) => l.view.alert === "soon").xy[0] < 2100);
  const next = trip.log.find((l) => l.view.alert === "next");
  assert.ok(next.xy[0] < 2460, `"next stop" at ${next.xy[0]} m`);
  assert.match(next.text.head, /^Get off at the next stop$/);
  assert.match(next.text.detail, /^S7, \d+ m ahead/);
  assert.match(trip.log.find((l) => l.view.alert === "now").text.head, /^Get off here: S7$/);
});

test("waiting at the stop, or strolling along the road, is not being on the bus", () => {
  const trip = run(simple, [0, 0], [{ wait: 400 }, { to: [250, 0], speed: 1.3 }, { to: [0, 0], speed: 1.3 }], { acc: 40 });
  assert.equal(trip.last.view.phase, "wait");
  assert.equal(trip.last.view.alert, null);
  assert.match(trip.last.text.head, /Wait for bus 14/);
});

test("a wild GPS jump changes nothing", () => {
  const parts = [...toStop, ...onBus.slice(0, 4)];
  const trip = run(simple, [0, -200], [...parts, { jump: [2700, 0] }, { wait: 2 }, { jump: [-9000, 4000] }, { wait: 2 }]);
  assert.equal(trip.last.view.phase, "ride");
  assert.equal(trip.last.view.stopsLeft, 5);
  assert.equal(trip.last.view.alert, null);
});

test("staying on past the stop is noticed", () => {
  for (const every of [1, 8]) {
    const trip = run(simple, [0, -200], [...toStop, ...onBus.slice(0, -2), { to: [2800, 0], speed: 9 }, { to: [3600, 0], speed: 9 }], { every });
    assert.equal(trip.last.view.alert, "missed");
    assert.match(trip.last.text.head, /gone past S7/);
    assert.match(trip.last.text.source, /^From your location/);
    assert.ok(trip.log.find((l) => l.view.alert === "missed").xy[0] < 3300, "within a stop or so");
  }
});

test("a long halt at the stop is not taken for getting off when the bus then drives on", () => {
  const trip = run(simple, [0, -200], [...toStop, ...onBus.slice(0, -1), { wait: 70 }, { to: [3700, 0], speed: 9 }]);
  assert.equal(trip.last.view.alert, "missed");
});

test("going back to a missed stop puts the journey right", () => {
  const trip = run(simple, [0, -200], [...toStop, ...onBus.slice(0, -2), { to: [3200, 0], speed: 9 }, { wait: 20 }, { to: [2800, 0], speed: 1.4 }, ...offBus, { wait: 20 }]);
  assert.ok(trip.alerts(1).includes("missed"));
  assert.equal(trip.last.view.phase, "done");
});

test("the bus going the other way, and a bus that turns off, are noticed", () => {
  const back = run(simple, [0, -200], [...toStop, { to: [-1200, 0], speed: 9 }]);
  assert.equal(back.last.view.alert, "off");
  const turned = run(simple, [0, -200], [...toStop, ...onBus.slice(0, 4), { to: [800, 1200], speed: 9 }]);
  assert.equal(turned.last.view.alert, "off");
  assert.match(turned.last.text.detail, /bus number and direction/);
  const reverse = run(simple, [1600, 0], [{ tap: "next" }, { tap: { at: undefined } }, { tap: "next" }, { tap: { at: 4 } }, { wait: 5 }, { to: [600, 0], speed: 9 }]);
  assert.equal(reverse.last.view.alert, "wrongway");
});

test("a lost signal gives an estimate that says so, then real positions again", () => {
  const parts = [...toStop, ...onBus.slice(0, 4), { ...onBus[4], silent: true }, { ...onBus[5], silent: true }, { ...onBus[6], silent: true }];
  const lost = run(simple, [0, -200], parts);
  assert.equal(lost.last.view.sure, "estimate");
  assert.match(lost.last.text.source, /Estimate from travel times: no usable location for/);
  assert.match(lost.last.text.head, /about/i);
  const found = run(simple, [0, -200], [...parts, ...onBus.slice(7), { wait: 25 }, ...offBus, { wait: 20 }]);
  assert.equal(found.last.view.phase, "done");
  assert.ok(!found.alerts(1).includes("missed") && !found.alerts(1).includes("off"));
});

test("very poor accuracy counts as no location", () => {
  const trip = run(simple, [0, -200], [...toStop, ...onBus.slice(0, 4), { to: [1200, 0], speed: 9, acc: 900 }]);
  assert.equal(trip.last.view.sure, "estimate");
});

test("an estimate never ends the ride by itself", () => {
  const trip = run(simple, [0, -200], [...toStop, ...onBus.slice(0, 4), { wait: 3600, silent: true }]);
  assert.equal(trip.last.view.phase, "ride");
  assert.match(trip.last.text.head, /You may be at S7 by now/);
});

test("closing the page mid-ride and opening it further on picks the ride up", () => {
  const away = [{ ...onBus[4], silent: true }, { ...onBus[5], silent: true }, { ...onBus[6], silent: true }, { ...onBus[7], silent: true }, { wait: 60, silent: true }];
  const trip = run(simple, [0, -200], [...toStop, ...onBus.slice(0, 4), { restore: true }, ...away, ...onBus.slice(8), { wait: 25 }, ...offBus, { wait: 20 }]);
  assert.deepEqual(trip.phases, ["walk0", "wait1", "ride1", "alight1", "walk2", "done"]);
});

test("a page closed at the bus stop and opened on the bus finds the ride", () => {
  const trip = run(simple, [0, -200], [...toStop, { restore: true }, { to: [1200, 0], speed: 9, silent: true }, { to: [1600, 0], speed: 9 }]);
  assert.equal(trip.last.view.phase, "ride");
  assert.ok([3, 4].includes(trip.last.view.stopsLeft));
});

// ---- a journey with a change
const T = Array.from({ length: 6 }, (_, i) => stop(`T${i}`, [2800 + 60, 40 + i * 400], `2000${i}`));
const change = journey(walk(home, S[0], 200), ride("14", S), walk(S[7], T[0], 72), ride("22", T), walk(T[5], stop("Work", [2960, 2040]), 100));
const secondBus = drive([1, 2, 3, 4, 5].map((i) => [2860, 40 + i * 400]));
test("a change of bus: each part in turn", () => {
  for (const seed of [1, 2, 3]) {
    const trip = run(change, [0, -200], [...toStop, ...onBus, { wait: 15 }, { to: [2860, 40], speed: 1.3 }, { wait: 200 }, ...secondBus, { wait: 25 }, { to: [2960, 2040], speed: 1.3 }, { wait: 10 }], { seed, every: 2 });
    assert.deepEqual(trip.phases.filter((p) => p !== "walk2"), ["walk0", "wait1", "ride1", "alight1", "wait3", "ride3", "alight3", "walk4", "done"]);
    assert.match(trip.log.find((l) => l.view.phase === "alight").text.then, /^Then walk 70 m to T0\.$/);
  }
});

test("a phone in a pocket through the first bus and the change finds the second bus", () => {
  const away = [...onBus, { to: [2860, 40], speed: 1.3 }, { wait: 120 }, ...secondBus.slice(0, 2)].map((p) => ({ ...p, silent: true }));
  const trip = run(change, [0, -200], [...toStop, ...away, ...secondBus.slice(2, 5)]);
  assert.equal(trip.last.view.phase, "ride");
  assert.equal(trip.last.view.leg, 3);
  assert.equal(trip.last.view.picked, true);
  assert.match(trip.last.text.source, /Picked up again after a gap/);
});

test("a phone in a pocket until the wait for the second bus finds that wait", () => {
  const away = [...onBus, { wait: 60 }, { to: [2860, 40], speed: 1.3 }].map((p) => ({ ...p, silent: true }));
  const trip = run(change, [0, -200], [...toStop, ...away, { wait: 60 }]);
  assert.equal(trip.last.view.phase, "wait");
  assert.equal(trip.last.view.leg, 3);
});

// ---- loops
test("a loop service that passes a stop twice counts the right pass", () => {
  // out along a road, round a block and back along the same road: L1 is passed on the way out and again on the way back
  const road = [[0, 0], [1200, 0], [1200, 600], [800, 600], [800, 0], [0, 0], [-800, 0]];
  const L = [stop("L0", [0, 0]), stop("L1", [400, 0]), stop("L2", [1200, 300]), stop("L3", [800, 300]), stop("L1", [400, 0]), stop("L5", [-400, 0]), stop("L6", [-800, 0])];
  const j = journey(ride("300", L, { road }));
  const legs = F.followLegs(j);
  assert.deepEqual(legs[0].stops.map((s) => Math.round(s.along / 10) * 10), [0, 400, 1500, 2500, 3200, 4000, 4400]);
  const parts = [{ wait: 60 }, ...road.slice(1).flatMap((to) => [{ to, speed: 9 }]), { wait: 60 }];
  const trip = run(j, [0, 0], parts, { every: 2 });
  assert.deepEqual(trip.phases, ["wait0", "ride0", "alight0", "done"]);
  const out = trip.log.filter((l) => l.view.phase === "ride" && l.xy[1] === 0 && Math.abs(l.xy[0] - 600) < 10);
  assert.deepEqual([...new Set(out.map((l) => l.view.stopsLeft))], [5, 3], "past L1 going out, and before it coming back");
});

// ---- several services at one stop
const alt = journey(ride("14", S, { also: ["16", "77"], alsoOther: ["77"] }));
test("another service on other roads: distance only, still told when to get off", () => {
  const trip = run(alt, [0, 0], [{ wait: 30 }, { to: [0, 900], speed: 9 }, { to: [2800, 900], speed: 9 }, { to: [2800, 0], speed: 9 }, { wait: 60 }], { service: "77" });
  assert.deepEqual(trip.alerts(0), [null, "soon", "next", "now"]);
  assert.equal(trip.last.view.phase, "done");
  assert.ok(trip.log.filter((l) => l.view.phase === "ride").every((l) => l.view.stopsLeft === null));
  const missed = run(alt, [0, 0], [{ wait: 30 }, { to: [0, 900], speed: 9 }, { to: [2800, 900], speed: 9 }, { to: [2800, -900], speed: 9 }], { service: "77" });
  assert.equal(missed.last.view.alert, "missed");
});
test("the same bus, not chosen, is reported as off the route, with the choice pointed out", () => {
  const trip = run(alt, [0, 0], [{ wait: 30 }, { to: [0, 1200], speed: 9 }]);
  assert.equal(trip.last.view.alert, "off");
  const later = run(alt, [0, 0], [{ wait: 30 }, { to: [400, 0], speed: 9 }, { to: [400, 1200], speed: 9 }]);
  assert.match(later.last.text.detail, /choose it below/);
});

// ---- trains
const M = Array.from({ length: 7 }, (_, i) => stop(`M${i}`, [i * 1200, 0]));
const metro = journey(walk(home, M[0], 200), ride("NS", M, { mode: "rail", duration: 6 * 115 }), walk(M[6], stop("Work", [7200, 300]), 300));
const train = drive([1, 2, 3, 4, 5, 6].map((i) => [i * 1200, 0]), 14, 30, { silent: true });
test("a train in a tunnel: a tap to board, then an estimate, never a claim", () => {
  const trip = run(metro, [0, -200], [{ to: [0, -60], speed: 1.3 }, { wait: 200, silent: true }, { tap: "next" }, ...train.slice(0, -1)]);
  const rides = trip.log.filter((l) => l.view.phase === "ride");
  assert.ok(rides.every((l) => l.view.sure !== "gps"));
  assert.ok(rides.slice(60).every((l) => /estimate/i.test(l.text.source)));
  for (const l of rides.slice(60)) {
    const really = 6 - Math.floor(l.xy[0] / 1200 + 1e-6);
    assert.ok(Math.abs(l.view.stopsLeft - really) <= 1, `${l.view.stopsLeft} against ${really}`);
  }
  assert.ok(trip.alerts(1).includes("next") && !trip.alerts(1).includes("now"), "warned, but not told it is here");
});
test("underground without a tap the page stays at boarding and says why", () => {
  const trip = run(metro, [0, -200], [{ to: [0, -60], speed: 1.3 }, { wait: 60, silent: true }, ...train]);
  assert.equal(trip.last.view.phase, "wait");
  assert.match(trip.last.text.source, /tap “I'm on board”/);
});
test("saying which station you are at corrects the estimate", () => {
  const trip = run(metro, [0, -200], [{ to: [0, -60], speed: 1.3 }, { tap: "next" }, { wait: 60, silent: true }, { tap: { at: 5 } }]);
  assert.equal(trip.last.view.stopsLeft, 1);
  assert.equal(trip.last.view.alert, "next");
  assert.equal(trip.last.view.sure, "tap");
  const end = run(metro, [0, -200], [{ to: [0, -60], speed: 1.3 }, { tap: "next" }, { tap: { at: 6 } }, { tap: "next" }]);
  assert.equal(end.last.view.phase, "walk");
  assert.equal(end.last.view.leg, 2);
});
test("coming up from the train and walking off finishes the journey without a tap", () => {
  const trip = run(metro, [0, -200], [{ to: [0, -60], speed: 1.3 }, { tap: "next" }, ...train, { wait: 100, silent: true }, { to: [7200, 300], speed: 1.3 }, { wait: 10 }]);
  assert.equal(trip.last.view.phase, "done");
  assert.ok(!trip.alerts(1).includes("missed"));
});
test("a train above ground is followed by GPS", () => {
  const trip = run(metro, [0, -200], [{ to: [0, 0], speed: 1.3 }, { wait: 60 }, ...drive([1, 2, 3, 4, 5, 6].map((i) => [i * 1200, 0]), 16, 30), { wait: 30 }], { every: 3, acc: 30 });
  assert.deepEqual(trip.phases.slice(0, 4), ["walk0", "wait1", "ride1", "alight1"]);
  assert.deepEqual(trip.alerts(1), [null, "soon", "next", "now"]);
});
test("a change inside one station is part of getting on the next train", () => {
  const N = Array.from({ length: 3 }, (_, i) => stop(`N${i}`, [7200, i * 1000]));
  const j = journey(ride("NS", M, { mode: "rail" }), walk(M[6], N[0], 0), ride("CC", N, { mode: "rail" }));
  const trip = run(j, [0, 0], [{ tap: "next" }, { tap: { at: 6 } }, { tap: "next" }]);
  assert.match(trip.log.at(-2).text.then, /^Then change to the CC line\.$/);
  assert.equal(trip.last.view.leg, 2);
  assert.match(trip.last.text.head, /Take the CC line/);
});

// ---- buttons, limits and what is kept
test("Back undoes a tap", () => {
  const trip = run(simple, [0, 0], [{ tap: "next" }, { tap: "next" }, { tap: "back" }, { tap: "back" }, { tap: "back" }]);
  assert.deepEqual(trip.log.map((l) => `${l.view.phase}${l.view.leg}`), ["wait1", "ride1", "wait1", "walk0", "walk0"]);
});
test("without the stops in between (OneMap may leave them out) only distance is given", () => {
  const leg = ride("14", S);
  const trip = run(journey({ ...leg, via: undefined }), [0, 0], [{ wait: 20 }, ...onBus.slice(0, 6)]);
  assert.equal(trip.last.view.stopsLeft, null);
  assert.match(trip.last.text.head, /Get off at S7/);
  assert.match(trip.last.text.detail, /About 1\.\d km to go/);
});
test("our planner's straight lines between stops allow for the road's bends", () => {
  const far = [stop("P0", [0, 0]), stop("P1", [1500, 0]), stop("P2", [3000, 0]), stop("P3", [4500, 0])];
  const trip = run(journey(ride("9", far)), [0, 0], [{ wait: 20 }, ...drive([[400, 300], [1100, 350], [1500, 0], [2200, -350], [3000, 0], [4500, 0]], 11, 5), { wait: 60 }]);
  assert.deepEqual(trip.phases, ["wait0", "ride0", "alight0", "done"]);
  assert.deepEqual(trip.alerts(0).filter((a) => ["off", "missed", "wrongway"].includes(a)), []);
});
test("no fixes are kept, and following has a limit", () => {
  const trip = run(simple, [0, -200], [...toStop, ...onBus.slice(0, 4)]);
  const kept = JSON.stringify(F.followSaved(trip.last.state));
  assert.doesNotMatch(kept, /"lat"|"lon"|103\.8/);
  assert.equal(F.followLimit({ duration: 600 }), 3600000);
  assert.equal(F.followLimit({ duration: 5400 }), 12600000);
  assert.equal(F.followLimit({ duration: 20000 }), 14400000);
});
