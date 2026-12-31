#!/usr/bin/env python3
"""
Refresh the MRT/LRT line data inside bus-index.html.

Source: LTA DataMall "GTFS Schedule (Train)" (https://datamall.lta.gov.sg/), a zip with the planned timetable.
Only the line colours, station codes, names and positions, and which stations follow which, are kept.

Usage:  python3 tools/lines.py <gtfs_schedule.zip>    then  python3 shared/build.py
"""
import csv, io, json, re, sys, zipfile
from pathlib import Path

page = Path(__file__).resolve().parent.parent / "bus-index.html"
z = zipfile.ZipFile(sys.argv[1])
rows = lambda name: csv.DictReader(io.TextIOWrapper(z.open(name), encoding="utf-8-sig"))

line_of, colour, title = {}, {}, {}
for r in rows("routes.txt"):
    short = "EW" if r["route_short_name"] == "CG" else r["route_short_name"]   # the Changi Airport branch is part of EW
    line_of[r["route_id"]] = short
    colour[short] = r["route_color"]
    title[short] = r["route_long_name"]

at = {}                                      # stop code -> [name, [latitudes], [longitudes]]
code_of = {}                                 # stop id -> stop code
for r in rows("stops.txt"):
    code_of[r["stop_id"]] = r["stop_code"]
    if r["location_type"] == "0":
        s = at.setdefault(r["stop_code"], [r["stop_name"], [], []])
        s[1].append(float(r["stop_lat"])); s[2].append(float(r["stop_lon"]))

# one trip for each pattern (route id) is enough to see which stations follow which
trip_route = {}
for r in rows("trips.txt"):
    trip_route.setdefault(r["route_id"], r["trip_id"])
wanted = {trip: route for route, trip in trip_route.items()}
visits = {}
for r in rows("stop_times.txt"):
    if r["trip_id"] in wanted:
        visits.setdefault(r["trip_id"], []).append((int(r["stop_sequence"]), code_of[r["stop_id"]]))

edges = {}
for trip, stops in visits.items():
    stops.sort()
    line = line_of[wanted[trip]]
    for (_, a), (_, b) in zip(stops, stops[1:]):
        if a != b:
            edges.setdefault(line, set()).add(tuple(sorted((a, b))))



def length(a, b):
    (_, la, lo), (_, lb, lc) = [(at[c][0], sum(at[c][1]) / len(at[c][1]), sum(at[c][2]) / len(at[c][2])) for c in (a, b)]
    return ((la - lb) ** 2 + ((lo - lc) * 0.9997) ** 2) ** 0.5


def detour(pairs, a, b):
    """Length of the shortest way from a to b that does not use the direct link, or None."""
    near = {}
    for x, y in pairs:
        if {x, y} != {a, b}:
            near.setdefault(x, []).append(y); near.setdefault(y, []).append(x)
    best, todo = {a: 0.0}, [a]
    while todo:
        here = todo.pop()
        for there in near.get(here, []):
            d = best[here] + length(here, there)
            if d < best.get(there, 1e9):
                best[there] = d; todo.append(there)
    return best.get(b)


# Some timetable patterns skip stations. A link is dropped when the stations between its ends give a way round
# of about the same length. Real loops (such as the LRT circuits) have a much longer way round, so they stay.
for line, pairs in edges.items():
    for a, b in sorted(pairs, key=lambda e: -length(*e)):
        way = detour(pairs, a, b)
        if way is not None and way < 1.35 * length(a, b):
            pairs.discard((a, b))

used = {c for pairs in edges.values() for pair in pairs for c in pair}
data = {
    "lines": {k: {"name": title[k], "colour": colour[k], "edges": sorted(map(list, edges[k]))} for k in sorted(edges)},
    "stations": {c: [at[c][0], round(sum(at[c][1]) / len(at[c][1]), 5), round(sum(at[c][2]) / len(at[c][2]), 5)] for c in sorted(used)},
}
text = json.dumps(data, separators=(",", ":"))
html, n = re.subn(r"(// <lines>\n\s*const NETWORK = ).*?(;\n\s*// </lines>)", lambda m: m.group(1) + text + m.group(2),
                  page.read_text(encoding="utf-8"), flags=re.S)
assert n == 1, "line markers not found in bus-index.html"
page.write_text(html, encoding="utf-8")
print({k: len(v["edges"]) for k, v in data["lines"].items()}, len(data["stations"]), "stations,", len(text), "bytes")
