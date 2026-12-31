// Asks the public site's api.js a list of questions, for tests/test_public_site.py to compare with app.py's answers.
// stdin: {"data": folder, "now": ms, "page": path, "token": bool, "onemap": {...}, "ask": [path, ...]}; stdout: [[status, body], ...]
import { readFileSync } from "node:fs";
import vm from "node:vm";

const { data, now, page, token, onemap, ask } = JSON.parse(readFileSync(0, "utf8"));
const read = (name) => readFileSync(new URL(`../public-site/${name}`, import.meta.url), "utf8");
class FixedDate extends Date { constructor(...a) { super(...(a.length ? a : [now])); } static now() { return now; } }
const sent = [];
async function fetch(url, options = {}) {
  if (url.startsWith("data/")) return { ok: true, status: 200, json: async () => JSON.parse(readFileSync(`${data}/${url.slice(5)}`, "utf8")) };
  sent.push({ url, options: { ...options, signal: undefined } });
  const { pathname, searchParams } = new URL(url);
  const body = pathname.endsWith("getToken") ? { access_token: "a.b.c", expiry_timestamp: String(now / 1000 + 1000) } : pathname.endsWith("search") ? onemap.search : onemap[searchParams.get("routeType")];
  return { ok: true, status: 200, json: async () => structuredClone(body) };
}
const world = { fetch, URL, URLSearchParams, AbortController, setTimeout, clearTimeout, structuredClone, atob, console, Event, dispatchEvent() {}, location: { pathname: page }, Date: FixedDate };
world.globalThis = world;
vm.createContext(world);
["planner.js", "api.js"].forEach((name) => vm.runInContext(read(name), world, { filename: name }));
if (token) await world.publicSite.signIn("me@example.com", "secret");
const out = [];
for (const path of ask) { const r = await world.fetch(path); out.push([r.status, await r.json()]); }
process.stdout.write(JSON.stringify({ answers: out, sent }));
