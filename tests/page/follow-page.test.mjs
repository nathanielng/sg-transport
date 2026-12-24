// Following a journey on the real page in jsdom: the panel, buttons, screen lock, sound, and picking up after a reload.
// The progress logic itself is tested in follow-logic.test.mjs.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { test } from "node:test";

const { JSDOM, VirtualConsole } = createRequire(process.env.JSDOM_FROM || import.meta.url)("jsdom");
const HTML = readFileSync(new URL("../../bus-index.html", import.meta.url), "utf8");
const START = Date.parse("2026-12-24T04:00:00Z");
const at = (x, y = 0) => [1.3 + y / 110570, 103.8 + x / 111270];
const stop = (i) => ({ name: `Stop ${i}`, code: `1000${i}`, lat: at(i * 400)[0], lon: at(i * 400)[1] });
const S = [0, 1, 2, 3, 4, 5].map(stop);
const place = (name, p) => ({ name, code: "", lat: p[0], lon: p[1] });
const HOME = at(0, -200), WORK = at(2000, 200);
const JOURNEY = { duration: 1200, walk: 400, transfers: 0, fare: null, legs: [
  { mode: "walk", route: "", from: place("Start", HOME), to: S[0], wait: 0, duration: 180, distance: 200, stops: 0, path: [HOME, at(0)] },
  { mode: "bus", route: "14", also: ["16", "77"], alsoOther: ["77"], from: S[0], to: S[5], wait: 300, duration: 500, distance: 2000, stops: 5, via: S.slice(1, 5), path: S.map((s) => [s.lat, s.lon]) },
  { mode: "walk", route: "", from: S[5], to: place("End", WORK), wait: 0, duration: 180, distance: 200, stops: 0, path: [at(2000), WORK] },
] };

// Enough of Leaflet to be called: every layer and map method returns the object itself
function fakeLeaflet(document) {
  const thing = (own = {}) => {
    const o = Object.assign(() => o, own);
    return new Proxy(o, { get: (t, k, self) => (k in own ? own[k] : k === "then" ? undefined : () => self) });
  };
  const dot = () => { const el = document.createElement("div"); el.innerHTML = "<div></div>"; return thing({ getElement: () => el }); };
  const map = () => thing({ getZoom: () => 15, getCenter: () => ({ lat: 1.3, lng: 103.8 }), getSize: () => ({ x: 300, y: 400 }), latLngToContainerPoint: () => ({ x: 150, y: 200 }) });
  return { map, marker: dot, circle: dot, circleMarker: dot, polyline: dot, tileLayer: dot, layerGroup: dot, divIcon: (o) => o, latLngBounds: () => ({}), latLng: () => ({}) };
}

async function open({ storage = {}, geolocation = true, wakeLock = true, clock = START } = {}) {
  const errors = [], timers = new Map(), beeps = [], locks = [], asked = [];
  const gps = new Map();
  let nextId = 1, hidden = false;
  const virtualConsole = new VirtualConsole();
  virtualConsole.on("jsdomError", (e) => { if (!/Not implemented/.test(e.message)) errors.push(e); });
  const dom = new JSDOM(HTML, { url: "https://example.test/bus/index.html", runScripts: "dangerously", virtualConsole,
    beforeParse(w) {
      w.matchMedia = () => ({ matches: false });
      w.scrollTo = () => {};
      w.structuredClone = structuredClone;
      w.Date.now = () => clock;
      const add = (f, ms, every) => { timers.set(nextId, { f, at: clock + (ms || 0), every }); return nextId++; };
      w.setTimeout = (f, ms) => add(f, ms, 0);
      w.setInterval = (f, ms) => add(f, ms, ms);
      w.clearTimeout = w.clearInterval = (id) => timers.delete(id);
      for (const [k, v] of Object.entries(storage)) w.localStorage.setItem(k, v);
      const fix = ([lat, lon], acc = 10) => ({ coords: { latitude: lat, longitude: lon, accuracy: acc } });
      w.fix = fix;
      if (geolocation) Object.defineProperty(w.navigator, "geolocation", { value: {
        getCurrentPosition: (ok) => queueMicrotask(() => ok(fix(w.here || HOME))),
        watchPosition(ok, fail) { gps.set(nextId, { ok, fail }); return nextId++; }, clearWatch: (id) => gps.delete(id) } });
      if (wakeLock) Object.defineProperty(w.navigator, "wakeLock", { value: { async request() { const l = { released: false, async release() { l.released = true; } }; locks.push(l); return l; } } });
      w.AudioContext = class {
        currentTime = 0; destination = {};
        resume() {}
        createGain() { return { gain: { setValueAtTime() {}, exponentialRampToValueAtTime() {} }, connect: (x) => x }; }
        createOscillator() { return { frequency: {}, connect: (x) => x, start: () => beeps.push(clock), stop() {} }; }
      };
      w.L = fakeLeaflet(w.document);
      w.fetch = async (path) => {
        asked.push(path);
        const body = path.includes("/route?") ? { planner: "own", journeys: [JOURNEY] } : path.includes("/arrival") ? { Services: [{ ServiceNo: "14", NextBus: { EstimatedArrival: new Date(Date.now() + 260000).toISOString() } }] } : {};
        return { ok: true, status: 200, json: async () => structuredClone(body) };
      };
    } });
  const { window } = dom, { document } = window;
  window.eval("leafletPromise = Promise.resolve()");
  Object.defineProperty(document, "hidden", { get: () => hidden });
  const settle = async () => { for (let i = 0; i < 6; i++) await new Promise((r) => setTimeout(r, 1)); };
  const $ = (id) => document.getElementById(id);
  const p = { window, document, $, errors, beeps, locks, asked, gps, settle, text: (id) => $(id).textContent, shown: (id) => !$(id).hidden,
    async click(el) { (typeof el === "string" ? $(el) : el).click(); await settle(); },
    async choose(id, value) { $(id).value = value; $(id).dispatchEvent(new window.Event("change")); await settle(); },
    async pass(seconds) {
      for (let i = 0; i < seconds; i++) { clock += 1000; for (const [id, t] of [...timers]) if (t.at <= clock && timers.has(id)) { if (t.every) t.at += t.every; else timers.delete(id); t.f(); } }
      await settle();
    },
    // moves in a straight line, a fix every 5 s
    async go(from, to, seconds) {
      for (let s = 5; s <= seconds; s += 5) {
        const f = s / seconds;
        await p.pass(5);
        window.here = [from[0] + (to[0] - from[0]) * f, from[1] + (to[1] - from[1]) * f];
        gps.forEach((g) => g.ok(window.fix(window.here)));
      }
      await settle();
    },
    async away(seconds) { hidden = true; document.dispatchEvent(new window.Event("visibilitychange")); locks.forEach((l) => (l.released = true)); clock += seconds * 1000; hidden = false; document.dispatchEvent(new window.Event("visibilitychange")); await settle(); },
    async search() {
      window.eval(`routeEnds.from = { name: "My location", lat: ${HOME[0]}, lon: ${HOME[1]}, here: true }; routeEnds.to = { name: "Office", lat: ${WORK[0]}, lon: ${WORK[1]} }; route.planner = "own"; showTab("route"); planRoute()`);
      await settle();
    },
    async follow() { await p.search(); await p.click(document.querySelector(".follow-trip")); },
    storage: () => Object.fromEntries(Object.keys(window.localStorage).map((k) => [k, window.localStorage.getItem(k)])),
    now: () => clock,
  };
  await settle();
  return p;
}
const toStop = (p) => p.go(HOME, at(0), 150);

test("a journey is followed from its result to arrival", async () => {
  const p = await open();
  await p.follow();
  assert.ok(p.shown("trip") && p.$("panel-route").classList.contains("tripping"));
  assert.match(p.text("trip-head"), /^Walk to Stop 0 \(10000\)$/);
  assert.match(p.text("trip-note"), /Your screen stays on.*not sent or stored/);
  await toStop(p);
  assert.match(p.text("trip-head"), /^Wait for bus 14 or 16 or 77$/);
  assert.match(p.text("trip-next"), /Next:/);
  await p.go(at(0), at(1000), 110);
  assert.match(p.text("trip-head"), /^3 stops to go$/);
  assert.match(p.text("trip-detail"), /Get off at Stop 5 \(10005\)\. Next: Stop 3 \(10003\)\./);
  assert.match(p.text("trip-source"), /From your location/);
  assert.equal(p.beeps.length, 0);
  await p.go(at(1000), at(1300), 30);
  assert.match(p.text("trip-head"), /^Get ready: 2 stops to go$/);
  assert.equal(p.beeps.length, 1);
  await p.go(at(1300), at(1700), 40);
  assert.match(p.text("trip-head"), /^Get off at the next stop$/);
  assert.equal(p.$("trip").dataset.alert, "next");
  assert.equal(p.beeps.length, 3);
  await p.go(at(1700), at(2000), 30);
  assert.match(p.text("trip-head"), /^Get off here: Stop 5/);
  assert.match(p.text("trip-then"), /^Then walk 200 m to Office\.$/);
  assert.equal(p.beeps.length, 6);
  await p.go(at(2000), WORK, 160);
  assert.equal(p.text("trip-head"), "You have arrived");
  assert.equal(p.gps.size, 0, "the GPS is let go");
  assert.ok(p.locks.every((l) => l.released));
  assert.equal(p.storage().routeTrip, undefined);
  await p.click("trip-stop");
  assert.ok(!p.shown("trip") && !p.$("panel-route").classList.contains("tripping"));
  assert.match(p.text("route-results"), /Follow this journey/);
  assert.deepEqual(p.errors, []);
});

test("your position is never sent or stored", async () => {
  const p = await open();
  await p.follow();
  const before = p.asked.length;
  await toStop(p);
  await p.go(at(0), at(1000), 110);
  assert.ok(p.asked.slice(before).every((u) => /arrival\?busStopCode=10000$|alerts/.test(u)), p.asked.slice(before).join());
  const state = JSON.stringify(JSON.parse(p.storage().routeTrip).state);
  assert.doesNotMatch(state, /103\.|"lat"|"lon"/);
});

test("Stop ends it at once", async () => {
  const p = await open();
  await p.follow();
  await p.click("trip-stop");
  assert.equal(p.gps.size, 0);
  assert.ok(!p.shown("trip") && p.locks[0].released);
  assert.equal(p.storage().routeTrip, undefined);
});

test("a saved search can be followed", async () => {
  const p = await open();
  await p.search();
  await p.search();
  assert.match(p.text("route-status"), /Saved result/);
  await p.click(p.document.querySelector(".follow-trip"));
  assert.ok(p.shown("trip"));
});

test("a reload mid-ride offers to carry on, and one tap does", async () => {
  const p = await open();
  await p.follow();
  await toStop(p);
  await p.go(at(0), at(900), 100);
  const q = await open({ storage: p.storage(), clock: p.now() + 40000 });
  assert.match(q.text("trip-head"), /Carry on following/);
  assert.match(q.text("trip-detail"), /on your way to Office/);
  assert.equal(q.gps.size, 0, "nothing asks for your location before the tap");
  await q.click("trip-main");
  assert.match(q.text("trip-source"), /Estimate/);
  await q.go(at(1100), at(1700), 60);
  assert.match(q.text("trip-head"), /Get off at the next stop/);
  assert.deepEqual(q.errors, []);
});

test("a saved journey that is too old, damaged or from another version is dropped", async () => {
  const p = await open();
  await p.follow();
  const kept = JSON.parse(p.storage().routeTrip);
  for (const [text, clock] of [["{oops", START], [JSON.stringify({ ...kept, version: 1 }), START], [JSON.stringify(kept), kept.until + 1], [JSON.stringify({ ...kept, state: {} }), START]]) {
    const q = await open({ storage: { routeTrip: text }, clock });
    assert.ok(!q.shown("trip"));
    assert.equal(q.storage().routeTrip, undefined);
    assert.deepEqual(q.errors, []);
  }
});

test("coming back from a locked phone asks for the screen again and says the position is an estimate", async () => {
  const p = await open();
  await p.follow();
  await toStop(p);
  await p.go(at(0), at(500), 60);
  await p.away(60);
  assert.match(p.text("trip-source"), /Estimate from travel times: no usable location for 1 min/);
  assert.equal(p.locks.length, 2);
  assert.equal(p.gps.size, 1);
});

test("where the browser can't keep the screen on, the page says so", async () => {
  const p = await open({ wakeLock: false });
  await p.follow();
  assert.match(p.text("trip-note"), /Keep your screen on yourself/);
});

test("without location, or with it refused, taps and travel times still work", async () => {
  for (const geolocation of [false, true]) {
    const p = await open({ geolocation });
    await p.follow();
    if (geolocation) { p.gps.forEach((g) => g.fail({ code: 1, message: "x" })); await p.settle(); }
    assert.match(p.text("trip-source"), geolocation ? /not allowed to see your location/ : /can't give the page your location/);
    await p.click("trip-main");
    await p.click("trip-main");
    await p.pass(120);
    assert.match(p.text("trip-head"), /^About \d stops? to go$/);
    await p.choose("trip-at", "4");
    assert.match(p.text("trip-head"), /^Get off at the next stop$/);
    assert.deepEqual(p.errors, []);
  }
});

test("choosing the bus you are on changes what is shown", async () => {
  const p = await open();
  await p.follow();
  await p.click("trip-main");
  assert.deepEqual([...p.$("trip-bus").options].map((o) => o.text), ["not sure", "14", "16", "77"]);
  await p.choose("trip-bus", "77");
  await p.click("trip-main");
  await p.go(at(0), at(500), 60);
  assert.match(p.text("trip-detail"), /stops on the way are not known/);
  assert.ok(!p.shown("trip-at-row"));
});

test("on other tabs a bar keeps the next step in sight", async () => {
  const p = await open();
  await p.follow();
  assert.ok(!p.shown("trip-bar"));
  await p.click(p.document.querySelector('nav [data-tab="favorites"]'));
  assert.ok(p.shown("trip-bar"));
  await toStop(p);
  assert.match(p.text("trip-bar"), /Wait for bus 14/);
  await p.click("trip-bar");
  assert.ok(p.shown("trip") && !p.$("panel-route").hidden && !p.shown("trip-bar"));
});

test("off the route, Plan again starts from here to the same place", async () => {
  const p = await open();
  await p.follow();
  await toStop(p);
  await p.go(at(0), at(0, 1200), 120);
  assert.match(p.text("trip-head"), /off this route/);
  assert.ok(p.beeps.length >= 4);
  await p.click("trip-again");
  assert.ok(!p.shown("trip"));
  const url = new URL(p.asked.filter((u) => u.includes("/route?")).at(-1), "https://example.test");
  assert.ok(Math.abs(Number(url.searchParams.get("from").split(",")[0]) - at(0, 1200)[0]) < 1e-6);
  assert.equal(url.searchParams.get("to"), WORK.join());
});

test("following stops by itself in the end", async () => {
  const p = await open();
  await p.follow();
  await p.pass(4201);
  assert.equal(p.text("trip-head"), "Stopped following");
  assert.equal(p.gps.size, 0);
});

test("the beep can be turned off, and stays off", async () => {
  const p = await open();
  await p.follow();
  p.$("trip-sound").checked = false;
  await p.choose("trip-sound", "on");
  await p.click("trip-main");
  await p.click("trip-main");
  await p.choose("trip-at", "4");
  assert.equal(p.beeps.length, 0);
  const q = await open({ storage: p.storage() });
  assert.equal(q.$("trip-sound").checked, false);
});
