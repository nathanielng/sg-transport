// The public copy's pages in jsdom, built with a few made-up stops: what works without keys, and adding a OneMap login.
// Run through pytest (tests/test_page.py), or: node --test tests/page/*.test.mjs
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, test } from "node:test";
import { fileURLToPath } from "node:url";

const { JSDOM, VirtualConsole } = createRequire(process.env.JSDOM_FROM || import.meta.url)("jsdom");
const folder = mkdtempSync(join(tmpdir(), "public-site-")), lists = join(folder, "lists"), bus = join(folder, "site", "bus");
const stops = [0, 1, 2, 3].map((i) => [`1000${i}`, `Stop ${i}`, "Some <Rd>", 1.3 + i / 200, 103.8]);
mkdirSync(lists);
writeFileSync(join(lists, "network.json"), JSON.stringify({ format: 1, made: "2026-12-31", abbr: { rd: "road" }, stops, stations: [["NS17", "Bishan MRT", 1.351, 103.848, [[1.351, 103.848]]]],
  services: [["8", 1, "05-08", "10", "05-08", "-", "SBST", "TRUNK", "10000", "10003", ""], ["8", 2, "05-08", "10", "05-08", "-", "SBST", "TRUNK", "10003", "10000", ""]],
  patterns: [["8", 1, [0, 1, 2, 3], [60, 60, 60]], ["8", 2, [3, 2, 1, 0], [60, 60, 60]]], lines: {} }));
writeFileSync(join(lists, "firstlast.json"), JSON.stringify({ format: 1, made: "2026-12-31", stops: { 10001: [["8", "0600", "2330", "0600", "2330", "0600", "2330"]] } }));
writeFileSync(join(lists, "schools.json"), JSON.stringify({ format: 1, fetched: "2026-12-31", schools: [{ name: "Made-up Primary", levels: ["primary"], address: "1 Road", postal: "123456", lat: 1.352, lon: 103.849 }] }));
execFileSync("python3", [fileURLToPath(new URL("../../public-site/build.py", import.meta.url)), "--data", lists, "--out", join(folder, "site")], { stdio: "pipe" });

const windows = [];
after(() => { windows.forEach((w) => w.close()); rmSync(folder, { recursive: true }); });
const PASSWORD = "correct horse", TOKEN = "aaa.bbb.ccc";

async function open(page = "index.html", { onemap = () => ({ status: 200, body: { results: [] } }), opener = null } = {}) {
  const errors = [], sent = [], logged = [], virtualConsole = new VirtualConsole();
  virtualConsole.on("jsdomError", (e) => { if (!/Not implemented/.test(e.message)) errors.push(e); });
  ["log", "info", "warn", "error"].forEach((kind) => virtualConsole.on(kind, (...a) => logged.push(a.join(" "))));
  // the page's own files are put in its place, as jsdom loads none from a made-up address
  const html = readFileSync(join(bus, page), "utf8").replace(/<script src="([^"]+)"><\/script>/g, (_, name) => `<script>${readFileSync(join(bus, name), "utf8")}</script>`);
  const { window } = new JSDOM(html, { url: `https://nathanielng.github.io/sg-transport/bus/${page}`, runScripts: "dangerously", pretendToBeVisual: true, virtualConsole, beforeParse(w) {
    if (opener) w.opener = opener;
    w.matchMedia = () => ({ matches: false, addEventListener() {} });
    w.scrollTo = () => {};
    w.Element.prototype.scrollIntoView = () => {};
    w.structuredClone = structuredClone;
    w.fetch = async (url, options = {}) => {
      if (!/^https?:/.test(url)) return { ok: existsSync(join(bus, url)), status: existsSync(join(bus, url)) ? 200 : 404, json: async () => JSON.parse(readFileSync(join(bus, url), "utf8")) };
      sent.push({ url, options });
      const { status, body } = onemap(url, options);
      return { ok: status < 400, status, json: async () => body };
    };
  } });
  windows.push(window);
  const settle = async (ms = 20) => { await new Promise((r) => setTimeout(r, ms)); };
  const $ = (id) => window.document.getElementById(id);
  const p = { window, $, errors, sent, logged, settle,
    async click(q) { window.document.querySelector(q).click(); await settle(); },
    async submit(form, values) { Object.entries(values).forEach(([id, v]) => ($(id).value = v)); $(form).dispatchEvent(new window.Event("submit", { bubbles: true, cancelable: true })); await settle(); },
    everywhere: () => JSON.stringify([{ ...window.localStorage }, { ...window.sessionStorage }, window.document.cookie, window.location.href, window.history.state, logged, window.document.documentElement.outerHTML,
      [...window.document.querySelectorAll("input")].map((i) => i.value)]) };
  await settle();
  return p;
}
const asOneMap = (url, { headers = {}, body } = {}) => {
  if (url.endsWith("getToken")) return JSON.parse(body).password === PASSWORD ? { status: 200, body: { access_token: TOKEN, expiry_timestamp: String(Date.now() / 1000 + 9999) } } : { status: 401, body: { error: "no" } };
  if (headers.Authorization !== TOKEN) return { status: 401, body: {} };
  return { status: 200, body: { results: [{ SEARCHVAL: "TOWER", ADDRESS: "1 ROAD", LATITUDE: "1.35", LONGITUDE: "103.85" }] } };
};

test("without keys, stops and buses are found and nothing leaves for another site", async () => {
  const p = await open();
  assert.equal(p.$("public-note").hidden, false);
  assert.match(p.$("panel-favorites").textContent, /LTA DataMall accessed on 2026-12-31/);
  p.$("search-q").value = "stop 1";
  p.$("search-q").dispatchEvent(new p.window.Event("input"));
  await p.settle(500);
  assert.match(p.$("search-results").textContent, /Stop 1/);
  await p.click('#search-results [data-action="reload"]');
  assert.match(p.$("search-results").textContent, /8 every \d|8 not at this time/);
  assert.match(p.$("search-results").textContent, /not live times/);
  assert.doesNotMatch(p.$("search-results").textContent, /Failed|error/i);
  await p.click("#search-results [data-public-keys]");
  assert.ok(p.$("public-keys").hasAttribute("open") && p.$("public-lta").open, "asking why shows how to get live times");
  assert.deepEqual(p.sent, []);
  assert.deepEqual(p.errors, []);
});

test("a login turns OneMap on, and is kept nowhere", async () => {
  const p = await open("index.html", { onemap: asOneMap });
  await p.click("#public-button");
  await p.submit("public-form", { "public-email": "me@example.com", "public-password": "wrong" });
  assert.match(p.$("public-say").textContent, /didn't accept/);
  assert.equal(p.window.publicSite.signedIn(), false);
  await p.submit("public-form", { "public-email": "me@example.com", "public-password": PASSWORD });
  assert.equal(p.$("public-button").textContent, "Keys ✓");
  assert.equal(p.$("public-note").hidden, true);
  assert.equal(p.$("public-form").hidden, true);
  const { places } = await (await p.window.fetch("/api/places?q=tower")).json();
  assert.equal(places[0].Name, "TOWER");
  assert.ok(p.sent.every((s) => s.url.startsWith("https://www.onemap.gov.sg/api/") && !s.url.includes(TOKEN) && !s.url.includes("me@")));
  await p.click("#public-keys [data-close]");
  for (const secret of [PASSWORD, TOKEN, "me@example.com"]) assert.ok(!p.everywhere().includes(secret), `${secret} was left somewhere`);
  assert.ok(!JSON.stringify(Object.keys(p.window.publicSite)).includes("token\""));
  await p.click("#public-button");
  await p.click("#public-out");
  assert.equal((await p.window.fetch("/api/places?q=tower")).status, 503);
  assert.deepEqual(p.errors, []);
});

test("a token that OneMap stops accepting is dropped, and the page says so", async () => {
  let accepted = true;
  const p = await open("index.html", { onemap: (url, o) => (accepted ? asOneMap(url, o) : { status: 401, body: {} }) });
  await p.click("#public-button");
  await p.submit("public-token-form", { "public-token": "not a token" });
  assert.match(p.$("public-say").textContent, /doesn't look like/);
  await p.submit("public-token-form", { "public-token": ` Bearer ${TOKEN} ` });
  assert.equal(p.$("public-button").textContent, "Keys ✓");
  accepted = false;
  assert.equal((await p.window.fetch("/api/places?q=tower")).status, 503);
  assert.match(p.$("public-note").textContent, /no longer accepts/);
  assert.equal(p.$("public-note").hidden, false);
});

test("no login is asked for when another page holds this one", async () => {
  const p = await open("index.html", { opener: {}, onemap: asOneMap });
  await p.click("#public-button");
  assert.equal(p.$("public-form").hidden, true);
  assert.equal(p.$("public-held").hidden, false);
  await p.submit("public-form", { "public-email": "me@example.com", "public-password": PASSWORD });
  assert.deepEqual(p.sent, []);
});

test("the school finder starts from a station without keys, and says what an address needs", async () => {
  const p = await open("school-finder.html");
  assert.ok(p.$("public-button") && p.$("public-note"));
  const find = async (q) => { p.$("q").value = q; p.$("find").dispatchEvent(new p.window.Event("submit", { bubbles: true, cancelable: true })); await p.settle(60); };
  await find("570123");
  assert.match(p.$("status").textContent, /needs your OneMap login: choose Keys/);
  await find("bishan");
  assert.match(p.$("lists").textContent, /Made-up Primary/);
  assert.deepEqual(p.sent, []);
  assert.deepEqual(p.errors, []);
});
