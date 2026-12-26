// Finding a bus by its number, and its route with the buses on it, tested on the real page in jsdom.
// Run through pytest (tests/test_page.py), or: node --test tests/page/*.test.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { after, test } from "node:test";

const { JSDOM, VirtualConsole } = createRequire(process.env.JSDOM_FROM || import.meta.url)("jsdom");
const HTML = readFileSync(new URL("../../bus-index.html", import.meta.url), "utf8");
const stop = (i, d) => ({ BusStopCode: `${d}000${i}`, Description: `${d === 1 ? "Out" : "Back"} ${i}`, RoadName: "Road <1>", Latitude: 1.3 + i / 100, Longitude: 103.8 });
const way = (direction) => ({ direction, stops: [0, 1, 2, 3].map((i) => stop(i, direction)) });
const EIGHT = { ServiceNo: "8", Operator: "SBST", Category: "TRUNK", Loop: "", directions: [way(1), way(2)] };
const at = (next, Type = "DD") => ({ Latitude: 1.3 + next / 100 - 0.005, Longitude: 103.8, next, Type, Load: "SEA", Feature: "WAB" });
const LIVE = { buses: [at(1), at(3, "SD")], due: true, unplaced: false, partial: false, age: 0 };
const FOUND = [{ ServiceNo: "8", From: "Out 0", To: "Out 3", Loop: "", BothWays: true, exact: true }, { ServiceNo: "8A", From: "", To: "", Loop: "Out 2", BothWays: false, exact: false }];

function fakeLeaflet(document, markers) {
  const thing = (own = {}) => new Proxy(Object.assign(() => {}, own), { get: (t, k, self) => (k in own ? own[k] : k === "then" ? undefined : () => self) });
  const layer = () => { const el = document.createElement("div"); el.innerHTML = "<div></div>"; return thing({ getElement: () => el }); };
  const marker = (spot, o) => {
    let shown = false;
    markers.push({ spot, html: o.icon && o.icon.html });
    return thing({ isPopupOpen: () => shown, openPopup: () => { shown = true; }, getLatLng: () => ({ lat: spot[0], lng: spot[1] }), getElement: () => document.createElement("div") });
  };
  const map = (id) => thing({ getZoom: () => 12, getCenter: () => ({ lat: 1.3, lng: 103.8 }), getContainer: () => document.getElementById(id) });
  return { map, marker, circle: layer, circleMarker: layer, polyline: layer, tileLayer: layer, layerGroup: layer, divIcon: (o) => o, latLngBounds: () => ({}), latLng: () => ({}) };
}

const windows = [];
after(() => windows.forEach((w) => w.close()));       // their clocks would keep Node running

async function open(answers = {}) {
  const errors = [], asked = [], markers = [], timers = [], virtualConsole = new VirtualConsole();
  virtualConsole.on("jsdomError", (e) => { if (!/Not implemented/.test(e.message)) errors.push(e); });
  const all = { "/search": () => ({ services: FOUND, stops: [] }), "/service": () => EIGHT, "/buses": () => LIVE, "/arrival": () => ({ Services: [] }), "/places": () => ({ places: [] }), "/nearby": () => ({ stops: [] }), "/alerts": () => ({}), ...answers };
  const { window } = new JSDOM(HTML, { url: "https://example.test/bus/index.html", runScripts: "dangerously", pretendToBeVisual: true, virtualConsole, beforeParse(w) {
    w.matchMedia = () => ({ matches: false });
    w.L = fakeLeaflet(w.document, markers);
    w.scrollTo = () => {};
    w.Element.prototype.scrollIntoView = () => {};
    const real = w.setTimeout.bind(w);                     // waits are kept, to run when the test says so
    w.setTimeout = (f, ms) => { if (!(ms >= 1000)) return real(f, 0); timers.push({ f, ms }); return -timers.length; };
    const clear = w.clearTimeout.bind(w);
    w.clearTimeout = (id) => { if (id < 0) timers[-id - 1].off = true; else clear(id); };
    w.fetch = async (path) => {
      asked.push(path.replace("/api", ""));
      const body = await all[path.replace("/api", "").split("?")[0]](new URLSearchParams(path.split("?")[1]));
      return body.status ? { ok: false, status: body.status } : { ok: true, status: 200, json: async () => structuredClone(body) };
    };
  } });
  windows.push(window);
  window.eval("leafletPromise = Promise.resolve()");
  const settle = async () => { for (let i = 0; i < 12; i++) await new Promise((r) => setTimeout(r, 1)); };
  const $ = (id) => window.document.getElementById(id);
  const p = { window, $, errors, asked, markers, settle, timers,
    all: (q) => [...window.document.querySelectorAll(q)],
    async click(q) { window.document.querySelector(q).click(); await settle(); },
    async type(q) { $("search-q").value = q; $("search-q").dispatchEvent(new window.Event("input")); await settle(); },
    waiting: () => timers.filter((t) => t.ms === 30000 && !t.off && !t.done),
    async tick() { const [t] = p.waiting(); t.done = true; t.f(); await settle(); } };
  await settle();
  return p;
}
const open8 = async (answers) => { const p = await open(answers); await p.type("8"); await p.click('[data-no="8"]'); return p; };

test("one digit is searched, one letter is not", async () => {
  const p = await open();
  await p.type("8");
  assert.deepEqual(p.asked.filter((a) => a.startsWith("/search")), ["/search?q=8"]);
  assert.deepEqual(p.all('[data-action="service"]').map((b) => b.textContent.trim()), ["8 Out 0 ⇄ Out 3", "8A Loop at Out 2"]);
  await p.type("a");
  assert.equal(p.asked.filter((a) => a.startsWith("/search")).length, 1);
  assert.equal(p.$("panel-search").hidden, true);
});

test("a number that is a bus does not spend a place search; other words still do", async () => {
  const p = await open({ "/search": (q) => ({ stops: [], services: q.get("q") === "117M" ? [{ ServiceNo: "117M", exact: true }] : [] }) });
  await p.type("117M");
  assert.ok(!p.asked.some((a) => a.startsWith("/places")));
  await p.type("orchard");
  assert.ok(p.asked.includes("/places?q=orchard"));
});

test("a service shows its stops in order, with each bus before its next stop", async () => {
  const p = await open8();
  assert.equal(p.$("panel-bus").hidden, false);
  assert.deepEqual(p.all(".bus-stop .name").map((e) => e.textContent), ["Out 0", "Out 1", "Out 2", "Out 3"]);
  assert.deepEqual(p.all(".bus-here").map((b) => [b.parentElement.dataset.busSlot, b.title]),
    [["1", "Double-decker between Out 0 and Out 1. Show on the map"], ["3", "Single-decker between Out 2 and Out 3. Show on the map"]]);
  assert.equal(p.$("bus-count").textContent, "2 buses on the way now");
  assert.match(p.$("bus-read").textContent, /^From LTA, read at \d/);
  assert.equal(p.markers.filter((m) => m.html && m.html.endsWith("8</span>")).length, 2);
  assert.deepEqual(p.errors, []);
});

test("the other direction has its own stops and buses", async () => {
  const p = await open8();
  await p.click('#bus-ways [data-index="1"]');
  assert.equal(p.all(".bus-stop .name")[0].textContent, "Back 0");
  assert.deepEqual(p.asked.filter((a) => a.startsWith("/buses")), ["/buses?no=8&direction=1", "/buses?no=8&direction=2"]);
  assert.equal(p.$("bus-ways").querySelector('[aria-checked="true"]').textContent, "To Back 3");
});

test("a slow answer for one direction is not shown on the other", async () => {
  let late;
  const p = await open8({ "/buses": (q) => (q.get("direction") === "1" ? new Promise((r) => (late = r)) : { ...LIVE, buses: [] }) });
  await p.click('#bus-ways [data-index="1"]');
  late(LIVE);
  await p.settle();
  assert.equal(p.all(".bus-here").length, 0);
  assert.equal(p.$("bus-count").textContent, "No buses on the way yet");
});

test("it says plainly when there are no positions, and why", async () => {
  const say = async (live) => { const p = await open8({ "/buses": () => ({ ...LIVE, buses: [], ...live }) }); return `${p.$("bus-count").textContent} | ${p.$("bus-read").textContent}`; };
  assert.match(await say({ unplaced: true }), /^No live positions for this bus right now .*Tap a stop for its expected times/);
  assert.match(await say({ due: false }), /^No buses listed for this direction now .*finished for the day/);
  const p = await open8({ "/buses": () => ({ ...LIVE, unplaced: true, partial: true }) });
  assert.match(p.$("bus-read").textContent, /buses may be missing.*without a live position are not shown/);
});

test("it looks again while open, and stops when left", async () => {
  const p = await open8(), looks = () => p.asked.filter((a) => a.startsWith("/buses")).length;
  await p.tick();
  assert.equal(looks(), 2);
  await p.click('[data-action="bus-back"]');
  assert.equal(p.waiting().length, 0);
  assert.equal(p.all('[data-action="service"]').length, 2);          // the results are still there
});

test("it stops looking by itself after five minutes", async () => {
  const p = await open8();
  p.window.eval("bus.until = Date.now() + 1000");
  await p.tick();
  assert.equal(p.waiting().length, 0);
  await p.click("#bus-refresh");
  assert.equal(p.waiting().length, 1);
});

test("a failed refresh keeps the last positions, says so, and old ones turn grey", async () => {
  let down = false;
  const p = await open8({ "/buses": () => (down ? { status: 502 } : LIVE) });
  down = true;
  await p.click("#bus-refresh");
  assert.equal(p.all(".bus-here").length, 2);
  assert.match(p.$("bus-read").textContent, /The last refresh failed/);
  assert.equal(p.$("panel-bus").classList.contains("old"), false);
  p.window.eval("bus.readAt -= 90000; paintAge()");
  assert.equal(p.$("panel-bus").classList.contains("old"), true);
});

test("a stop opens its arrivals, and closes again", async () => {
  const p = await open8();
  await p.click('.bus-stop[data-index="2"]');
  assert.ok(p.asked.includes("/arrival?busStopCode=10002"));
  assert.ok(p.window.document.querySelector('[data-stop-box="2"] .arrivals'));
  await p.click('.bus-stop[data-index="2"]');
  assert.equal(p.window.document.querySelector('[data-stop-box="2"]').innerHTML, "");
});

test("a route that can't be loaded is an answer, not an empty page", async () => {
  assert.equal((await open8({ "/service": () => ({ status: 404 }) })).$("bus-count").textContent, "LTA has no route for bus 8.");
  assert.match((await open8({ "/service": () => ({ status: 502 }) })).$("bus-count").textContent, /Could not load the route/);
});

test("each kind of bus has its own icon, and an unknown kind has none", async () => {
  const p = await open(), icons = (Type) => p.window.eval(`featureIcons({ Type: ${JSON.stringify(Type)} })`);
  const names = ["SD", "DD", "BD"].map((t) => icons(t).match(/<title>(.*?)<\/title>/)[1]);
  assert.deepEqual(names, ["Single-decker", "Double-decker", "Bendy bus"]);
  assert.equal(new Set(["SD", "DD", "BD"].map((t) => icons(t).replace(/<title>.*?<\/title>|aria-label=".*?"/g, ""))).size, 3);
  assert.equal(icons(""), "");
  assert.equal(icons(undefined), "");
});
