// The location buttons on the maps, tested on the real page in jsdom with a stand-in for Leaflet that records what it is told.
// Run through pytest (tests/test_page.py), or: node --test tests/page/*.test.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { test } from "node:test";

const { JSDOM, VirtualConsole } = createRequire(process.env.JSDOM_FROM || import.meta.url)("jsdom");
const HTML = readFileSync(new URL("../../bus-index.html", import.meta.url), "utf8");
const HOME = [1.3, 103.8];
const north = (metres) => [HOME[0] + metres / 111195, HOME[1]];
const PIXELS_PER_DEGREE = 100000;             // about 1 pixel a metre

// Just enough of Leaflet: a map with a centre, zoom and events, and layers that remember their position.
function fakeLeaflet(document) {
  const latLng = (a, lng) => (Array.isArray(a) ? { lat: a[0], lng: a[1] } : typeof a === "object" ? a : { lat: a, lng });
  const evented = (o = {}) => {
    const handlers = {};
    return Object.assign(o, {
      on(names, f) { names.split(" ").forEach((n) => (handlers[n] ||= []).push(f)); return o; },
      fire(name) { (handlers[name] || []).forEach((f) => f({})); return o; },
    });
  };
  const layer = (at, options = {}) => {
    const element = document.createElement("div");
    if (options.icon) element.innerHTML = options.icon.html;
    let box = null;
    const l = evented({ at: at && latLng(at), radius: options.radius, options });
    for (const name of ["addTo", "remove", "bindTooltip", "setStyle", "clearLayers", "setIcon"]) l[name] = () => l;
    return Object.assign(l, {
      setLatLng(p) { l.at = latLng(p); return l; }, setRadius(r) { l.radius = r; return l; }, getElement: () => element,
      bindPopup(b) { box = b; return l; }, popup: () => box, getPopup: () => ({ update() {} }), isPopupOpen: () => false,
    });
  };
  const maps = {};
  const L = {
    maps, latLng, divIcon: (o) => o, marker: layer, circle: layer, circleMarker: layer, polyline: layer, tileLayer: () => layer(), layerGroup: () => layer(),
    latLngBounds: (points) => ({ points: points.map((p) => latLng(p)), extend(p) { this.points.push(latLng(p)); },
      getCenter() { const mid = (k) => (Math.min(...this.points.map((p) => p[k])) + Math.max(...this.points.map((p) => p[k]))) / 2; return { lat: mid("lat"), lng: mid("lng") }; } }),
    map(id) {
      let centre = null, zoom = 0;
      const m = maps[id] = evented({
        moves: 0,
        setView(at, z = zoom) { m.fire("movestart"); centre = latLng(at); zoom = z; m.moves++; m.fire("moveend"); return m; },
        fitBounds: (b) => m.setView(b.getCenter(), 13), getCenter: () => centre, getZoom: () => zoom, getSize: () => ({ x: 300, y: 400 }),
        latLngToContainerPoint: (p) => { const q = latLng(p); return { x: 150 + (q.lng - centre.lng) * PIXELS_PER_DEGREE, y: 200 - (q.lat - centre.lat) * PIXELS_PER_DEGREE }; },
        getContainer: () => document.getElementById(id), invalidateSize: () => m, removeLayer: () => m, closePopup: () => m,
        drag(at) { m.fire("movestart").fire("dragstart"); centre = latLng(at); m.fire("moveend"); },
      });
      return m;
    },
  };
  return L;
}

// Opens the page with a pretend GPS. at: where getCurrentPosition says you are, or { code } to refuse; null = never answers.
async function open({ at = HOME, accuracy = 10, geolocation = true, tab = "map", secure = true } = {}) {
  const errors = [], calls = { nearby: [], all: 0 }, timers = new Map();
  let clock = Date.parse("2026-12-24T04:00:00Z"), nextId = 1;
  const gps = { at, accuracy, watches: new Map(), asked: 0, options: null };
  const fix = (p, acc = gps.accuracy) => ({ coords: { latitude: p[0], longitude: p[1], accuracy: acc } });
  const virtualConsole = new VirtualConsole();
  virtualConsole.on("jsdomError", (e) => { if (!/Not implemented/.test(e.message)) errors.push(e); });
  const dom = new JSDOM(HTML, {
    url: "https://example.test/bus/index.html", runScripts: "dangerously", virtualConsole,
    beforeParse(w) {
      w.matchMedia = () => ({ matches: false });
      w.isSecureContext = secure;
      w.Date.now = () => clock;
      // the page's timers run only when the test moves the clock
      const add = (f, ms, every) => { timers.set(nextId, { f, at: clock + (ms || 0), every }); return nextId++; };
      w.setTimeout = (f, ms) => add(f, ms, 0);
      w.setInterval = (f, ms) => add(f, ms, ms);
      w.clearTimeout = w.clearInterval = (id) => timers.delete(id);
      if (geolocation) Object.defineProperty(w.navigator, "geolocation", { value: {
        getCurrentPosition(ok, fail) { gps.asked++; if (gps.at) queueMicrotask(() => (gps.at.code ? fail(gps.at) : ok(fix(gps.at)))); },
        watchPosition(ok, fail, options) { gps.options = options; gps.watches.set(nextId, { ok, fail }); return nextId++; },
        clearWatch: (id) => gps.watches.delete(id),
      } });
      w.L = fakeLeaflet(w.document);
      w.fetch = async (path) => {
        calls.all++;
        const to = new URL(path, "https://example.test");
        let body = {};
        if (to.pathname === "/api/nearby") {
          const lat = Number(to.searchParams.get("lat")), lon = Number(to.searchParams.get("lon"));
          calls.nearby.push([lat, lon]);
          body = { stops: [["10001", 0.0009], ["10002", -0.0018]].map(([c, d]) => ({ BusStopCode: c, Description: `Stop ${c}`, RoadName: "Road", Latitude: lat + d, Longitude: lon, Distance: 1 })) };
        }
        return { ok: true, status: 200, json: async () => structuredClone(body) };
      };
    },
  });
  const { window } = dom, { document } = window;
  window.eval("leafletPromise = Promise.resolve()");
  const settle = async () => { for (let i = 0; i < 5; i++) await new Promise((r) => setTimeout(r, 1)); };
  let hidden = false;
  Object.defineProperty(document, "hidden", { get: () => hidden });
  const page = {
    window, document, gps, calls, errors, settle, L: window.L,
    $: (id) => document.getElementById(id),
    button: (which, id = "map") => document.getElementById(id).parentElement.querySelector(`[data-locate="${which}"]`),
    note: (id = "map") => document.getElementById(id).parentElement.querySelector(".locate-note").textContent,
    async click(el) { el.click(); await settle(); },
    async tab(name) { document.querySelector(`nav [data-tab="${name}"]`).click(); await settle(); },
    async pass(seconds) {
      for (let i = 0; i < seconds; i++) {
        clock += 1000;
        for (const [id, t] of [...timers]) if (t.at <= clock && timers.has(id)) { if (t.every) t.at += t.every; else timers.delete(id); t.f(); }
      }
      await settle();
    },
    async sleep(seconds) { hidden = true; document.dispatchEvent(new window.Event("visibilitychange")); clock += seconds * 1000; hidden = false; document.dispatchEvent(new window.Event("visibilitychange")); await settle(); },
    async move(p, acc) { gps.watches.forEach((w) => w.ok(fix(p, acc))); await settle(); },
    async lose(code) { gps.watches.forEach((w) => w.fail({ code, message: "x" })); await settle(); },
    me: (id = "map") => window.eval("views")[id].me,
    circle: (id = "map") => window.eval("views")[id].circle,
    following: () => window.eval("!!following"),
  };
  await settle();
  if (tab) await page.tab(tab);
  return page;
}
const near = (point, [lat, lng]) => assert.ok(Math.abs(point.lat - lat) < 1e-6 && Math.abs(point.lng - lng) < 1e-6, `${JSON.stringify(point)} is not ${lat},${lng}`);
const showJourney = (p) => p.window.eval(`routeEnds.from = { name: "A", lat: 1.31, lon: 103.81 }; routeEnds.to = { name: "B", lat: 1.32, lon: 103.82 };
  showJourneys({ journeys: [{ duration: 600, walk: 0, transfers: 0, legs: [{ mode: "walk", from: { lat: 1.31, lon: 103.81 }, to: { lat: 1.32, lon: 103.82 }, duration: 600, distance: 700 }] }] })`);

test("each of the three maps has both buttons and your dot", async () => {
  const p = await open();
  await p.tab("mrt");
  await p.tab("route");
  showJourney(p);
  await p.settle();
  for (const id of ["map", "mrt-map", "route-map"]) {
    assert.equal(p.button("refresh", id).getAttribute("aria-label"), "Refresh my location");
    assert.equal(p.button("follow", id).getAttribute("aria-label"), "Follow my location for 5 minutes");
    near(p.me(id).at, HOME);
  }
  assert.deepEqual(p.errors, []);
});

test("Refresh asks for a new position, moves the dot and centres the map", async () => {
  const p = await open();
  p.gps.at = north(50);
  await p.click(p.button("refresh"));
  near(p.me().at, north(50));
  near(p.L.maps.map.getCenter(), north(50));
  assert.equal(p.L.maps.map.getZoom(), 16);
  assert.equal(p.circle().radius, 10);
  assert.equal(p.note(), "");
  assert.equal(p.calls.nearby.length, 1, "still near where the stops were fetched");
  assert.equal(p.button("refresh").getAttribute("aria-busy"), "false");
});

test("Refresh after moving 100 m or more fetches the stops around you, and keeps the map on you", async () => {
  const p = await open();
  p.gps.at = north(400);
  await p.click(p.button("refresh"));
  assert.equal(p.calls.nearby.length, 2);
  near(p.L.maps.map.getCenter(), north(400));
  assert.equal(p.$("search-area").hidden, true);
  assert.equal(p.window.eval("nearbyStops.length"), 2);
});

test("Refresh returns from Search this area to the stops around you", async () => {
  const p = await open();
  p.L.maps.map.drag(north(3000));
  assert.equal(p.$("search-area").hidden, false);
  await p.click(p.$("search-area"));
  assert.match(p.$("map-status").textContent, /nearest the map centre/);
  await p.click(p.button("refresh"));
  assert.match(p.$("map-status").textContent, /2 stops within 500 m/);
  near(p.L.maps.map.getCenter(), HOME);
});

test("Refresh on the other maps fetches no stops", async () => {
  const p = await open({ tab: "mrt" });
  await p.click(p.button("refresh", "mrt-map"));
  near(p.L.maps["mrt-map"].getCenter(), HOME);
  assert.equal(p.L.maps["mrt-map"].getZoom(), 14);
  assert.equal(p.calls.nearby.length, 0);
});

for (const [what, at, text] of [["refused", { code: 1 }, /not allowed to see your location/], ["no signal", { code: 2 }, /can't be found just now/], ["a timeout", { code: 3 }, /can't be found just now/]]) {
  test(`Refresh with ${what} says so and leaves the map alone`, async () => {
    const p = await open();
    const { moves } = p.L.maps.map;
    p.gps.at = at;
    await p.click(p.button("refresh"));
    assert.match(p.note(), text);
    assert.equal(p.L.maps.map.moves, moves);
    near(p.me().at, HOME);
    p.gps.at = HOME;
    await p.click(p.button("refresh"));
    assert.equal(p.note(), "", "the next try clears it");
  });
}

test("without https, or without geolocation, the buttons say why", async () => {
  const plain = await open({ at: { code: 1 }, secure: false });
  await plain.click(plain.button("refresh"));
  assert.match(plain.note(), /https/);
  const none = await open({ geolocation: false });
  await none.click(none.button("refresh"));
  assert.match(none.note(), /not supported/);
  await none.click(none.button("follow"));
  assert.match(none.note(), /not supported/);
  assert.deepEqual(none.errors, []);
});

test("a phone that never answers does not leave Refresh or Follow hanging", async () => {
  const p = await open();
  p.gps.at = null;
  await p.click(p.button("refresh"));
  assert.equal(p.button("refresh").getAttribute("aria-busy"), "true");
  await p.pass(16);
  assert.match(p.note(), /Still waiting/);
  assert.equal(p.button("refresh").getAttribute("aria-busy"), "false");
  await p.click(p.button("follow"));
  assert.match(p.note(), /Getting your location/);
  await p.pass(16);
  assert.match(p.note(), /Still waiting/);
  await p.move(HOME);
  assert.match(p.note(), /Following you/);
});

test("a vague position is drawn as a wide circle, with a warning", async () => {
  const p = await open();
  p.gps.accuracy = 2500;
  await p.click(p.button("refresh"));
  assert.equal(p.circle().radius, 2500);
  assert.match(p.note(), /accurate to about 2\.5 km/);
  p.gps.accuracy = 10;
  await p.click(p.button("follow"));
  await p.move(HOME, 2500);
  assert.match(p.note(), /accurate to about/);
  await p.move(HOME, 10);
  assert.equal(p.note(), "");
});

test("Follow moves the dot and the map, counts down, and stops by itself after 5 minutes", async () => {
  const p = await open();
  await p.click(p.button("follow"));
  assert.equal(p.button("follow").getAttribute("aria-pressed"), "true");
  assert.equal(p.button("follow").getAttribute("aria-label"), "Stop following my location");
  assert.equal(p.gps.options.enableHighAccuracy, true);
  await p.move(north(60));
  near(p.me().at, north(60));
  near(p.L.maps.map.getCenter(), north(60));
  await p.pass(90);
  assert.equal(p.button("follow").textContent, "3:30");
  await p.pass(209);
  assert.equal(p.gps.watches.size, 1);
  await p.pass(1);
  assert.equal(p.gps.watches.size, 0, "the GPS is let go");
  assert.equal(p.button("follow").textContent, "Follow");
  assert.match(p.note(), /Stopped following after 5 minutes/);
  assert.deepEqual(p.errors, []);
});

test("Follow stops when tapped again", async () => {
  const p = await open();
  await p.click(p.button("follow"));
  await p.click(p.button("follow"));
  assert.equal(p.gps.watches.size, 0);
  assert.equal(p.button("follow").getAttribute("aria-pressed"), "false");
  assert.equal(p.note(), "");
});

test("following asks the server for nothing, and small wobbles do not move the map", async () => {
  const p = await open();
  await p.click(p.button("follow"));
  await p.move(HOME);
  const { all } = p.calls, { moves } = p.L.maps.map;
  for (let i = 0; i < 20; i++) await p.move(north(i % 2 ? 10 : 0));
  assert.equal(p.L.maps.map.moves, moves);
  for (let i = 1; i <= 10; i++) await p.move(north(i * 50));
  assert.equal(p.calls.all, all);
  assert.equal(p.L.maps.map.moves, moves + 10);
  assert.equal(p.$("search-area").hidden, false, "far from the fetched stops, a new search is offered");
});

test("dragging the map leaves it there while the dot goes on, until Refresh", async () => {
  const p = await open();
  await p.click(p.button("follow"));
  await p.move(HOME);
  p.L.maps.map.drag(north(1000));
  assert.match(p.note(), /Tap Refresh to bring the map back/);
  await p.move(north(100));
  near(p.L.maps.map.getCenter(), north(1000));
  near(p.me().at, north(100));
  assert.equal(p.following(), true);
  p.gps.at = north(100);
  await p.click(p.button("refresh"));
  near(p.L.maps.map.getCenter(), north(100));
  await p.move(north(200));
  near(p.L.maps.map.getCenter(), north(200));
});

test("the map does not move under a finger or an open popup", async () => {
  const p = await open();
  await p.click(p.button("follow"));
  await p.move(HOME);
  const m = p.L.maps.map;
  m.fire("zoomstart");
  await p.move(north(30));
  near(m.getCenter(), HOME);
  m.fire("moveend").fire("popupopen");
  await p.move(north(200));
  near(m.getCenter(), HOME);
  near(p.me().at, north(200));
  m.fire("popupclose");
  await p.move(north(210));
  near(m.getCenter(), north(210));
});

test("losing the signal greys the dot and keeps trying", async () => {
  const p = await open();
  await p.click(p.button("follow"));
  await p.move(HOME);
  await p.lose(3);
  assert.match(p.note(), /can't be found just now.*grey dot/);
  assert.equal(p.me().getElement().firstChild.classList.contains("stale"), true);
  assert.equal(p.following(), true);
  await p.move(north(50));
  assert.equal(p.note(), "");
  assert.equal(p.me().getElement().firstChild.classList.contains("stale"), false);
});

test("a refusal ends following", async () => {
  const p = await open();
  await p.click(p.button("follow"));
  await p.lose(1);
  assert.equal(p.following(), false);
  assert.equal(p.gps.watches.size, 0);
  assert.match(p.note(), /not allowed/);
  assert.equal(p.button("follow").textContent, "Follow");
});

test("following pauses while the phone is locked, and resumes only if there is time left", async () => {
  const p = await open();
  await p.click(p.button("follow"));
  await p.sleep(120);
  assert.equal(p.gps.watches.size, 1, "one watch, not two");
  assert.equal(p.button("follow").textContent, "3:00");
  await p.sleep(200);
  assert.equal(p.gps.watches.size, 0);
  assert.match(p.note(), /Stopped following/);
  await p.sleep(5);
  assert.equal(p.gps.watches.size, 0);
});

test("leaving the map stops following: another tab, or a search", async () => {
  const p = await open();
  await p.click(p.button("follow"));
  await p.tab("favorites");
  assert.equal(p.gps.watches.size, 0);
  await p.tab("map");
  await p.click(p.button("follow"));
  await p.tab("map");
  assert.equal(p.gps.watches.size, 1, "tapping Map on the map does not");
  p.$("search-q").value = "orchard";
  p.$("search-q").dispatchEvent(new p.window.Event("input"));
  assert.equal(p.gps.watches.size, 0);
});

test("following the route map stops when its journey goes", async () => {
  const p = await open({ tab: "route" });
  showJourney(p);
  await p.settle();
  await p.click(p.button("follow", "route-map"));
  await p.move(HOME);
  near(p.L.maps["route-map"].getCenter(), HOME);
  p.window.eval("showJourneys({ journeys: [] })");
  assert.equal(p.gps.watches.size, 0);
  assert.equal(p.$("route-map-wrap").hidden, true);
});

test("lists and distances use where you are now", async () => {
  const p = await open();
  assert.match(p.$("results").textContent, /Stop 10001.*100 m.*Stop 10002.*200 m/s);
  await p.click(p.button("follow"));
  await p.move(north(-200));
  await p.tab("nearby");
  assert.match(p.$("results").textContent, /Stop 10002.*0 m.*Stop 10001.*300 m/s);
  assert.equal(p.calls.nearby.length, 1);
});

test("Route here starts from where you are now, not from an earlier My location", async () => {
  const p = await open();
  p.window.eval(`routeTo({ name: "B", lat: 1.32, lon: 103.82 })`);
  await p.tab("map");
  p.gps.at = north(300);
  await p.click(p.button("refresh"));
  p.window.eval(`routeTo({ name: "B", lat: 1.32, lon: 103.82 })`);
  near({ lat: p.window.eval("routeEnds.from.lat"), lng: p.window.eval("routeEnds.from.lon") }, north(300));
  p.window.eval(`routeEnds.from = { name: "A", lat: 1.31, lon: 103.81 }; routeTo({ name: "B", lat: 1.32, lon: 103.82 })`);
  assert.equal(p.window.eval("routeEnds.from.name"), "A", "a chosen start stays");
});

test("watchLocation can run without a limit, for other parts of the page", async () => {
  const p = await open({ tab: null });
  p.window.eval(`log = []; w = watchLocation({ onFix: (l) => log.push(l.lat), onTick: (ms) => log.push(ms), onEnd: (r) => log.push(r) })`);
  await p.pass(1000);
  assert.equal(p.gps.watches.size, 1);
  await p.move(HOME);
  p.window.eval("w.stop(); w.stop()");
  assert.deepEqual([...p.window.eval("log")].slice(-2), [HOME[0], "stopped"]);
  assert.equal(p.window.eval("log")[0], null);
  assert.equal(p.gps.watches.size, 0);
});
