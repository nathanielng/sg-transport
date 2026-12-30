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

test("searches are kept until cleared unless told otherwise", async () => {
  const p = await open({ storage: { ...own({ keep: "24" }), ...history(saved(23), saved(24 * 90, { mode: "bus" })) } });     // "24" was the old default, stored unasked
  assert.equal(p.$("route-keep").options.length, 5);
  await p.click("route-history-toggle");
  assert.equal(p.$("route-keep").value, "all");
  assert.equal(p.history().length, 2);
});

test("a kept result more than 24 hours old does not answer a new search, but is there if the planner fails", async () => {
  const p = await open({ storage: { ...own(), ...history(saved(25)) }, route: (q, n) => (n === 1 ? 502 : answer(3000)) });
  await p.search();
  assert.equal(p.calls.route.length, 1);
  assert.match(p.text("route-status"), /API error 502\. Saved result from/);
  await p.search();
  assert.match(p.text("route-results"), /50 min/);
  assert.equal(p.history().length, 1);
});

test("with 24 hours chosen, older searches are deleted on load", async () => {
  const p = await open({ storage: { ...own({ keep: "24", keepChosen: true }), ...history(saved(23), saved(25, { mode: "bus" })) } });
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

for (const [name, value] of [["another version", { version: 0, searches: [saved(1)] }], ["damaged text", "{oops"], ["another shape", [1, 2]], ["damaged entries", { version: 2, searches: [null, { at: Date.now() }, saved(1, { journeys: [{}] })] }]]) {
  test(`history from ${name} is dropped`, async () => {
    const p = await open({ storage: { ...own(), [KEY]: value } });
    assert.equal(p.window.localStorage.getItem(KEY), null);
    await p.search();
    assert.equal(p.calls.route.length, 1);
    assert.equal(p.history().length, 1);
    assert.deepEqual(p.errors, []);
  });
}

test("at most 200 searches are kept, newest first", async () => {
  const p = await open({ storage: { ...own(), ...history(...Array.from({ length: 200 }, (_, i) => saved(1, { walk: i }))) } });
  await p.search();
  assert.equal(p.history().length, 200);
  assert.equal(p.history()[0].walk, 600);
  assert.equal(p.history().at(-1).walk, 198);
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

// ---- the list of past searches
const rows = (p) => [...p.window.document.querySelectorAll("#history-list li")];
const rowText = (row) => row.querySelector(".past").textContent;
const press = async (p, row, which) => { row.querySelector(which).click(); await p.settle(); };

test("History lists past searches with both ends, newest first", async () => {
  const p = await open({ storage: { ...own(), ...history(saved(1), saved(2, { from: place(B), to: place(A), planner: "onemap", mode: "bus", walk: 900, transfer: null })) } });
  await p.click("route-history-toggle");
  assert.equal(rows(p).length, 2);
  assert.match(rowText(rows(p)[0]), /Orchard Stn → Opp Sch.*30 min · Our planner$/);
  assert.match(rowText(rows(p)[1]), /Opp Sch → Orchard Stn.*OneMap · Bus only · Walk up to 900 m$/);
  await p.search(A, { ...B, name: "<b>Shop</b>", lat: 1.35 });
  assert.equal(rows(p).length, 3, "a new search joins the open list");
  assert.match(rowText(rows(p)[0]), /Orchard Stn → <b>Shop<\/b>/);
});

test("tapping a past search shows its saved result and puts its settings in the form, without changing the usual ones", async () => {
  const p = await open({ storage: { ...own({ planner: "onemap" }), ...history(saved(30, { mode: "bus", walk: 900, transfer: 9 })) } });
  await p.click("route-history-toggle");
  await press(p, rows(p)[0], ".past");
  assert.equal(p.calls.route.length, 0);
  assert.match(p.text("route-status"), /Saved result from/);
  assert.match(p.text("route-results"), /30 min/);
  assert.equal(p.$("route-from").value, "Orchard Stn");
  assert.equal(p.$("route-to").value, "Opp Sch");
  assert.deepEqual([p.$("route-mode").value, p.$("route-walk").value, p.$("route-transfer").value], ["bus", "900", "9"]);
  assert.equal(p.window.document.querySelector('[data-planner="own"]').getAttribute("aria-checked"), "true");
  assert.equal(p.$("route-history").hidden, true);
  assert.equal(p.$("route-again").hidden, false);
  assert.equal(JSON.parse(p.window.localStorage.getItem("routeSettings")).planner, "onemap");
  await p.click("route-again");
  assert.deepEqual({ ...p.calls.route[0] }, { from: "1.30413,103.8322", to: "1.316,103.93", planner: "own", mode: "bus", walk: "900", transfer: "9" });
  assert.equal(p.history().length, 1);
});

test("refreshing a past search runs it again with its own settings and updates that entry", async () => {
  const p = await open({ storage: { ...own(), ...history(saved(1), saved(2, { mode: "rail" })) }, route: () => answer(3000) });
  await p.click("route-history-toggle");
  await press(p, rows(p)[1], "[data-refresh]");
  assert.equal(p.calls.route.length, 1);
  assert.equal(p.calls.route[0].mode, "rail");
  assert.match(p.text("route-results"), /50 min/);
  assert.deepEqual(p.history().map((s) => [s.mode, s.journeys[0].duration]), [["rail", 3000], ["both", 1800]]);
});

const ends = (p) => rows(p).map((r) => rowText(r).split(/\d\d:\d\d/)[0]);
test("the x on a past search removes that one only, and can empty the list", async () => {
  const p = await open({ storage: { ...own(), ...history(saved(1), saved(2, { from: place(B), to: place(A) }), saved(3, { mode: "bus" })) } });
  p.window.eval('showTab("route")');       // a button on a hidden tab can't take the focus
  await p.click("route-history-toggle");
  assert.equal(rows(p)[1].querySelector("[data-remove]").getAttribute("aria-label"), "Remove Opp Sch → Orchard Stn");
  await press(p, rows(p)[1], "[data-remove]");
  assert.equal(rows(p).length, 2);
  assert.ok(ends(p).every((text) => text === "Orchard Stn → Opp Sch"));
  assert.deepEqual(p.history().map((s) => s.mode), ["both", "bus"]);
  assert.match(p.text("history-note"), /^Removed Opp Sch → Orchard Stn\. 2 saved searches/);
  assert.equal(p.window.document.activeElement, rows(p)[1].querySelector("[data-remove]"));
  assert.equal(p.calls.route.length, 0, "it neither opens nor refreshes the search");
  assert.equal(p.$("route-results").textContent, "");
  await press(p, rows(p)[0], "[data-remove]");
  await press(p, rows(p)[0], "[data-remove]");
  assert.equal(p.window.localStorage.getItem(KEY), null);
  assert.equal(p.$("history-clear").disabled, true);
  assert.equal(p.window.document.activeElement, p.$("route-history-toggle"));
  await p.search();
  assert.equal(p.calls.route.length, 1, "a removed search is asked afresh");
});

test("the x removes the search it is beside, even after another tab changed the history", async () => {
  const [one, two, three] = [saved(1), saved(2, { mode: "bus" }), saved(3, { mode: "rail" })];
  const p = await open({ storage: { ...own(), ...history(two, three) } });
  await p.click("route-history-toggle");
  p.window.localStorage.setItem(KEY, JSON.stringify(history(one, two, three)[KEY]));
  await press(p, rows(p)[0], "[data-remove]");
  assert.deepEqual(p.history().map((s) => s.mode), ["both", "rail"]);
});

test("a saved result opened while another search runs is not replaced by it", async () => {
  let release;
  const p = await open({ storage: { ...own(), ...history(saved(1)) }, route: () => new Promise((r) => (release = () => r(answer(3000)))) });
  await p.search(B, A);
  await p.click("route-history-toggle");
  await press(p, rows(p)[0], ".past");
  release();
  await p.settle();
  assert.match(p.text("route-results"), /30 min/);
});

test("a search from My location says where that was, and refreshing it starts there", async () => {
  const me = { name: "My location", lat: 1.3512, lon: 103.8485, here: true };      // Bishan
  const p = await open({ storage: { ...own(), ...history(saved(1, { from: me })) } });
  await p.click("route-history-toggle");
  assert.match(rowText(rows(p)[0]), /My location near Bishan/);
  await press(p, rows(p)[0], "[data-refresh]");
  assert.equal(p.calls.route[0].from, "1.3512,103.8485");
  assert.equal(p.history().length, 1);
});

test("paths are stored small, and come back the same", async () => {
  const path = Array.from({ length: 400 }, (_, i) => [Number((1.3 + i * 0.00013).toFixed(5)), Number((103.8 - i * 0.00007).toFixed(5))]);
  const p = await open({ storage: own(), route: () => ({ planner: "own", journeys: [{ ...answer().journeys[0], legs: [{ ...bus, path }] }] }) });
  await p.search();
  assert.ok(JSON.stringify(p.history()[0]).length < JSON.stringify(path).length / 2);
  assert.deepEqual(JSON.parse(p.window.eval("JSON.stringify(unpacked(readHistory()[0]).journeys[0].legs[0].path)")), path);
  await p.search();
  assert.deepEqual(JSON.parse(p.window.eval("JSON.stringify(routeJourneys[0].legs[0].path)")), path);
});

// ---- both planners in one list
const ride = (mode, route, from, to, extra = {}) => ({ mode, route, from: place(from), to: place(to), wait: 0, duration: 1200, distance: 5000, stops: 5, path: [[from.lat, from.lon], [to.lat, to.lon]], ...extra });
const C = { name: "Middle Stn", lat: 1.31, lon: 103.88, code: "NS1" };
const trip = (duration, legs, extra = {}) => ({ duration, walk: 0, transfers: legs.length - 1, fare: null, legs, ...extra });
const both = (extra = {}) => own({ planner: "both", ...extra });
const list = (...journeys) => ({ journeys });
const from = (answers) => (q) => answers[q.planner];
const cards = (p) => [...p.window.document.querySelectorAll("#route-results .journey")].map((c) => ({ time: c.querySelector(".journey-head b").textContent, by: c.querySelector(".by") && c.querySelector(".by").textContent, text: c.textContent }));

test("Both asks the two planners and shows a journey they both found once, the rest by who found them", async () => {
  const p = await open({ storage: both(), route: from({
    onemap: list(trip(1500, [ride("bus", "14", A, B)], { fare: "1.99", startsIn: 300 }), trip(2400, [ride("rail", "NS", A, B)])),
    own: list(trip(1900, [ride("bus", "14", A, B, { also: ["16"], alsoOther: ["16"] })]), trip(2100, [ride("bus", "77", A, B)])),
  }) });
  await p.search();
  assert.deepEqual(p.calls.route.map((q) => q.planner).sort(), ["onemap", "own"]);
  assert.deepEqual(cards(p).map((c) => [c.time, c.by]), [["30 min", "OneMap and our planner"], ["About 35 min", "Our planner"], ["40 min", "OneMap"]]);
  assert.match(cards(p)[0].text, /\$1\.99 · set off after 5 min · our estimate 32 min/);
  assert.match(cards(p)[0].text, /or 16/);
  assert.match(p.text("route-status"), /OneMap goes by timetables and our planner estimates/);
  assert.equal(p.$("route-again").hidden, true);
  assert.equal(p.window.document.querySelector("#route-options [data-own]").hidden, false);
  assert.deepEqual(p.errors, []);
});

test("a combined result is saved, and opens from the list the same as it was", async () => {
  const p = await open({ storage: both(), route: from({ onemap: list(trip(1500, [ride("bus", "14", A, B)])), own: list(trip(1900, [ride("bus", "14", A, B)]), trip(2100, [ride("bus", "77", A, B)])) }) });
  await p.search();
  const before = cards(p).map((c) => [c.time, c.by]);
  await p.search();
  assert.equal(p.calls.route.length, 2);
  await p.click("route-history-toggle");
  assert.match(rowText(rows(p)[0]), /Both planners/);
  await press(p, rows(p)[0], ".past");
  assert.deepEqual(cards(p).map((c) => [c.time, c.by]), before);
  assert.equal(p.calls.route.length, 2);
  await p.click("route-again");
  assert.equal(p.calls.route.length, 4);
  assert.equal(p.history().length, 1);
});

test("a bus that would do as well is the same journey; other stops, buses or changes are not", async () => {
  const far = { ...B, lat: B.lat + 0.01, code: "99999" };
  const p = await open({ storage: both(), route: from({
    onemap: list(trip(1500, [ride("bus", "16", A, B)])),
    own: list(trip(1600, [ride("bus", "14", A, B, { also: ["16"] })]), trip(1700, [ride("bus", "16", A, far)]), trip(1800, [ride("bus", "16", A, C), ride("rail", "NS", C, B)])),
  }) });
  await p.search();
  assert.deepEqual(cards(p).map((c) => c.by), ["OneMap and our planner", "Our planner", "Our planner"]);
});

test("each planner's journeys, and both together, are listed shortest time first whatever a change costs", async () => {
  const change = [ride("bus", "16", A, C), ride("rail", "NS", C, B)];
  const answers = { onemap: list(trip(1900, [ride("rail", "NS", A, B)], { startsIn: 60 }), trip(1500, change, { startsIn: 120 }), trip(1400, [ride("bus", "77", A, B)], { startsIn: 1200 })),
    own: list(trip(2100, [ride("bus", "14", A, B)]), trip(1700, [ride("bus", "88", A, C), ride("bus", "89", C, B)])) };
  for (const [planner, times] of [["onemap", ["27 min", "33 min", "43 min"]], ["own", ["28 min", "35 min"]], ["both", ["27 min", "About 28 min", "33 min", "About 35 min", "43 min"]]]) {
    const p = await open({ storage: own({ planner, transfer: 20 }), route: from(answers) });
    await p.search();
    assert.deepEqual(cards(p).map((c) => c.time), times, planner);
    assert.match(p.text("route-status"), /Shortest time first/);
    if (planner !== "own") assert.match(cards(p).at(-1).text, /set off after 20 min/);
    assert.deepEqual(p.history()[0].journeys.map((j) => j.duration + (j.startsIn || 0)).map((s, i, all) => i === 0 || all[i - 1] <= s), times.map(() => true));
  }
});

test("the quicker planner's answer shows while the other works, and the journey you opened stays open", async () => {
  let release;
  const p = await open({ storage: both(), route: (q) => (q.planner === "own" ? list(trip(1900, [ride("bus", "14", A, B)]), trip(2100, [ride("bus", "77", A, B)]))
    : new Promise((r) => (release = () => r(list(trip(1500, [ride("rail", "NS", A, B)])))))) });
  await p.search();
  assert.match(p.text("route-status"), /Still waiting for OneMap/);
  assert.equal(cards(p).length, 2);
  assert.equal(p.history().length, 0);
  p.window.document.querySelector('[data-journey="1"]').click();
  release();
  await p.settle();
  assert.doesNotMatch(p.text("route-status"), /Still waiting/);
  assert.equal(cards(p).length, 3);
  assert.match(p.window.document.querySelector(".journey.open").textContent, /77/);
  assert.equal(p.history().length, 1);
});

for (const [failed, name, other] of [["onemap", "OneMap did not answer \\(API error 502\\)", "own"], ["own", "Our planner did not answer \\(API error 502\\)", "onemap"]]) {
  test(`when ${failed} fails, the other's journeys show, and the same search asks again`, async () => {
    let down = true;
    const p = await open({ storage: both(), route: (q) => (q.planner === failed && down ? 502 : list(trip(1500, [ride("bus", q.planner === "own" ? "14" : "77", A, B)]))) });
    await p.search();
    assert.match(p.text("route-status"), new RegExp(name));
    assert.deepEqual(cards(p).map((c) => c.by), [other === "own" ? "Our planner" : "OneMap"]);
    assert.equal(p.$("route-again").hidden, false);
    down = false;
    await p.search();
    assert.equal(cards(p).length, 2);
    down = true;
    await p.click("route-again");
    assert.equal(cards(p).length, 1);
    assert.equal(p.history()[0].journeys.length, 2, "half an answer does not replace a whole one");
  });
}

test("Both without a OneMap login shows our planner's journeys, says so, and stays on Both", async () => {
  const p = await open({ storage: both(), route: (q) => (q.planner === "onemap" ? 503 : answer()) });
  await p.search();
  assert.match(p.text("route-status"), /not set up on this server, so these are from our planner only/);
  assert.equal(p.$("route-again").hidden, true);
  await p.search();
  assert.equal(p.calls.route.length, 2, "nothing to ask again");
  assert.equal(p.window.document.querySelector('[data-planner="both"]').getAttribute("aria-checked"), "true");
});

test("Both with neither planner answering shows the error, or the saved result", async () => {
  let down = true;
  const p = await open({ storage: both(), route: () => (down ? 502 : answer()) });
  await p.search();
  assert.match(p.text("route-status"), /Could not plan the journey: API error 502\. OneMap: API error 502/);
  assert.equal(p.history().length, 0);
  down = false;
  await p.search();
  down = true;
  await p.click("route-again");
  assert.match(p.text("route-status"), /Could not plan.*Saved result from/);
  assert.equal(cards(p).length, 1);
});

// ---- where each journey starts
const starts = (p) => [...p.window.document.querySelectorAll("#route-results .journey")].map((c) => { const el = c.querySelector(".boards"); return el && el.textContent; });
const walk = (from, to) => ({ ...ride("walk", "", from, to), stops: 0, distance: 200, duration: 160 });
const HOME = { name: "Home", lat: 1.303, lon: 103.831, code: "" };

test("every journey says the stop or station where you first board, opened or not, walk first or not", async () => {
  const bishan = { name: "BISHAN MRT STATION", lat: 1.351, lon: 103.848, code: "NS17" };
  const p = await open({ storage: own({ planner: "onemap" }), route: () => list(
    trip(1000, [walk(HOME, A), ride("bus", "14", { ...A, name: "ORCHARD STN" }, B)], { transfers: 0 }),
    trip(1100, [ride("bus", "16", { ...B, name: "<i>Sch</i>" }, A)]),
    trip(1200, [walk(HOME, bishan), ride("rail", "NS", bishan, C), ride("bus", "14", A, B)], { transfers: 1 }),
    trip(1300, [ride("bus", "18", { ...A, code: "" }, B)]),
    trip(1400, [walk(HOME, B)], { transfers: 0 })) });
  await p.search(HOME, B);
  const expected = ["Starts at bus stop 09022 Orchard Stn", "Starts at bus stop 83139 <i>Sch</i>", "Starts at Bishan MRT (NS17)", "Starts at bus stop Orchard Stn", null];
  assert.deepEqual(starts(p), expected);
  assert.match(cards(p)[4].text, /Walk all the way/);
  await p.click("route-history-toggle");
  await press(p, rows(p)[0], ".past");
  assert.deepEqual(starts(p), expected);
});

test("searches saved before this, in the planner's own order, open shortest first with their starting stops", async () => {
  const journeys = [trip(2400, [ride("bus", "14", A, B)]), trip(1800, [ride("bus", "16", B, A), ride("rail", "NS", C, B)])];
  const p = await open({ storage: { ...own(), ...history(saved(1, { journeys })) } });
  await p.click("route-history-toggle");
  assert.match(rowText(rows(p)[0]), /30 min/);
  await press(p, rows(p)[0], ".past");
  assert.deepEqual(cards(p).map((c) => c.time), ["30 min", "40 min"]);
  assert.deepEqual(starts(p), ["Starts at bus stop 83139 Opp Sch", "Starts at bus stop 09022 Orchard Stn"]);
});
