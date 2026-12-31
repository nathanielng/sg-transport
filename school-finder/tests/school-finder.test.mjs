// The school finder: reading imported figures on their own, and the real page in jsdom. All schools and figures are made up.
// Run through pytest (tests/test_page.py), or: node --test school-finder/tests/*.test.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { test } from "node:test";

const { JSDOM, VirtualConsole } = createRequire(process.env.JSDOM_FROM || import.meta.url)("jsdom");
const HTML = readFileSync(new URL("../school-finder.html", import.meta.url), "utf8");
const code = HTML.slice(HTML.indexOf("// <figures>"), HTML.indexOf("// </figures>"));
const { readFigures, mergeFigures, schoolKey, FIGURES_PROMPT } = new Function(`${code}; return { readFigures, mergeFigures, schoolKey, FIGURES_PROMPT };`)();

const filterCode = HTML.slice(HTML.indexOf("// <filters>"), HTML.indexOf("// </filters>"));
const { passes, choices, readChoice, groupSubjects } = new Function(`${filterCode}; return { passes, choices, readChoice, groupSubjects };`)();

const psle = (school, low, high, more = {}) => ({ school, scale: "PSLE", year: 2026, group: "PG3", low, high, ...more });
const read = (figures) => readFigures(JSON.stringify({ figures }), 2026);

test("the prompt's own example can be imported, wrapped the way an AI wraps it", () => {
  const example = FIGURES_PROMPT.slice(FIGURES_PROMPT.indexOf("{\n"), FIGURES_PROMPT.lastIndexOf("}") + 1);
  assert.equal(readFigures("Here you are:\n```json\n" + example + "\n```\nAnything else?", 2026).length, 4);
});

test("anything wrong stops the import and says where", () => {
  const cases = [["", /nothing to import/], ["{oops", /not valid JSON/], ["{}", /no "figures" list/], ['{"figures": []}', /empty/]];
  for (const [text, why] of cases) assert.throws(() => readFigures(text, 2026), why);
  const good = psle("Good School", 8, 10);
  for (const [entry, why] of [[psle("Bad School", 12, 10), /Entry 2 \(Bad School\): low is more than high/], [psle("B", 1, 10), /not possible for PSLE/], [psle("B", "8", 10), /whole numbers/],
    [{ ...good, scale: "L1R9" }, /scale must be one of/], [{ ...good, scale: "constructor" }, /scale must be/], [{ ...good, year: 26 }, /year/], [{ ...good, group: "" }, /group/], [{ ...good, school: "" }, /no school name/],
    [null, /not an object/], [{ school: "P", scale: "P1", year: 2025, group: "2C", places: 60 }, /places and applicants/]]) {
    assert.throws(() => read([good, entry]), why);
  }
});

test("a figure for the same school, year and group is replaced, however the name is written", () => {
  assert.equal(schoolKey("St. Example's School (Secondary)"), schoolKey("SAINT EXAMPLE'S SCHOOL"));
  assert.equal(schoolKey("NYP"), schoolKey("Nanyang Polytechnic"));
  const out = mergeFigures(read([psle("St. Example's School", 8, 10)]), read([psle("ST EXAMPLE'S SCHOOL", 9, 11), psle("St Example's School", 9, 12, { affiliated: true })]));
  assert.deepEqual(out.map((f) => f.high), [11, 12]);
});

function fakeLeaflet() {
  const thing = () => new Proxy(() => {}, { get: (t, k, self) => (k === "then" ? undefined : () => self) });
  return { map: thing, marker: thing, tileLayer: thing, layerGroup: thing, divIcon: (o) => o, latLngBounds: () => ({}) };
}
const school = (name, levels, km, more = {}) => ({ name, levels, address: "1 Example Street", postal: "100001", lat: 1.3 + km / 111, lon: 103.8, ...more });
const SCHOOLS = [
  school("Near Primary School", ["primary"], 0.99, { url: "https://near.example", phone: "61112222", ccas: { Arts: ["Choir"], Clubs: ["Robotics", "Art and Crafts: Visual Arts"] }, subjects: [0, 1], nature: "Co-ed", alp: [["Languages", "Example Stories"]] }), school("Far Primary School", ["primary"], 1.6, { ccas: { Arts: ["Choir"] }, subjects: [0], nature: "Girls", tags: ["SAP"], url: "javascript:alert(1)" }),
  school("Both Levels School", ["primary", "secondary"], 2.5, { ccasBy: { primary: { Sports: ["Netball"] }, secondary: { Sports: ["Hockey"] } }, subjects: [0, 2, 3], nature: "Co-ed", llp: [["Music", "For the older ones", "secondary"]] }), school("Example Secondary School", ["secondary"], 3), school("<b>Example</b> Junior College", ["jc"], 4), school("Singapore Polytechnic", ["polytechnic"], 5)];

const SUBJECTS = ["Art", "Chinese Language", "Computing", "History", "Physics", "Retail Operations"];
async function open({ list = 200, schools = SCHOOLS, commutes, storage = {}, url = "https://example.test/bus/school-finder.html" } = {}) {
  const errors = [], calls = [], virtualConsole = new VirtualConsole();
  virtualConsole.on("jsdomError", (e) => { if (!/Not implemented/.test(e.message)) errors.push(e); });
  const trip = (to) => ({ duration: Math.round((1.4 - parseFloat(to)) * 60000), walk: 200, transfers: 0, legs: [{ mode: "bus", route: "14", also: [], from: { name: "Opp A", code: "10009" }, to: { name: "B", code: "10010" }, duration: 600, distance: 900, stops: 3 }] });
  const { window } = new JSDOM(HTML, { url, runScripts: "dangerously", virtualConsole, beforeParse(w) {
    Object.entries(storage).forEach(([k, v]) => w.localStorage.setItem(k, v));
    w.L = fakeLeaflet();
    w.HTMLElement.prototype.scrollIntoView = () => {};
    w.fetch = async (path) => {
      calls.push(path);
      const q = new URLSearchParams(path.split("?")[1]);
      const reply = (status, body) => ({ ok: status < 400, status, json: async () => body });
      if (path === "schools.json") return reply(list, { fetched: "2026-12-31", subjects: SUBJECTS, schools });
      if (path.startsWith("/api/places")) return reply(200, { places: [{ Name: "Home <1>", Address: "Somewhere", Latitude: 1.3, Longitude: 103.8 }] });
      if (commutes) return commutes(q, reply);
      return reply(200, { planner: q.get("planner"), leave: q.get("leave"), commutes: q.get("to").split(";").map(trip) });
    };
  } });
  window.eval("leaflet = Promise.resolve()");
  const settle = async () => { for (let i = 0; i < 12; i++) await new Promise((r) => setTimeout(r, 1)); };
  const $ = (id) => window.document.getElementById(id);
  await settle();
  const page = { window, $, errors, calls, settle, all: (css) => [...window.document.querySelectorAll(css)],
    asked: () => calls.filter((c) => c.includes("/commutes")),
    names: (level) => [...window.document.querySelectorAll(`[data-section="${level}"] .name`)].map((e) => e.textContent),
    async find(text = "123456") { $("q").value = text; $("find").dispatchEvent(new window.Event("submit", { cancelable: true })); await settle(); },
    async type(t) { const r = window.document.querySelector(`[name=type][value=${t}]`); r.checked = true; r.dispatchEvent(new window.Event("change", { bubbles: true })); await settle(); },
    async sort(by) { $("sort").value = by; $("sort").dispatchEvent(new window.Event("change")); await settle(); },
    async load(figures) { $("figures-text").value = JSON.stringify({ figures }); $("figures-import").click(); await settle(); } };
  return page;
}

test("a search shows one school type, asks once for it, and sorts by travel time", async () => {
  const p = await open();
  await p.find();
  assert.equal(p.asked().length, 1);
  assert.deepEqual(p.all("[data-section]").map((e) => e.dataset.section), ["primary"]);
  assert.deepEqual(p.names("primary"), ["Both Levels School", "Far Primary School", "Near Primary School"], "the made-up times are shorter further away");
  await p.sort("far");
  assert.deepEqual(p.names("primary"), ["Near Primary School", "Far Primary School", "Both Levels School"]);
  await p.type("tertiary");
  assert.deepEqual(p.all("[data-section]").map((e) => e.dataset.section), ["jc", "polytechnic"]);
  assert.equal(p.asked().length, 3, "one more for each of JC and polytechnic");
  assert.equal(p.names("jc")[0], "<b>Example</b> Junior College", "names are shown as text");
  assert.match(p.$("status").textContent, /Schools near Home <1>\. Travel times are by bus and train, leaving/);
  const q = new URLSearchParams(p.asked()[0].split("?")[1]);
  assert.match(q.get("leave"), /^\d{4}-\d\d-\d\dT06:45$/);
  assert.equal(new Date(q.get("leave")).getDay(), 3);
  await p.find();
  assert.equal(p.asked().length, 3, "the same search uses the times it has");
  assert.deepEqual(p.errors, []);
});

test("tertiary can be JCs or polytechnics alone, and the choice is remembered", async () => {
  const p = await open();
  assert.equal(p.$("levels").hidden, true, "no such choice for the other types");
  await p.find();
  await p.type("tertiary");
  p.window.document.querySelector("[data-toggle=jc]").click();
  assert.deepEqual(p.all("[data-section]").map((e) => e.dataset.section), ["polytechnic"]);
  p.window.document.querySelector("[data-toggle=polytechnic]").click();
  assert.equal(p.all("[data-section]").length, 1, "one stays on");
  const again = await open({ storage: { schoolSettings: p.window.localStorage.getItem("schoolSettings") } });
  await again.find();
  assert.deepEqual(again.all("[data-section]").map((e) => e.dataset.section), ["polytechnic"]);
  assert.equal(again.window.document.querySelector("[name=type]:checked").value, "tertiary");
});

test("no 1 km or 2 km verdict is given, and primary schools link to the official check", async () => {
  const p = await open();
  await p.find();
  const text = p.$("lists").textContent;
  assert.match(text, /not the home-school distance that MOE uses/);
  assert.doesNotMatch(text, /within [12] ?km|[12] ?km band/i);
  p.all('[data-section="primary"] .top')[0].click();
  assert.ok(p.all('.more a[href="https://www.onemap.gov.sg/school"]').length);
});

test("an open school shows its details, and only web links become links", async () => {
  const p = await open();
  await p.find();
  await p.sort("far");
  const tap = (i) => p.all('[data-section="primary"] .top')[i].click();
  tap(0);
  const more = p.window.document.querySelector(".more");
  assert.equal(more.querySelector("a").href, "https://near.example/");
  assert.match(more.textContent, /Bus 14 from Opp A \(10009\)/);
  assert.match(more.textContent, /Choir/);
  tap(1);
  assert.equal(p.all(".more").length, 1);
  assert.equal(p.all('a[href^="javascript"]').length, 0);
});

test("figures are imported, sorted by, kept, exported and cleared, and never sent", async () => {
  const p = await open();
  await p.find();
  const before = p.calls.length;
  await p.load([psle("BOTH LEVELS SCHOOL", 6, 9), psle("Example Secondary School", 5, 7), psle("Nowhere School", 5, 7)]);
  assert.match(p.$("figures-note").textContent, /Imported 3 figures[\s\S]*Not in the school list, so not shown: Nowhere School/);
  await p.type("secondary");
  await p.sort("figure");
  assert.deepEqual(p.names("secondary"), ["Example Secondary School", "Both Levels School"]);
  assert.match(p.$("lists").textContent, /PSLE 5 to 7 · PG3, 2026/);
  assert.equal(p.calls.length, before + 1, "only the secondary travel times were asked for");
  const kept = p.window.localStorage.getItem("schoolFigures");
  const again = await open({ storage: { schoolFigures: kept } });
  assert.match(again.$("figures-count").textContent, /3 figures, 2 schools/);
  p.$("figures-clear").click();
  assert.ok(p.window.localStorage.getItem("schoolFigures"), "the first tap only asks");
  p.$("figures-clear").click();
  assert.equal(p.window.localStorage.getItem("schoolFigures"), null);
});

test("a bad import changes nothing, and damaged storage does not stop the page", async () => {
  const p = await open({ storage: { schoolFigures: '{"figures": [{"school": 1}]}', schoolTimes: "{oops", schoolSettings: "[]" } });
  await p.load([psle("Example Secondary School", 5, 7)]);
  await p.load([psle("Example Secondary School", 5, 7), psle("Example Secondary School", 9, 7)]);
  assert.ok(p.$("figures-note").classList.contains("bad"));
  assert.match(p.$("figures-count").textContent, /1 figures, 1 school/);
  assert.deepEqual(p.errors, []);
});

test("a polytechnic's cut-offs are found by course", async () => {
  const p = await open();
  await p.find();
  await p.load([{ school: "SP", scale: "ELR2B2-C", year: 2026, group: "Diploma in Examples", low: 5, high: 15 }]);
  await p.type("tertiary");
  const box = p.window.document.querySelector("[data-course]");
  box.value = "exam";
  box.dispatchEvent(new p.window.Event("input", { bubbles: true }));
  assert.match(p.all('[data-section="polytechnic"] .figure')[0].textContent, /ELR2B2-C 5 to 15 · Diploma in Examples, 2026/);
});

test("without OneMap our own estimates are used and marked; a failure can be tried again", async () => {
  const p = await open({ commutes: (q, reply) => (q.get("planner") === "onemap" ? reply(503, {}) : reply(200, { planner: "own", commutes: q.get("to").split(";").map(() => ({ duration: 600, walk: 0, transfers: 0, legs: [] })) })) });
  await p.find();
  assert.equal(p.all(".time")[0].textContent, "~10 min");
  let fail = true;
  const r = await open({ commutes: (q, reply) => (fail ? reply(502, {}) : reply(200, { planner: "onemap", commutes: q.get("to").split(";").map((_, i) => (i ? null : { duration: 600, walk: 0, transfers: 0, legs: [] })) })) });
  await r.find();
  assert.equal(r.asked().length, 1, "a failed request is not repeated by itself");
  assert.equal(r.names("primary").length, 3, "the schools are still listed");
  fail = false;
  r.all("[data-retry]")[0].click();
  await r.settle();
  assert.equal(r.all("[data-retry]").length, 0);
  assert.deepEqual(r.all('[data-section="primary"] .time').map((e) => e.textContent), ["10 min", "no route", "no route"]);
});

test("show more asks only about the schools it adds", async () => {
  const many = Array.from({ length: 20 }, (_, i) => school(`Example ${i} Primary School`, ["primary"], 1 + i / 10));
  const p = await open({ schools: many });
  await p.find();
  assert.equal(p.names("primary").length, 8);
  p.all("[data-more]")[0].click();
  await p.settle();
  assert.equal(p.names("primary").length, 16);
  assert.deepEqual(p.asked().map((c) => new URLSearchParams(c.split("?")[1]).get("to").split(";").length), [8, 8]);
});

test("until AWS has made the school list, the page says to come back", async () => {
  for (const list of [403, 404]) assert.match((await open({ list })).$("status").textContent, /isn't ready yet/);
  assert.match((await open({ list: 500 })).$("status").textContent, /didn't load \(error 500\)/);
});

test("driving asks for driving times, keeps them apart from bus and train, and is remembered", async () => {
  const drive = (q, reply) => reply(200, { planner: "onemap", commutes: q.get("to").split(";").map((_, i) => (q.get("by") ? { duration: 600 + i * 60, distance: 4200, legs: [] } : { duration: 3000, walk: 0, transfers: 0, legs: [] })) });
  const p = await open({ commutes: drive });
  await p.find();
  const by = async (v) => { p.$("by").value = v; p.$("by").dispatchEvent(new p.window.Event("change")); await p.settle(); };
  await by("drive");
  const q = new URLSearchParams(p.asked()[1].split("?")[1]);
  assert.deepEqual([q.get("by"), q.get("leave"), q.get("planner")], ["drive", null, null]);
  assert.equal(p.$("leave").hidden, true, "a time would make no difference");
  assert.equal(p.all(".time")[0].textContent, "10 min");
  assert.match(p.all(".strip")[0].textContent, /4\.2 km by road/);
  assert.match(p.$("status").textContent, /allow more for morning traffic/);
  p.all(".top")[0].click();
  assert.match(p.window.document.querySelector('.more a[href^="https://www.google.com/maps/dir/"]').href, /travelmode=driving/);
  await by("transit");
  assert.equal(p.all(".time")[0].textContent, "50 min");
  await by("drive");
  assert.equal(p.asked().length, 2, "both are kept");
  const again = await open({ commutes: drive, storage: { schoolSettings: p.window.localStorage.getItem("schoolSettings") } });
  assert.equal(again.$("by").value, "drive");
  assert.deepEqual(p.errors, []);
});

test("without OneMap there are no driving times, and no guess in their place", async () => {
  const p = await open({ commutes: (q, reply) => reply(503, {}), storage: { schoolSettings: '{"by": "drive"}' } });
  await p.find();
  assert.equal(p.asked().length, 1);
  assert.match(p.$("lists").textContent, /Driving times need a OneMap login/);
});

test("filters: every choice has to be met, by full name or by part of one", () => {
  const all = [...SCHOOLS], names = SUBJECTS, left = (chosen, level = "primary") => all.filter((s) => s.levels.includes(level) && passes(s, level, chosen, names)).map((s) => s.name);
  assert.equal(left({}).length, 3);
  assert.deepEqual(left({ cca: ["choir"] }), ["Near Primary School", "Far Primary School"]);
  assert.deepEqual(left({ cca: ["Choir", { part: "robot" }] }), ["Near Primary School"]);
  assert.deepEqual(left({ cca: ["Art and Crafts"] }), ["Near Primary School"], "the school's own name for it is not needed");
  assert.deepEqual(left({ cca: [{ part: "visual" }] }), ["Near Primary School"], "but can be searched for");
  assert.deepEqual(left({ cca: ["Hockey"] }), [], "that is for the secondary level");
  assert.deepEqual(left({ cca: ["Hockey"] }, "secondary"), ["Both Levels School"]);
  assert.deepEqual(left({ subject: ["Computing"], nature: ["Co-ed"] }), ["Both Levels School"]);
  assert.deepEqual(left({ programme: ["SAP"] }), ["Far Primary School"]);
  assert.deepEqual(left({ llp: ["Music"] }), []);
  assert.deepEqual(choices("cca", all, ["primary"], names), [["Art and Crafts", 1], ["Choir", 2], ["Netball", 1], ["Robotics", 1]]);
  assert.equal(readChoice("subject", "ART", all, ["primary"], names), "Art");
  assert.deepEqual(readChoice("subject", "comp", all, ["primary"], names), { part: "comp" });
  assert.equal(readChoice("subject", "alchemy", all, ["primary"], names), null);
  assert.deepEqual(groupSubjects(SUBJECTS).map(([g, l]) => [g.split(/[ ,]/)[0], l]), [["Languages", ["Chinese Language"]], ["Humanities", ["History"]], ["Mathematics", ["Computing", "Physics"]], ["Arts", ["Art", "Retail Operations"]]]);
});

test("filters on the page: choosing, what it says, removing, and keeping them for each school type", async () => {
  const p = await open();
  assert.equal(p.$("filters").hidden, false);
  await p.find();
  const set = async (id, value) => { const box = p.window.document.querySelector(`[data-filter=${id}]`); box.value = value; box.dispatchEvent(new p.window.Event("change", { bubbles: true })); await p.settle(); };
  const before = p.asked().length;
  await set("cca", "choir");
  assert.deepEqual(p.names("primary").sort(), ["Far Primary School", "Near Primary School"]);
  assert.match(p.$("lists").textContent, /2 of 3 schools match your filters/);
  assert.equal(p.asked().length, before, "their travel times were there already");
  await set("nature", "Girls");
  assert.deepEqual(p.names("primary"), ["Far Primary School"]);
  assert.match(p.all(".badges")[0].textContent, /Girls only · SAP/);
  await set("cca", "nothing like it");
  assert.match(p.$("filters-note").textContent, /No school of this type lists “nothing like it”/);
  await set("subject", "Computing");
  assert.match(p.$("lists").textContent, /No school matches all of these/);
  assert.equal(p.all("[data-drop]").length, 3);
  await p.type("secondary");
  assert.equal(p.names("secondary").length, 2, "each type has filters of its own");
  await p.type("primary");
  const again = await open({ storage: { schoolSettings: p.window.localStorage.getItem("schoolSettings") } });
  assert.equal(again.all("[data-drop]").length, 3, "they are remembered");
  p.window.document.querySelector("[data-drop=subject]").click();
  await p.settle();
  assert.deepEqual(p.names("primary"), ["Far Primary School"]);
  p.window.document.querySelector("[data-drop-all]").click();
  await p.settle();
  assert.equal(p.names("primary").length, 3);
  assert.equal(p.$("chosen").hidden, true);
  assert.deepEqual(p.errors, []);
});

test("filters leave polytechnics alone, and damaged ones are ignored", async () => {
  const p = await open({ storage: { schoolSettings: JSON.stringify({ type: "tertiary", filters: { tertiary: { cca: ["Choir", 7, null, {}], other: ["x"] }, primary: "no" } }) } });
  await p.find();
  assert.equal(p.all("[data-drop]").length, 1);
  assert.deepEqual(p.names("jc"), []);
  assert.deepEqual(p.names("polytechnic"), ["Singapore Polytechnic"]);
  assert.match(p.$("lists").textContent, /Filters don't apply here/);
  assert.deepEqual(p.errors, []);
});

test("an open school shows its CCAs by kind, subjects by group and programmes for the level searched", async () => {
  const p = await open();
  await p.find();
  await p.sort("far");
  p.all('[data-section="primary"] .top')[0].click();
  const part = (id) => p.window.document.querySelector(`[data-part=${id}]`);
  assert.match(part("ccas").textContent, /CCAs \(3\).*Arts.*Choir.*Clubs.*Robotics, Art and Crafts: Visual Arts/s);
  assert.match(part("programmes").textContent, /Applied Learning\s*Example Stories \(Languages\)/);
  assert.match(part("subjects").textContent, /Subjects \(2\)/);
  assert.equal(part("subjects").open, false, "the longest part starts folded");
  p.all('[data-section="primary"] .top')[2].click();
  assert.match(part("ccas").textContent, /Netball/);
  assert.doesNotMatch(p.window.document.querySelector(".more").textContent, /Hockey|For the older ones/);
  await p.type("secondary");
  p.all('[data-section="secondary"] .name').find((e) => e.textContent === "Both Levels School").closest(".top").click();
  assert.match(part("ccas").textContent, /Hockey/);
  assert.match(part("programmes").textContent, /For the older ones \(Music\)/);
  assert.match(part("subjects").textContent, /For all the levels it teaches/);
});

test("a list made by an earlier version still works", async () => {
  const p = await open({ schools: [school("Old List School", ["primary"], 1, { ccas: ["Choir"], programmes: ["Example Programme"] })] });
  await p.find();
  p.all(".top")[0].click();
  assert.match(p.$("lists").textContent, /CCAs \(1\)/);
  assert.deepEqual(p.errors, []);
});
