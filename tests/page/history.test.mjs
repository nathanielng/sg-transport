// Saved route searches, tested on the real page in jsdom (a simulated browser: no layout, no map).
// Run through pytest (tests/test_page.py), or: node --test tests/page/*.test.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { test } from "node:test";

const { JSDOM, VirtualConsole } = createRequire(process.env.JSDOM_FROM || import.meta.url)("jsdom");
const HTML = readFileSync(new URL("../../bus-index.html", import.meta.url), "utf8");
const HOUR = 3600000;
const KEY = "routeHistory";

const A = { name: "Orchard Stn", lat: 1.30413, lon: 103.8322, code: "09022" };
const B = { name: "Opp Sch", lat: 1.316, lon: 103.93, code: "83139" };
const place = (p) => ({ ...p });
const bus = { mode: "bus", route: "14", also: ["16"], from: place(A), to: place(B), wait: 300, duration: 1500, distance: 9000, stops: 20, path: [[A.lat, A.lon], [B.lat, B.lon]] };
const answer = (duration = 1800) => ({ planner: "own", journeys: [{ duration, walk: 0, transfers: 0, fare: null, legs: [bus] }] });

// Opens the page. storage: localStorage before it loads. route(params, n): the planner's nth answer, or a status number.
async function open({ storage = {}, route = () => answer(), url = "https://example.test/bus/index.html", quota } = {}) {
  const calls = { route: [], arrival: 0 };
  const errors = [];
  const virtualConsole = new VirtualConsole();
  virtualConsole.on("jsdomError", (e) => { if (!/Not implemented/.test(e.message)) errors.push(e); });
  const dom = new JSDOM(HTML, {
    url, runScripts: "dangerously", virtualConsole, ...(quota ? { storageQuota: quota } : {}),
    beforeParse(w) {
      w.matchMedia = () => ({ matches: false });
      for (const [k, v] of Object.entries(storage)) w.localStorage.setItem(k, typeof v === "string" ? v : JSON.stringify(v));
      w.fetch = async (path) => {
        const at = new URL(path, "https://example.test");
        let body = {};
        if (at.pathname === "/api/route") {
          const params = Object.fromEntries(at.searchParams);
          calls.route.push(params);
          body = await route(params, calls.route.length);
        } else if (at.pathname === "/api/arrival") {
          calls.arrival += 1;
          body = { Services: [{ ServiceNo: "14", NextBus: { EstimatedArrival: new Date(Date.now() + calls.arrival * 5 * 60000 + 20000).toISOString() } }] };
        } else if (at.pathname === "/api/alerts") body = { disrupted: false, lines: [], train: [], bus: [] };
        return typeof body === "number" ? { ok: false, status: body } : { ok: true, status: 200, json: async () => structuredClone(body) };
      };
    },
  });
  const { window } = dom;
  const $ = (id) => window.document.getElementById(id);
  const settle = async () => { for (let i = 0; i < 5; i++) await new Promise((r) => setTimeout(r, 2)); };
  const page = {
    window, $, calls, errors, settle,
    text: (id) => $(id).textContent,
    history: () => JSON.parse(window.localStorage.getItem(KEY) || '{"searches":[]}').searches,
    async set(id, value) { $(id).value = value; $(id).dispatchEvent(new window.Event("change")); await settle(); },
    async click(id) { $(id).click(); await settle(); },
    // what choosing both ends in the form does
    async search(from = A, to = B) {
      Object.assign(window, { testEnds: { from, to } });
      window.eval("Object.assign(routeEnds, testEnds); planRoute();");
      await settle();
    },
  };
  await settle();
  return page;
}
const own = (extra = {}) => ({ routeSettings: { planner: "own", mode: "both", walk: "600", transfer: 5, ...extra } });
const saved = (hoursAgo, extra = {}) => ({ at: Date.now() - hoursAgo * HOUR, from: place(A), to: place(B), planner: "own", mode: "both", walk: 600, transfer: 5, walkWidened: null, ...answer(), ...extra });
const history = (...searches) => ({ [KEY]: { version: 2, searches } });

test("a new search asks the planner and is saved, without live arrivals", async () => {
  const p = await open({ storage: own() });
  await p.search();
  assert.equal(p.calls.route.length, 1);
  assert.equal(p.history().length, 1);
  assert.equal(p.history()[0].from.name, "Orchard Stn");
  assert.doesNotMatch(p.window.localStorage.getItem(KEY), /EstimatedArrival|NextBus/);
  assert.doesNotMatch(p.text("route-status"), /Saved result/);
  assert.equal(p.$("route-again").hidden, true);
  assert.match(p.text("route-results"), /Next: 14 5 min/);
  assert.deepEqual(p.errors, []);
});

test("the same search again skips the planner, says it is saved, and asks for arrivals afresh", async () => {
  const p = await open({ storage: own() });
  await p.search();
  await p.search();
  assert.equal(p.calls.route.length, 1);
  assert.match(p.text("route-status"), /Saved result from .+ today\. .*may have changed/);
  assert.equal(p.$("route-again").hidden, false);
  assert.equal(p.calls.arrival, 2);
  assert.match(p.text("route-results"), /Next: 14 10 min/, "the second answer's live time, not the first's");
});

test("saved searches survive a reload", async () => {
  const p = await open({ storage: { ...own(), ...history(saved(1)) } });
  await p.search();
  assert.equal(p.calls.route.length, 0);
  assert.match(p.text("route-results"), /30 min/);
});

test("a saved result from another day shows the date", async () => {
  const p = await open({ storage: { ...own({ keep: "168" }), ...history(saved(50)) } });
  await p.search();
  assert.match(p.text("route-status"), /Saved result from .+ on \w+/);
});

test("saved OneMap journeys never say they leave now", async () => {
  const p = await open({ storage: own({ planner: "onemap" }) });
  await p.search();
  assert.match(p.text("route-status"), /leaving now/);
  await p.search();
  assert.match(p.text("route-status"), /Saved result/);
  assert.doesNotMatch(p.text("route-status"), /leaving now/);
});

test("Search again asks the planner and replaces the saved search", async () => {
  const p = await open({ storage: { ...own(), ...history(saved(1)) }, route: () => answer(3000) });
  await p.search();
  await p.click("route-again");
  assert.equal(p.calls.route.length, 1);
  assert.match(p.text("route-results"), /50 min/);
  assert.doesNotMatch(p.text("route-status"), /Saved result/);
  assert.equal(p.$("route-again").hidden, true);
  assert.equal(p.history().length, 1);
  assert.equal(p.history()[0].journeys[0].duration, 3000);
});

test("when Search again fails, the saved result stays, with the error", async () => {
  const p = await open({ storage: { ...own(), ...history(saved(1)) }, route: () => 502 });
  await p.search();
  await p.click("route-again");
  assert.match(p.text("route-status"), /Could not plan the journey: API error 502\. Saved result from/);
  assert.match(p.text("route-results"), /30 min/);
});

test("other ends, planner or settings are other searches", async () => {
  const p = await open({ storage: own() });
  await p.search();
  await p.search(B, A);
  await p.search(A, { ...B, lat: B.lat + 0.0001 });
  await p.search();
  assert.equal(p.calls.route.length, 3);
  await p.set("route-mode", "bus");
  await p.set("route-walk", "900");
  await p.set("route-transfer", "9");
  assert.equal(p.calls.route.length, 6);
  assert.equal(p.history().length, 6);
  await p.set("route-transfer", "5");
  await p.set("route-walk", "600");
  await p.set("route-mode", "both");
  assert.equal(p.calls.route.length, 6, "going back through the same settings needs no more searches");
});

test("the change cost does not matter to OneMap", async () => {
  const p = await open({ storage: own({ planner: "onemap" }) });
  await p.search();
  await p.set("route-transfer", "9");
  assert.equal(p.calls.route.length, 1);
});

test("My location matches within GPS jitter, but not a place further off or a named place", async () => {
  const me = (dLat) => ({ name: "My location", lat: A.lat + dLat, lon: A.lon, here: true });
  const p = await open({ storage: own() });
  await p.search(me(0));
  await p.search(me(0.0001));             // 11 m
  assert.equal(p.calls.route.length, 1);
  await p.search(me(0.0005));             // 56 m
  assert.equal(p.calls.route.length, 2);
  await p.search(A);
  assert.equal(p.calls.route.length, 3);
});

test("failed and empty searches are not saved", async () => {
  const p = await open({ storage: own(), route: (q, n) => (n === 1 ? 502 : { planner: "own", journeys: [] }) });
  await p.search();
  await p.search();
  await p.search();
  assert.equal(p.calls.route.length, 3);
  assert.equal(p.history().length, 0);
});

test("a search overtaken by another is still saved, but not shown", async () => {
  let release;
  const p = await open({ storage: own(), route: (q, n) => (n === 1 ? new Promise((r) => (release = () => r(answer(3000)))) : answer(1800)) });
  await p.search(A, B);
  await p.search(B, A);
  release();
  await p.settle();
  assert.match(p.text("route-results"), /30 min/);
  assert.equal(p.history().length, 2);
});

test("without a OneMap login the page falls back to our planner, and saves that", async () => {
  const p = await open({ storage: own({ planner: "onemap" }), route: (q) => (q.planner === "onemap" ? 503 : answer()) });
  await p.search();
  assert.deepEqual(p.history().map((s) => s.planner), ["own"]);
  await p.search();
  assert.equal(p.calls.route.length, 2);
});

test("a widened walk is still mentioned on a saved result", async () => {
  const p = await open({ storage: own(), route: () => ({ ...answer(), walkWidened: 1200 }) });
  await p.search();
  await p.search();
  assert.match(p.text("route-status"), /Saved result.*Nothing runs within 600 m, so these allow up to 1\.2 km/);
});

test("searches are kept for 24 hours unless told otherwise, and older ones are deleted on load", async () => {
  const p = await open({ storage: { ...own(), ...history(saved(23), saved(25, { mode: "bus" })) } });
  assert.equal(p.$("route-keep").options.length, 4);
  await p.click("route-history-toggle");
  assert.equal(p.$("route-keep").value, "24");
  assert.deepEqual(p.history().map((s) => s.mode), ["both"]);
  assert.match(p.text("history-note"), /1 saved search in this browser/);
});

test("a shorter time deletes older searches at once, and is remembered", async () => {
  const p = await open({ storage: { ...own(), ...history(saved(1), saved(3, { mode: "bus" })) } });
  await p.set("route-keep", "2");
  assert.equal(p.history().length, 1);
  assert.equal(JSON.parse(p.window.localStorage.getItem("routeSettings")).keep, "2");
  await p.set("route-keep", "0");
  assert.equal(p.window.localStorage.getItem(KEY), null);
  assert.match(p.text("history-note"), /not being saved/);
  await p.search();
  await p.search();
  assert.equal(p.calls.route.length, 2);
  assert.equal(p.window.localStorage.getItem(KEY), null);
});

test("a search that expires while the page is open is not reused", async () => {
  const p = await open({ storage: own({ keep: "2" }) });
  await p.search();
  const later = Date.now() + 2.5 * HOUR;
  p.window.eval(`Date.now = () => ${later}`);
  await p.search();
  assert.equal(p.calls.route.length, 2);
});

test("a search dated in the future (the clock was changed) is not reused", async () => {
  const p = await open({ storage: { ...own(), ...history(saved(-5)) } });
  await p.search();
  assert.equal(p.calls.route.length, 1);
});

test("Clear history deletes the searches but not favorites or settings", async () => {
  const p = await open({ storage: { ...own(), ...history(saved(1)), busStopFavorites: [{ code: "09022", description: "Orchard Stn", lat: 1.3, lon: 103.8 }] } });
  await p.click("route-history-toggle");
  assert.equal(p.$("history-clear").disabled, false);
  await p.click("history-clear");
  assert.equal(p.window.localStorage.getItem(KEY), null);
  assert.match(p.text("history-note"), /History cleared/);
  assert.equal(p.$("history-clear").disabled, true);
  assert.equal(p.$("history-download").disabled, true);
  assert.equal(JSON.parse(p.window.localStorage.getItem("busStopFavorites")).length, 1);
  assert.ok(p.window.localStorage.getItem("routeSettings"));
  await p.search();
  assert.equal(p.calls.route.length, 1);
});

test("Download gives a JSON file of the saved searches", async () => {
  const p = await open({ storage: { ...own(), ...history(saved(1), saved(2, { mode: "bus" })) } });
  const files = [];
  p.window.URL.createObjectURL = (blob) => { files.push({ blob }); return "blob:test"; };
  p.window.URL.revokeObjectURL = () => {};
  p.window.HTMLAnchorElement.prototype.click = function () { files.at(-1).name = this.download; };
  await p.click("route-history-toggle");
  await p.click("history-download");
  assert.equal(files.length, 1);
  assert.match(files[0].name, /^route-searches-\d{4}-\d\d-\d\d\.json$/);
  const text = await new Promise((done) => { const r = new p.window.FileReader(); r.onload = () => done(r.result); r.readAsText(files[0].blob); });
  const { searches } = JSON.parse(text);
  assert.deepEqual(searches.map((s) => s.mode), ["both", "bus"]);
  assert.equal(searches[0].journeys[0].legs[0].route, "14");
  assert.ok(Date.parse(searches[0].searchedAt));
});

for (const [name, value] of [["another version", { version: 0, searches: [saved(1)] }], ["damaged text", "{oops"], ["another shape", [1, 2]], ["damaged entries", { version: 2, searches: [null, { at: Date.now() }] }]]) {
  test(`history from ${name} is dropped`, async () => {
    const p = await open({ storage: { ...own(), [KEY]: value } });
    assert.equal(p.window.localStorage.getItem(KEY), null);
    await p.search();
    assert.equal(p.calls.route.length, 1);
    assert.equal(p.history().length, 1);
    assert.deepEqual(p.errors, []);
  });
}

test("at most 50 searches are kept, newest first", async () => {
  const p = await open({ storage: { ...own(), ...history(...Array.from({ length: 50 }, (_, i) => saved(1, { walk: i }))) } });
  await p.search();
  assert.equal(p.history().length, 50);
  assert.equal(p.history()[0].walk, 600);
  assert.equal(p.history().at(-1).walk, 48);
});

test("when storage is full, old searches make way and favorites are untouched", async () => {
  const favorites = [{ code: "09022", description: "x".repeat(3000), lat: 1.3, lon: 103.8 }];
  const p = await open({ storage: { ...own(), busStopFavorites: favorites }, quota: 5000 });
  for (const walk of ["300", "600", "900", "1200"]) { p.window.eval(`route.walk = "${walk}"`); await p.search(); }
  const kept = p.history();
  assert.ok(kept.length >= 1 && kept.length < 4, `${kept.length} kept`);
  assert.equal(kept[0].walk, 1200);
  assert.deepEqual(JSON.parse(p.window.localStorage.getItem("busStopFavorites")), favorites);
  assert.deepEqual(p.errors, []);
});

test("with storage full to the brim, searching still works and the page says so", async () => {
  const p = await open({ storage: { ...own(), filler: "x".repeat(3000) }, quota: 3300 });
  await p.search();
  assert.match(p.text("route-results"), /30 min/);
  await p.click("route-history-toggle");
  assert.match(p.text("history-note"), /did not let the page store/);
  assert.deepEqual(p.errors, []);
});

test("with storage switched off, searching and changing settings still work", async () => {
  const p = await open({ url: "about:blank" });          // localStorage throws here, as when a browser blocks site data
  assert.throws(() => p.window.localStorage);
  await p.search();
  await p.set("route-mode", "bus");
  assert.equal(p.calls.route.length, 2);
  assert.match(p.text("route-results"), /30 min/);
  await p.click("route-history-toggle");
  assert.match(p.text("history-note"), /No saved searches/);
});

test("History opens and closes its panel", async () => {
  const p = await open();
  assert.equal(p.$("route-history").hidden, true);
  await p.click("route-history-toggle");
  assert.equal(p.$("route-history").hidden, false);
  assert.equal(p.$("route-history-toggle").getAttribute("aria-expanded"), "true");
  await p.click("route-history-toggle");
  assert.equal(p.$("route-history").hidden, true);
});
