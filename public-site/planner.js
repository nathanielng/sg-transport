// Our own journey planner, in the browser: plan_own and what it needs from app.py, step for step, so that the public page
// can plan journeys with no server and no keys. tests/test_public_site.py asks both the same questions and compares.
// See "How our planner works" in the README for the method; the comments here are only on what differs.
(() => {
  const WALK_MPS = 1.25, WALK_DETOUR = 1.3, RAIL_WAIT = { MRT: 180, LRT: 240 }, ACCESS = 120, INTERCHANGE = 150, LINK_KM = 0.4;
  const DEFAULT_HEADWAY = 12, LRT_LINES = ["BP", "SK", "PG"], CELL = 0.004, MAX_RIDES = 8, COLUMNS = 4;

  // Python's round(): halves go to the even number
  function round(x) {
    const down = Math.floor(x), over = x - down;
    return over < 0.5 ? down : over > 0.5 ? down + 1 : down % 2 ? down + 1 : down;
  }
  const km = (a, b) => Math.sqrt(((a[0] - b[0]) * 110.57) ** 2 + ((a[1] - b[1]) * 111.30 * 0.99972) ** 2);
  const walkSeconds = (metres) => metres * WALK_DETOUR / WALK_MPS;
  const push = (m, k, v) => { const list = m.get(k); if (list) list.push(v); else m.set(k, [v]); };

  // LTA's four frequency columns, in the order network.json has them: AM peak, AM off-peak, PM peak, PM off-peak
  function period(minutesOfDay) {
    const m = minutesOfDay;
    return m >= 390 && m <= 510 ? 0 : m < 1020 && m > 510 ? 1 : m >= 1020 && m <= 1140 ? 2 : 3;
  }
  const numbers = (text) => (String(text || "").match(/\d+/g) || []).map(Number).filter((n) => n > 0);
  function headway(service, column) {
    if (!service) return DEFAULT_HEADWAY;
    const found = service.freq.map(numbers);
    if (found[column].length) return found[column].reduce((a, b) => a + b, 0) / found[column].length;
    return found.some((f) => f.length) ? null : DEFAULT_HEADWAY;
  }

  // What the planner searches, from network.json (made by data.py, out of app.network()). Nodes are the stops, then the stations.
  function network(data) {
    const pos = [], label = [], doors = new Map();
    data.stops.forEach(([code, name, , lat, lon]) => { pos.push([lat, lon]); label.push({ name, code, lat, lon }); });
    data.stations.forEach(([code, name, lat, lon, exits]) => { doors.set(pos.length, exits); pos.push([lat, lon]); label.push({ name, code, lat, lon }); });

    const services = new Map(data.services.map((s) => [`${s[0]}|${s[1]}`, { freq: s.slice(2, 2 + COLUMNS) }]));
    const patterns = [], routesAt = new Map(), order = [];
    data.patterns.forEach(([service, direction, nodes, seconds], p) => {
      patterns.push({ key: `bus|${service}|${direction}`, mode: "bus", route: service, service: `${service}|${direction}`, nodes, seconds });
      order.push(new Map());
      nodes.forEach((n, i) => { push(routesAt, n, [p, i]); push(order[p], n, i); });
    });
    const lines = new Map(), linesAt = new Map();
    Object.entries(data.lines).forEach(([line, edges]) => {
      const near = new Map();
      edges.forEach(([a, b, s]) => { push(near, a, [b, s]); push(near, b, [a, s]); });
      lines.set(line, near);
      for (const s of near.keys()) push(linesAt, s, line);
    });

    const grid = new Map(), cell = (i, j) => i * 100000 + j;
    pos.forEach((p, n) => push(grid, cell(Math.trunc(p[0] / CELL), Math.trunc(p[1] / CELL)), n));
    const link = (a, b) => {
      if (doors.has(a) && doors.has(b) && label[a].name === label[b].name) return [INTERCHANGE, 0];
      let least = Infinity;
      for (const x of doors.get(a) || [pos[a]]) for (const y of doors.get(b) || [pos[b]]) least = Math.min(least, km(x, y));
      return [walkSeconds(1000 * least) + ACCESS * (doors.has(a) + doors.has(b)), round(1000 * least)];
    };
    const walks = new Map();
    pos.forEach((p, a) => {
      const i = Math.trunc(p[0] / CELL), j = Math.trunc(p[1] / CELL);
      for (let di = -1; di <= 1; di++) for (let dj = -1; dj <= 1; dj++) for (const b of grid.get(cell(i + di, j + dj)) || []) {
        if (a < b && km(p, pos[b]) <= LINK_KM) {
          const [seconds, metres] = link(a, b);
          push(walks, a, [b, seconds, metres]);
          push(walks, b, [a, seconds, metres]);
        }
      }
    });
    const near = (at, metres) => {
      const reach = Math.trunc(metres / 1000 / (CELL * 110)) + 1, i = Math.trunc(at[0] / CELL), j = Math.trunc(at[1] / CELL), out = new Map();
      for (let di = -reach; di <= reach; di++) for (let dj = -reach; dj <= reach; dj++) for (const n of grid.get(cell(i + di, j + dj)) || []) {
        const m = 1000 * Math.min(...(doors.get(n) || [pos[n]]).map((d) => km(at, d)));
        if (m <= metres) out.set(n, [walkSeconds(m) + (doors.has(n) ? ACCESS : 0), round(m)]);
      }
      return out;
    };
    return { pos, label, services, patterns, routesAt, order, lines, linesAt, walks, near };
  }

  const rides = (j) => j.legs.filter((l) => l.mode !== "walk");

  // Up to three journeys. With nothing in reach, the walk is allowed to grow.
  function ownRoute(net, a, b, mode, walk, transferMinutes, minutesOfDay) {
    let out = plan(net, a, b, mode, walk, transferMinutes, minutesOfDay), longer = walk;
    while (!out.journeys.some((j) => rides(j).length) && longer < 1500) {
      longer = Math.min(1500, longer * 2);
      const wider = plan(net, a, b, mode, longer, transferMinutes, minutesOfDay);
      if (wider.journeys.some((j) => rides(j).length)) out = { ...wider, walkWidened: longer };
    }
    return out;
  }

  function plan(net, a, b, mode, walk, transferMinutes, minutesOfDay) {
    const { pos, label, patterns, walks } = net, column = period(minutesOfDay), penalty = transferMinutes * 60;
    const gap = (service) => headway(net.services.get(service), column);
    const waits = new Map();
    // Average wait for a bus ("bus|8|1") or train ("rail|NS"), or null when it is not running now
    const wait = (key) => {
      if (!waits.has(key)) {
        const h = key.startsWith("bus|") ? gap(key.slice(4)) : null;
        waits.set(key, key.startsWith("rail|") ? RAIL_WAIT[LRT_LINES.includes(key.slice(5)) ? "LRT" : "MRT"] : h === null ? null : h * 30);
      }
      return waits.get(key);
    };
    const buses = mode !== "rail", trains = mode !== "bus";
    const start = net.near(a, walk), finish = net.near(b, walk);
    const startPlace = { name: "Start", lat: a[0], lon: a[1], code: "" }, endPlace = { name: "End", lat: b[0], lon: b[1], code: "" };
    const of = (m, n) => { const x = m.get(n); return x === undefined ? Infinity : x; };

    function raptor(banned) {
      const best = new Map(), cameBy = new Map(), bestRide = new Map();
      for (const [n, [seconds]] of start) { best.set(n, seconds); cameBy.set(n, ["start", 0, n]); }
      const rounds = [{}], found = new Map();
      let marked = new Set(start.keys()), target = Infinity;
      for (let k = 1; k <= MAX_RIDES; k++) {
        const ride = new Map();
        const arrive = (n, cost, how) => {
          if (cost >= target || cost >= of(bestRide, n)) return;
          const already = ride.get(n);
          if (!already || cost < already[0]) ride.set(n, [cost, how]);
        };
        if (buses) {
          const first = new Map();
          for (const n of marked) for (const [p, i] of net.routesAt.get(n) || []) if (i < of(first, p)) first.set(p, i);
          for (const [p, i] of first) {
            const { key, nodes, seconds } = patterns[p], w = banned.has(key) ? null : wait(key);
            if (w === null) continue;
            let cost = Infinity, board = null;
            for (let j = i; j < nodes.length; j++) {
              const n = nodes[j];
              if (board) { cost += seconds[j - 1]; arrive(n, cost, ["bus", p, board[0], j, board[1]]); }
              const here = of(best, n) + w;
              if (here < cost && j < nodes.length - 1) { cost = here; board = [j, cameBy.get(n)]; }
            }
          }
        }
        if (trains) {
          const touched = new Set();
          for (const n of marked) for (const line of net.linesAt.get(n) || []) touched.add(line);
          for (const line of touched) {
            const key = `rail|${line}`;
            if (banned.has(key)) continue;
            const near = net.lines.get(line), w = wait(key), reached = new Map(), open = new Set();
            for (const n of near.keys()) if (best.has(n)) { reached.set(n, [best.get(n) + w, null]); open.add(n); }
            while (open.size) {               // a line has at most a few dozen stations, so the nearest is found by looking
              let n = null;
              for (const o of open) if (n === null || reached.get(o)[0] < reached.get(n)[0]) n = o;
              open.delete(n);
              for (const [t, s] of near.get(n)) {
                const c = reached.get(n)[0] + s;
                if (!reached.has(t) || c < reached.get(t)[0]) { reached.set(t, [c, n]); open.add(t); }
              }
            }
            for (const [n, [c, prev]] of reached) {
              if (prev === null || c >= target || c >= of(bestRide, n)) continue;
              const path = [n];
              while (reached.get(path[path.length - 1])[1] !== null) path.push(reached.get(path[path.length - 1])[1]);
              path.reverse();
              arrive(n, c, ["rail", line, path, cameBy.get(path[0])]);
            }
          }
        }
        for (const [n, [c]] of ride) {
          if (finish.has(n) && c + finish.get(n)[0] < target) { target = c + finish.get(n)[0]; found.set(k, [target, n]); }
        }
        const walked = new Map();
        for (const [n, [c]] of ride) for (const [t, s, metres] of walks.get(n) || []) {
          if (c + s < target && c + s < of(best, t) && (!walked.has(t) || c + s < walked.get(t)[0])) walked.set(t, [c + s, ["walk", n, s, metres]]);
        }
        rounds.push({ ride, walk: walked });
        marked = new Set();
        for (const [n, [c]] of ride) {
          bestRide.set(n, c);
          if (c < of(best, n)) { best.set(n, c); cameBy.set(n, ["ride", k, n]); marked.add(n); }
        }
        for (const [n, [c]] of walked) if (c < of(best, n)) { best.set(n, c); cameBy.set(n, ["walk", k, n]); marked.add(n); }
        if (!marked.size) break;
      }
      return { found, rounds };
    }

    const walkLeg = (from, to, seconds, metres, path) => ({ mode: "walk", route: "", from, to, wait: 0, duration: seconds, distance: metres, stops: 0, path });
    // The legs of the journey that ends with ride k at stop n, built backwards. `keys`, `nodes` and `ends` are dropped at the end.
    function journey(k, n, rounds, banned) {
      let legs = [walkLeg(label[n], endPlace, ...finish.get(n), [[...pos[n]], [...b]])];
      for (let step = ["ride", k, n]; ;) {
        const [kind, round_, at] = step;
        if (kind === "start") { legs.push(walkLeg(startPlace, label[at], ...start.get(at), [[...a], [...pos[at]]])); break; }
        if (kind === "walk") {
          const [, from, seconds, metres] = rounds[round_].walk.get(at)[1];
          legs.push(walkLeg(label[from], label[at], seconds, metres, [[...pos[from]], [...pos[at]]]));
          step = ["ride", round_, from];
          continue;
        }
        const how = rounds[round_].ride.get(at)[1];
        let key, route, nodes, duration = 0;
        if (how[0] === "bus") {
          const [, p, i, j, before] = how;
          ({ key, route } = patterns[p]);
          nodes = patterns[p].nodes.slice(i, j + 1);
          patterns[p].seconds.slice(i, j).forEach((s) => (duration += s));
          step = before;
        } else {
          route = how[1];
          key = `rail|${route}`;
          nodes = how[2];
          const near = net.lines.get(route);
          for (let i = 1; i < nodes.length; i++) duration += near.get(nodes[i - 1]).find(([t]) => t === nodes[i])[1];
          step = how[3];
        }
        const path = nodes.map((x) => [...pos[x]]);
        let far = 0;
        for (let i = 1; i < path.length; i++) far += km(path[i - 1], path[i]);
        legs.push({ mode: how[0], route, from: label[nodes[0]], to: label[nodes[nodes.length - 1]], wait: wait(key), duration, distance: round(1000 * far),
          stops: nodes.length - 1, path, via: nodes.slice(1, -1).map((x) => label[x]), nodes, keys: [key] });
      }
      legs.reverse();
      legs = legs.filter((l) => !(l.mode === "walk" && l.distance < 15 && l.from === startPlace && /^\d{5}$/.test(l.to.code)));
      for (const l of legs) {
        if (l.mode !== "bus") continue;
        const board = l.nodes[0], alight = l.nodes[l.nodes.length - 1], same = new Map(), other = new Set();
        for (const [p, i] of net.routesAt.get(board) || []) {
          const { key, route, nodes, service } = patterns[p], ends = net.order[p].get(alight) || [];
          if (route === l.route || banned.has(key) || same.has(key) || wait(key) === null || !ends.some((j) => j > i)) continue;
          same.set(key, { route, service });
          if (!ends.some((j) => j - i + 1 === l.nodes.length && l.nodes.every((x, m) => nodes[i + m] === x))) other.add(route);
        }
        const names = [...same.values()].map((s) => s.route).sort((x, y) => x.length - y.length || (x < y ? -1 : x > y ? 1 : 0));
        l.also = names;
        l.alsoOther = names.filter((name) => other.has(name));
        l.keys.push(...same.keys());
        l.wait = Math.max(60, 30 / l.keys.reduce((sum, key) => sum + 1 / gap(key.slice(4)), 0));
      }
      legs.forEach((l) => { l.duration = round(l.duration); l.wait = round(l.wait); });
      return { duration: legs.reduce((s, l) => s + l.duration + l.wait, 0), walk: legs.reduce((s, l) => s + (l.mode === "walk" ? l.distance : 0), 0),
        transfers: Math.max(0, legs.filter((l) => l.mode !== "walk").length - 1), fare: null, legs };
    }

    const score = (j) => j.duration + penalty * j.transfers, byScore = (x, y) => score(x) - score(y);
    const rideList = (j) => rides(j).map((l) => `${l.mode} ${l.route}`).join(" > ");
    const sign = (j) => rides(j).map((l) => `${l.mode} ${[...new Set([l.route, ...(l.also || [])])].sort().join(",")}`).join(" > ");
    let journeys = [];
    const seen = new Set(), banned = new Set();
    for (let turn = 0; turn < 3; turn++) {
      const { found, rounds } = raptor(banned);
      if (!found.size) break;
      for (const [k, [, n]] of found) {
        const j = journey(k, n, rounds, banned);
        if (!seen.has(sign(j))) { seen.add(sign(j)); journeys.push(j); }
      }
      if (new Set(journeys.map(rideList)).size >= 3) break;
      const quickest = journeys.reduce((x, y) => (score(y) < score(x) ? y : x));
      const main = rides(quickest).reduce((x, y) => (y.duration > x.duration ? y : x));
      if (main.keys.every((key) => banned.has(key))) break;
      main.keys.forEach((key) => banned.add(key));
    }
    journeys.sort(byScore);
    const ridden = new Set();
    journeys = journeys.filter((j) => !ridden.has(rideList(j)) && ridden.add(rideList(j)));
    if (journeys.length) {
      const least = score(journeys[0]);
      journeys = journeys.filter((j) => score(j) <= least * 1.5 + 600).slice(0, 3);
    }
    const direct = 1000 * km(a, b);
    if (direct <= Math.max(walk, 1000)) {
      const seconds = round(walkSeconds(direct));
      journeys = journeys.filter((j) => j.duration < seconds);
      journeys.push({ duration: seconds, walk: round(direct), transfers: 0, fare: null, legs: [walkLeg(startPlace, endPlace, seconds, round(direct), [[...a], [...b]])] });
      journeys.sort(byScore);
    }
    journeys.forEach((j) => j.legs.forEach((l) => { delete l.keys; delete l.nodes; }));
    return { planner: "own", journeys };
  }

  globalThis.sgPlanner = { network, ownRoute, period, headway, numbers, round };
})();
