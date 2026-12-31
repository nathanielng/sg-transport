#!/usr/bin/env python3
"""
Refresh the MRT/LRT station list and station exits inside bus-index.html.

Source: "LTA MRT Station Exit (GEOJSON)" on data.gov.sg, under the Singapore Open Data Licence
https://data.gov.sg/datasets/d_b39d3a0871985372d7e1637193335da5/view

Usage:  python3 tools/stations.py <downloaded.geojson>    then  python3 shared/build.py
"""
import json, re, sys
from pathlib import Path

page = Path(__file__).resolve().parent.parent / "bus-index.html"
exits = {}
letters = {}                           # exit letters or numbers, with positions, by station
for feature in json.load(open(sys.argv[1]))["features"]:
    name = feature["properties"]["STATION_NA"].strip()
    exits.setdefault(name, []).append(feature["geometry"]["coordinates"][:2])
    letters.setdefault(name, []).append([feature["properties"]["EXIT_CODE"].replace("Exit", "").strip()] + [round(c, 5) for c in feature["geometry"]["coordinates"][:2][::-1]])

stations = []
exit_list = {}
for name, points in sorted(exits.items()):
    kind = "LRT" if name.endswith("LRT STATION") else "MRT"
    short = re.sub(r"\s+(MRT|LRT) STATION$", "", name).title().replace("'S", "'s")
    # a station is placed at the middle of its exits
    lat = sum(p[1] for p in points) / len(points)
    lon = sum(p[0] for p in points) / len(points)
    stations.append([short, kind, round(lat, 5), round(lon, 5)])
    exit_list[f"{short} {kind}"] = sorted(letters[name])

data = json.dumps(stations, separators=(",", ":"))
text, n = re.subn(r"(// <stations>\n\s*const STATIONS = ).*?(;\n\s*// </stations>)", lambda m: m.group(1) + data + m.group(2),
                  page.read_text(encoding="utf-8"), flags=re.S)
assert n == 1, "station markers not found in bus-index.html"
page.write_text(text, encoding="utf-8")
exit_data = json.dumps(exit_list, separators=(",", ":"), ensure_ascii=False)
text, n = re.subn(r"(// <exits>\n\s*const EXITS = ).*?(;\n\s*// </exits>)", lambda m: m.group(1) + exit_data + m.group(2), text, flags=re.S)
assert n == 1, "exit markers not found in bus-index.html"
page.write_text(text, encoding="utf-8")
print(len(stations), "stations,", len(data), "bytes;", sum(map(len, exit_list.values())), "exits,", len(exit_data), "bytes")
