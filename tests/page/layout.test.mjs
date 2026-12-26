// How the page arranges itself on narrow and wide screens, tested on the real page in jsdom. jsdom does no layout, so this
// checks what the script decides and that the script and the styles agree; how it looks needs a real browser.
// Run through pytest (tests/test_page.py), or: node --test tests/page/*.test.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { test } from "node:test";

const { JSDOM, VirtualConsole } = createRequire(process.env.JSDOM_FROM || import.meta.url)("jsdom");
const HTML = readFileSync(new URL("../../bus-index.html", import.meta.url), "utf8");
const CSS = HTML.slice(HTML.indexOf("<style>"), HTML.indexOf("</style>"));
const SIDE = HTML.match(/const SIDE = "([^"]+)"/)[1];
const spot = (name, lat, lon) => ({ name, code: "", lat, lon });
const JOURNEY = { duration: 600, walk: 600, transfers: 0, fare: null, legs: [
  { mode: "walk", route: "", from: spot("Start", 1.3, 103.8), to: spot("End", 1.301, 103.8), wait: 0, duration: 600, distance: 600, stops: 0, path: [[1.3, 103.8], [1.301, 103.8]] }] };

// Enough of Leaflet to be called: every layer and map method returns the object itself
function fakeLeaflet(document) {
  const thing = (own = {}) => new Proxy(Object.assign(() => {}, own), { get: (t, k, self) => (k in own ? own[k] : k === "then" ? undefined : () => self) });
  const layer = () => { const el = document.createElement("div"); el.innerHTML = "<div></div>"; return thing({ getElement: () => el }); };
  const map = (id) => thing({ getZoom: () => 12, getCenter: () => ({ lat: 1.3, lng: 103.8 }), getContainer: () => document.getElementById(id) });
  return { map, marker: layer, circle: layer, circleMarker: () => thing({ _point: null }), polyline: layer, tileLayer: layer, layerGroup: layer, divIcon: (o) => o, latLngBounds: () => ({}), latLng: () => ({}) };
}

async function open(wide) {
  const errors = [], changed = [], asked = [], virtualConsole = new VirtualConsole();
  virtualConsole.on("jsdomError", (e) => { if (!/Not implemented/.test(e.message)) errors.push(e); });
  const screen = { matches: wide, addEventListener: (_, f) => changed.push(f) };
  const { window } = new JSDOM(HTML, { url: "https://example.test/bus/index.html", runScripts: "dangerously", virtualConsole,
    beforeParse(w) {
      w.matchMedia = (query) => { asked.push(query); return query === SIDE ? screen : { matches: false }; };
      w.L = fakeLeaflet(w.document);
      w.fetch = async (path) => ({ ok: true, status: 200, json: async () => (path.includes("/route?") ? { journeys: [structuredClone(JOURNEY)] } : { stops: [] }) });
    } });
  window.eval("leafletPromise = Promise.resolve()");
  const settle = async () => { for (let i = 0; i < 6; i++) await new Promise((r) => setTimeout(r, 1)); };
  const $ = (id) => window.document.getElementById(id);
  await settle();
  return { window, $, errors, asked, settle, body: window.document.body,
    async tab(name) { window.document.querySelector(`nav [data-tab="${name}"]`).click(); await settle(); },
    async turn(matches) { screen.matches = matches; changed.forEach((f) => f({ matches })); await settle(); },
    async search() { window.eval('routeEnds.from = { name: "A", lat: 1.3, lon: 103.8 }; routeEnds.to = { name: "B", lat: 1.301, lon: 103.8 }; route.planner = "own"; planRoute()'); await settle(); } };
}

test("the script and the styles change layout at the same width", async () => {
  assert.ok(CSS.includes(`@media ${SIDE} {`), "SIDE in the script and the @media line in the styles differ");
  assert.ok((await open(true)).asked.includes(SIDE));
});

test("a wide screen shows a map beside the empty route form; a narrow one does not", async () => {
  const wide = await open(true), narrow = await open(false);
  for (const p of [wide, narrow]) await p.tab("route");
  assert.equal(wide.$("route-map-wrap").hidden, false);
  assert.equal(narrow.$("route-map-wrap").hidden, true);
  assert.deepEqual([...wide.errors, ...narrow.errors], []);
});

test("turning the phone brings the empty map and takes it away", async () => {
  const p = await open(false);
  await p.tab("route");
  await p.turn(true);
  assert.equal(p.$("route-map-wrap").hidden, false);
  await p.turn(false);
  assert.equal(p.$("route-map-wrap").hidden, true);
  assert.deepEqual(p.errors, []);
});

test("turning the phone keeps a journey's map", async () => {
  const p = await open(true);
  await p.tab("route");
  await p.search();
  await p.turn(false);
  assert.equal(p.$("route-map-wrap").hidden, false);
});

test("the Map button of the open journey scrolls to its map", async () => {
  const p = await open(false);
  await p.tab("route");
  await p.search();
  const seen = [];
  p.window.Element.prototype.scrollIntoView = function () { seen.push(this.id); };
  p.window.document.querySelector(".journey.open .show-map").click();
  assert.deepEqual(seen, ["route-map-wrap"]);
  assert.equal(p.$("trip").hidden, true);
});

test("only the Map and MRT tabs are one screen tall", async () => {
  const p = await open(false);
  for (const [name, fill] of [["map", true], ["mrt", true], ["route", false], ["favorites", false], ["nearby", false]]) {
    await p.tab(name);
    assert.equal(p.body.classList.contains("fill"), fill, name);
  }
  // searching from the map leaves the one-screen layout: its results are a list that scrolls
  await p.tab("map");
  p.$("search-q").value = "orchard";
  p.$("search-q").dispatchEvent(new p.window.Event("input"));
  assert.equal(p.body.classList.contains("fill"), false);
});
