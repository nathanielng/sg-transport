// Answers the pages' /api/... requests inside the browser, for the public copy on GitHub Pages, which has no server.
// The pages stay as they are: this file comes first and stands in for fetch() on those addresses only.
//   from files made in advance (data/, by data.py):  stops, bus services, first and last buses, our planner's journeys
//   from OneMap, with the visitor's own login:       places, OneMap's journeys, driving times
//   not at all:  live arrivals, bus positions, crowd levels and alerts, as LTA takes no requests from other sites' pages
// The answers are those of app.py's lambda_handler; tests/test_public_site.py compares the two.
//
// The visitor's OneMap token is held in the `token` variable below and nowhere else: not in localStorage, sessionStorage,
// cookies, the address or the console. Closing or reloading the page forgets it.
(() => {
  const ONEMAP = "https://www.onemap.gov.sg/api/";
  const { round, period, numbers } = globalThis.sgPlanner;
  const realFetch = globalThis.fetch.bind(globalThis);
  const fail = (status, error) => Object.assign(new Error(error), { status });
  const asked = {};

  // ---- files made in advance, each read once
  function file(name) {
    asked[name] = asked[name] || realFetch(`data/${name}.json`).then((r) => {
      if (!r.ok) throw fail(502, `no ${name}`);
      return r.json();
    }).catch((e) => { delete asked[name]; throw e.status ? e : fail(502, `no ${name}`); });
    return asked[name];
  }
  let built = null;
  async function bus() {
    const data = await file("network");
    if (!built || built.data !== data) {
      const stops = data.stops.map(([BusStopCode, Description, RoadName, Latitude, Longitude]) => ({ BusStopCode, RoadName, Description, Latitude, Longitude }));
      built = { data, stops, byCode: new Map(stops.map((s) => [s.BusStopCode, s])), net: null };
    }
    return built;
  }
  const planner = (b) => (b.net = b.net || globalThis.sgPlanner.network(b.data));

  // ---- bus stops and services
  function distance(a, b, c, d) {
    const r = Math.PI / 180, h = Math.sin((c - a) * r / 2) ** 2 + Math.cos(a * r) * Math.cos(c * r) * Math.sin((d - b) * r / 2) ** 2;
    return 6371 * 2 * Math.atan2(Math.sqrt(h), Math.sqrt(1 - h));
  }
  async function nearby(q) {
    const lat = parseFloat(q.get("lat")), lon = parseFloat(q.get("lon")), radius = Math.max(0.1, Math.min(parseFloat(q.get("radius") || 0.5) || 0.5, 5));
    if (Number.isNaN(lat) || Number.isNaN(lon)) throw fail(400, "lat and lon are required numbers");
    return { stops: (await bus()).stops.map((s) => [s, distance(lat, lon, s.Latitude, s.Longitude)]).filter(([, d]) => d <= radius)
      .map(([s, d]) => ({ ...s, Distance: round(d * 1000) })).sort((x, y) => x.Distance - y.Distance) };
  }
  const norm = (t) => t.toLowerCase().replace(/[^\p{L}\p{N} ]/gu, "");
  const inOrder = (a, b) => { let i = 0; for (const c of b) if (c === a[i]) i++; return i >= a.length; };
  const compare = (a, b) => { const i = a.findIndex((x, k) => x !== b[k]); return i < 0 ? 0 : a[i] < b[i] ? -1 : 1; };
  function findStops({ stops, data }, q) {
    const tokens = norm(q).split(/\s+/).filter(Boolean), found = [];
    for (const s of stops) {
      const text = norm(`${s.Description} ${s.RoadName} ${s.BusStopCode}`), words = text.split(/\s+/).filter(Boolean);
      const full = [text, ...words.filter((w) => Object.hasOwn(data.abbr, w)).map((w) => data.abbr[w])].join(" ");
      let exact = 0, typed = 0;
      const fits = tokens.every((t) => {
        if (full.includes(t)) { exact++; if (text.includes(t)) typed++; return true; }
        return t.length >= 3 && words.some((w) => w[0] === t[0] && (inOrder(t, w) || (w.length > 3 && inOrder(w, t))));
      });
      if (fits) found.push([-exact, -typed, s.RoadName, s.Description, s]);
    }
    return found.sort((a, b) => compare(a.slice(0, 4), b.slice(0, 4))).slice(0, 30).map((f) => f[4]);
  }
  const serviceKey = (no) => no.replace(/\s/g, "").toUpperCase();
  const serviceOrder = (no) => { const [, a, n, b] = /^(\D*)(\d*)([^]*)$/.exec(no); return [a.toUpperCase(), Number(n || 0), b.toUpperCase()]; };
  function findServices({ data, byCode }, q) {
    const typed = /^(?:(?:bus|svc|service)\s*)?([a-z]{0,3}\d{1,3}\s?[a-z]{0,2})$/i.exec(q.trim());
    if (!typed) return [];
    const key = serviceKey(typed[1]), found = new Map();
    for (const s of data.services) {
      const no = serviceKey(s[0]);
      if (!no.startsWith(key)) continue;
      const rank = no === key ? 0 : /\d/.test(no[key.length]) ? 2 : 1, at = JSON.stringify([rank, ...serviceOrder(s[0])]);
      if (found.has(at)) found.get(at).push(s); else found.set(at, [s]);
    }
    const name = (code) => (byCode.get(code) || {}).Description || "";
    return [...found].map(([at, rows]) => [JSON.parse(at), rows]).sort((a, b) => compare(a[0], b[0])).slice(0, 8).map(([[rank], rows]) => {
      const s = rows.reduce((x, y) => (y[1] < x[1] ? y : x));
      return { ServiceNo: s[0], From: name(s[8]), To: name(s[9]), Loop: s[10], BothWays: rows.length > 1, exact: rank === 0 };
    });
  }
  async function search(q) {
    const text = (q.get("q") || "").trim().slice(0, 40);
    if (text.length < 2 && !/^\d+$/.test(text)) throw fail(400, "q must be at least 2 characters, or a bus service number");
    const b = await bus();
    return { services: findServices(b, text), stops: text.length > 1 ? findStops(b, text) : [] };
  }
  async function stop(q) {
    const s = (await bus()).byCode.get(q.get("code"));
    if (!s) throw fail(404, "bus stop not found");
    return s;
  }
  async function service(q) {
    const key = serviceKey((q.get("no") || "").slice(0, 10)), { data, stops } = await bus();
    const ways = data.patterns.filter((p) => serviceKey(p[0]) === key).sort((a, b) => a[1] - b[1]);
    if (!ways.length) throw fail(404, "bus service not found");
    const about = data.services.filter((s) => serviceKey(s[0]) === key).sort((a, b) => a[1] - b[1])[0] || [];
    return { ServiceNo: ways[0][0], Operator: about[6] || "", Category: about[7] || "", Loop: about[10] || "",
      directions: ways.map(([, direction, nodes]) => ({ direction, stops: nodes.map((n) => stops[n]) })) };
  }
  async function firstLast(q) {
    return { services: ((await file("firstlast")).stops[q.get("code")] || []).map((s) => [...s]) };
  }

  // ---- OneMap, with the visitor's own login
  let token = { value: "", until: 0 };
  let ended = "";                            // why a login stopped working, to say so
  const changed = () => globalThis.dispatchEvent(new Event("onemap-login"));
  function forget(why = "") { token = { value: "", until: 0 }; ended = why; changed(); }
  const signedIn = () => {
    if (token.value && Date.now() > token.until) forget("Your OneMap login has run out. Sign in again to carry on.");
    return !!token.value;
  };
  async function ask(path, options = {}, seconds = 12) {
    const timer = new AbortController(), stopAt = setTimeout(() => timer.abort(), seconds * 1000);
    try {
      return await realFetch(ONEMAP + path, { credentials: "omit", referrerPolicy: "no-referrer", cache: "no-store", signal: timer.signal, ...options });
    } catch (e) {                            // the browser doesn't say why: no network, a time-out, or OneMap refusing this site
      throw fail(502, "OneMap could not be reached");
    } finally { clearTimeout(stopAt); }
  }
  async function onemap(path, query) {
    if (!signedIn()) throw fail(503, "needs a OneMap login");
    const used = token.value, answer = await ask(`${path}?${new URLSearchParams(query)}`, { headers: { Authorization: used } });
    if (answer.status === 401 || answer.status === 403) {
      if (token.value === used) forget("OneMap no longer accepts this login. Sign in again to carry on.");
      throw fail(503, "needs a OneMap login");
    }
    if (!answer.ok) throw fail(answer.status === 429 ? 429 : 502, "OneMap error");
    try { return await answer.json(); } catch (e) { throw fail(502, "OneMap error"); }
  }
  // Swaps the email and password for a token that OneMap gives for three days. The password is not kept.
  async function signIn(email, password) {
    const answer = await ask("auth/post/getToken", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email, password }) });
    if (answer.status === 429) throw new Error("OneMap is busy. Wait a minute and try again.");
    if (answer.status >= 500) throw new Error("OneMap has a problem at the moment. Try again later.");
    const found = await answer.json().catch(() => ({}));
    if (!answer.ok || !found.access_token) throw new Error("OneMap didn't accept that email and password.");
    token = { value: found.access_token, until: Number(found.expiry_timestamp) * 1000 || Date.now() + 3 * 86400000 };
    ended = "";
    changed();
  }
  async function useToken(text) {
    const value = text.trim().replace(/^bearer\s+/i, "").replace(/^"|"$/g, "");
    let until = Date.now() + 3 * 86400000;
    if (!/^[\w-]+\.[\w-]+\.[\w-]+$/.test(value)) throw new Error("That doesn't look like a OneMap token, which is one long line in three parts with dots between.");
    try { until = JSON.parse(atob(value.split(".")[1].replace(/-/g, "+").replace(/_/g, "/"))).exp * 1000 || until; } catch (e) { /* OneMap will say */ }
    if (until < Date.now()) throw new Error("That token has run out. They last three days, so get a new one.");
    const answer = await ask("common/elastic/search?searchVal=018956&returnGeom=N&getAddrDetails=N", { headers: { Authorization: value } });
    if (answer.status === 401 || answer.status === 403) throw new Error("OneMap didn't accept that token.");
    if (!answer.ok) throw new Error("OneMap has a problem at the moment. Try again later.");
    token = { value, until };
    ended = "";
    changed();
  }

  // Without a login, the school finder can still start from a station or a bus stop. (The bus page finds those by itself.)
  async function placesWeKnow(text) {
    const wanted = norm(text).replace(/\bbt\b/g, "bukit").replace(/\s+/g, " ").trim(), found = new Map();
    const b = /school-finder/.test(globalThis.location.pathname) && !/^\d{6}$/.test(text) && wanted ? await bus().catch(() => null) : null;
    if (b) for (const [, name, Latitude, Longitude] of b.data.stations) if (norm(name).includes(wanted) && !found.has(name)) found.set(name, { Name: name, Address: "Station", Latitude, Longitude });
    const stops = b ? findStops(b, text).map((s) => ({ Name: s.Description, Address: `Bus stop ${s.BusStopCode}, ${s.RoadName}`, Latitude: s.Latitude, Longitude: s.Longitude })) : [];
    const all = [...[...found.values()].sort((x, y) => norm(x.Name).indexOf(wanted) - norm(y.Name).indexOf(wanted)), ...stops].slice(0, 5);
    if (!all.length) throw fail(503, "needs a OneMap login");
    return { places: all };
  }
  async function places(q) {
    const text = (q.get("q") || "").trim().slice(0, 80);
    if (text.length < 3) throw fail(400, "q must be at least 3 characters");
    if (!signedIn()) return placesWeKnow(text);
    const found = (await onemap("common/elastic/search", { searchVal: text, returnGeom: "Y", getAddrDetails: "Y", pageNum: 1 })).results || [];
    const seen = new Set(), out = [];
    for (const p of found) {
      const lat = parseFloat(p.LATITUDE), lon = parseFloat(p.LONGITUDE), spot = `${lat.toFixed(3)},${lon.toFixed(3)}`;
      if (Number.isNaN(lat) || Number.isNaN(lon) || seen.has(spot)) continue;
      seen.add(spot);
      out.push({ Name: p.SEARCHVAL || p.ADDRESS || text, Address: p.ADDRESS || "", Latitude: lat, Longitude: lon });
    }
    return { places: out.slice(0, 3) };
  }

  const inSingapore = (at) => new Date(at + 8 * 3600000);        // read it with the getUTC... functions
  const two = (n) => String(n).padStart(2, "0");
  const minutesOfDay = (at) => inSingapore(at).getUTCHours() * 60 + inSingapore(at).getUTCMinutes();
  function lineKey(code) {
    const line = (code || "").trim().toUpperCase().replace(/\d+[A-Z]?$/, "");
    return { CG: "EW", CE: "CC", SE: "SK", SW: "SK", STC: "SK", PE: "PG", PW: "PG", PTC: "PG" }[line] || line;
  }
  function decodePath(text) {
    const out = [], at = [0, 0];
    for (let i = 0; i < text.length;) {
      for (const which of [0, 1]) {
        let shift = 0, value = 0, b;
        do { b = text.charCodeAt(i++) - 63; value |= (b & 0x1f) << shift; shift += 5; } while (b >= 0x20);
        at[which] += value & 1 ? ~(value >> 1) : value >> 1;
      }
      out.push([at[0] / 1e5, at[1] / 1e5]);
    }
    return out;
  }
  async function onemapRoute(a, b, mode, walk, when) {
    const now = when || Date.now(), d = inSingapore(now);
    const found = await onemap("public/routingsvc/route", { start: a.join(), end: b.join(), routeType: "pt", mode: { both: "TRANSIT", bus: "BUS", rail: "RAIL" }[mode],
      date: `${two(d.getUTCMonth() + 1)}-${two(d.getUTCDate())}-${d.getUTCFullYear()}`, time: [d.getUTCHours(), d.getUTCMinutes(), d.getUTCSeconds()].map(two).join(":"),
      maxWalkDistance: walk, numItineraries: 3 });
    return { planner: "onemap", journeys: ((found.plan || {}).itineraries || []).map((it) => {
      let lastEnd = null;
      const legs = (it.legs || []).map((leg) => {
        const kind = { WALK: "walk", BUS: "bus" }[leg.mode] || "rail", route = String(leg.routeShortName || leg.route || ""), via = leg.intermediateStops || [];
        const place = (p) => {
          const code = String(p.stopCode || "");
          return { name: p.name || "", lat: p.lat ?? null, lon: p.lon ?? null, code: kind === "bus" && !/^\d{5}$/.test(code) ? "" : code };
        };
        const wait = leg.startTime && lastEnd && kind !== "walk" ? Math.max(0, round((leg.startTime - lastEnd) / 1000)) : 0;
        lastEnd = leg.endTime || lastEnd;
        return { mode: kind, route: kind === "rail" ? lineKey(route) : route, from: place(leg.from || {}), to: place(leg.to || {}), wait,
          duration: round(leg.duration || 0), distance: round(leg.distance || 0), stops: kind === "walk" ? 0 : via.length + 1,
          path: decodePath((leg.legGeometry || {}).points || ""), ...(kind === "walk" ? {} : { via: via.map(place) }) };
      });
      const begins = it.startTime || ((it.legs || [])[0] || {}).startTime;
      return { duration: round(it.duration || 0), walk: round(it.walkDistance || 0), transfers: it.transfers || Math.max(0, legs.filter((l) => l.mode !== "walk").length - 1),
        fare: it.fare || null, legs, startsIn: begins ? Math.max(0, round((begins - now) / 1000)) : 0 };
    }) };
  }
  async function drive(a, b) {
    const found = await onemap("public/routingsvc/route", { start: a.join(), end: b.join(), routeType: "drive" }), total = found.route_summary || {};
    return found.status || !total.total_time ? null : { duration: round(total.total_time), distance: round(total.total_distance || 0), legs: [] };
  }

  // ---- journeys
  function point(text) {
    const at = (text || "").split(",").map(Number);
    if (at.length !== 2 || !(at[0] > 1.1 && at[0] < 1.5 && at[1] > 103.5 && at[1] < 104.2)) throw fail(400, "from and to must be lat,lon in Singapore");
    return at;
  }
  const between = (text, other, low, high) => { const n = text === null ? other : Number(text); if (Number.isNaN(n)) throw fail(400, "walk and transfer must be numbers"); return Math.max(low, Math.min(n, high)); };
  const own = async (a, b, mode, walk, transfer, at) => globalThis.sgPlanner.ownRoute(planner(await bus()), a, b, mode, walk, transfer, minutesOfDay(at));
  async function route(q) {
    const a = point(q.get("from")), b = point(q.get("to")), walk = between(q.get("walk"), 600, 100, 1500), transfer = between(q.get("transfer"), 5, 0, 30), mode = q.get("mode") || "both";
    if (!["both", "bus", "rail"].includes(mode)) throw fail(400, "mode must be one of both, bus, rail");
    return q.get("planner") === "onemap" ? onemapRoute(a, b, mode, walk) : own(a, b, mode, walk, transfer, Date.now());
  }
  async function commute(a, b, by, walk, when) {
    const { journeys } = by === "onemap" ? await onemapRoute(a, b, "both", walk, when) : await own(a, b, "both", walk, 5, when);
    if (!journeys.length) return null;
    const total = (j) => j.duration + (j.startsIn || 0), best = journeys.reduce((x, y) => (total(y) < total(x) ? y : x)), end = (p) => ({ name: p.name, code: p.code });
    return { duration: total(best), walk: best.walk, transfers: best.transfers, legs: best.legs.map((l) => ({ mode: l.mode, route: l.route, also: l.also || [],
      from: end(l.from), to: end(l.to), duration: l.duration, distance: l.distance, stops: l.stops })) };
  }
  async function commutes(q) {
    const from = point(q.get("from")), to = (q.get("to") || "").split(";").map(point), walk = between(q.get("walk"), 900, 100, 1500);
    const by = q.get("by") || "transit", who = q.get("planner") || "onemap", leave = q.get("leave");
    if (by === "transit" && !/^\d{4}-\d\d-\d\dT\d\d:\d\d$/.test(leave || "")) throw fail(400, "leave must be a time like 2027-01-06T06:45");
    if (who === "onemap" && !signedIn()) throw fail(503, "needs a OneMap login");
    const when = by === "drive" ? null : Date.parse(`${leave}:00+08:00`), out = [], problems = [];
    let next = 0;
    await Promise.all(Array.from({ length: who === "onemap" ? 6 : 1 }, async () => {        // six at a time, as app.py does
      while (next < to.length) {
        const i = next++;
        try { out[i] = by === "drive" ? await drive(from, to[i]) : await commute(from, to[i], who, walk, when); } catch (e) { problems.push(e); out[i] = { failed: true }; }
      }
    }));
    if (problems.length === to.length) throw problems[0];
    return { planner: who, by, leave: when ? leave : null, commutes: out };
  }

  // ---- in place of live arrivals: how often each bus runs at this time of day
  const esc = (t) => String(t).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  async function arrivals(code) {
    const why = '<button type="button" class="public-link" data-public-keys>Why no live times?</button>';
    try {
      const { data, byCode } = await bus(), at = data.stops.findIndex((s) => s[0] === code);
      if (!byCode.has(code)) return `This stop is not in the list from LTA. ${why}`;
      const column = period(minutesOfDay(Date.now())), gaps = new Map(data.services.map((s) => [`${s[0]}|${s[1]}`, s.slice(2, 6).map(numbers)])), rows = new Map();
      for (const [no, direction, nodes] of data.patterns) {
        const last = nodes.length - 1;
        if (!nodes.some((n, i) => n === at && i < last)) continue;              // buses that end here are no use to anyone waiting
        const gap = gaps.get(`${no}|${direction}`) || [[], [], [], []], now = gap[column];
        const text = now.length ? `every ${now[0]}${now[1] > now[0] ? `–${now[1]}` : ""} min` : gap.some((g) => g.length) ? "not at this time" : "";
        if (!rows.get(no)) rows.set(no, text);
      }
      if (!rows.size) return `No buses start from or pass this stop. ${why}`;
      const sorted = [...rows].sort((a, b) => a[0].localeCompare(b[0], undefined, { numeric: true }));
      return `<div class="public-often">${sorted.map(([no, text]) => `<span><b>${esc(no)}</b> ${text}</span>`).join("")}</div><div class="etas-note">How often each bus usually comes at this time of day, from LTA's list. These are not live times. ${why}</div>`;
    } catch (e) { return `The bus lists didn't load. Check your connection and try again. ${why}`; }
  }

  // ---- standing in for fetch()
  const noLive = async () => { throw fail(503, "LTA takes no requests from this site"); };
  const ANSWERS = { nearby, search, stop, service, firstlast: firstLast, places, route, commutes, arrival: noLive, buses: noLive, crowd: noLive, alerts: noLive };
  async function answer(path) {
    const url = new URL(path, "https://public.invalid"), found = ANSWERS[url.pathname.slice(5)];
    let status = 200, body;
    try {
      if (!found) throw fail(404, "not found");
      body = await found(url.searchParams);
    } catch (e) {
      if (!e.status) console.error("api", url.pathname, e);         // a fault of ours. Never the query, which can hold an address
      status = e.status || 500;
      body = { error: e.status ? e.message : "internal error" };
    }
    return { ok: status === 200, status, json: async () => structuredClone(body) };
  }
  globalThis.fetch = (what, options) => (typeof what === "string" && what.startsWith("/api/") ? answer(what) : realFetch(what, options));
  globalThis.publicSite = Object.freeze({ arrivals, signIn, useToken, signOut: () => forget(), signedIn, ended: () => ended });
})();
