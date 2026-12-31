#!/usr/bin/env python3
# /// script
# requires-python = ">=3.13"
# dependencies = ["python-dotenv>=1.0.0"]
# ///
"""
Make the lists that the public site is published with, using your keys here so that no key is in the site:

    network.json     bus stops, services, routes and train lines from LTA, ready for the journey planner
    firstlast.json   the first and last bus of each service at each stop, from LTA
    schools.json     the school finder's list, from data.gov.sg and OneMap

    uv run public-site/data.py                                # with LTA_API_KEY, ONEMAP_EMAIL and ONEMAP_PASSWORD in .env
    uv run public-site/data.py --site https://<you>.github.io/sg-transport

With --site, lists already published there are used again while they are fresh: 7 days for buses, 30 for schools. They are
also kept when a key is missing, or LTA, data.gov.sg or OneMap can't be reached. GitHub runs it this way, without packages.
"""
import argparse
import base64
import hashlib
import io
import json
import logging
import os
import re
import sys
import tarfile
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / folder) for folder in ("shared", "school-finder")]
sys.dont_write_bytecode = True
FORMAT = 1                  # raise it when network.json or firstlast.json change shape
BUS_DAYS = 7
FREQUENCIES = ("AM_Peak_Freq", "AM_Offpeak_Freq", "PM_Peak_Freq", "PM_Offpeak_Freq")


def today():
    return datetime.now(timezone(timedelta(hours=8))).date()


def network(app, digits=1):
    """What public-site/planner.js searches: app.network(), less what the browser works out again. Nodes are numbered with
    the stops first, then the stations. digits: decimals kept of the seconds between stops; None keeps them all."""
    net = app.network()
    short = (lambda s: s) if digits is None else (lambda s: round(s, digits))
    stops = [s for s in app.stops() if float(s["Latitude"]) and float(s["Longitude"])]
    stations = net["label"][len(stops):]
    assert [s["BusStopCode"] for s in stops] == [p["code"] for p in net["label"][:len(stops)]], "app.network() numbers stops in another way now"
    return {
        "format": FORMAT, "made": today().isoformat(), "abbr": app.ABBR,
        "stops": [[s["BusStopCode"], s["Description"], s["RoadName"], float(s["Latitude"]), float(s["Longitude"])] for s in stops],
        "stations": [[p["code"], p["name"], p["lat"], p["lon"], net["doors"][n]] for n, p in enumerate(stations, len(stops))],
        "services": [[s["ServiceNo"], int(s["Direction"]), *(s.get(f) or "" for f in FREQUENCIES), s.get("Operator") or "", s.get("Category") or "",
                      s.get("OriginCode") or "", s.get("DestinationCode") or "", (s.get("LoopDesc") or "").strip()] for s in app.bus_services()],
        "patterns": [[service, direction, nodes, [short(s) for s in seconds]] for (_, service, direction), nodes, seconds in net["patterns"]],
        "lines": {line: [[a, b, short(s)] for a, near_a in near.items() for b, s in near_a if a < b] for line, near in net["lines"].items()},
    }


def first_last(app):
    return {"format": FORMAT, "made": today().isoformat(), "stops": app.first_last()}


def age(made):
    return (today() - date.fromisoformat(made)).days


def published(site, path):
    """A list as it is on the site now, or None"""
    if not site:
        return None
    try:
        with urllib.request.urlopen(f"{site.rstrip('/')}/{path}", timeout=30) as answer:
            return json.load(answer)
    except (OSError, ValueError) as e:
        logging.info("nothing to use again at %s: %r", path, e)
        return None


def bus_lists(site):
    """(network.json, firstlast.json), or None for each if there is nothing to publish"""
    before = [published(site, f"bus/data/{name}.json") for name in ("network", "firstlast")]
    whole = all(b and b.get("format") == FORMAT for b in before)
    if whole and max(age(b["made"]) for b in before) < BUS_DAYS:
        logging.info("bus lists: the published ones are fresh")
        return before
    if not os.getenv("LTA_API_KEY"):
        logging.warning("bus lists: LTA_API_KEY is not set, so %s", "the published ones stay" if whole else "there are none")
        return before if whole else [None, None]
    import app
    try:
        return [network(app), first_last(app)]
    except Exception as e:                     # whatever went wrong, the rest of the site can be published
        logging.warning("bus lists: %r, so %s", e, "the published ones stay" if whole else "there are none")
        return before if whole else [None, None]


def school_list(site):
    import schoolsfn
    before = published(site, "bus/schools.json")
    usable = bool(before and before.get("format") == schoolsfn.FORMAT)
    if usable and age(before["fetched"]) < (1 if before.get("missing") else schoolsfn.FRESH):
        logging.info("schools: the published list is fresh")
        return before
    email, password = os.getenv("ONEMAP_EMAIL"), os.getenv("ONEMAP_PASSWORD")

    def sign_in():
        if not (email and password):
            raise ValueError("ONEMAP_EMAIL and ONEMAP_PASSWORD are not set")
        return schoolsfn.login(email, password)

    try:
        return schoolsfn.make_list(schoolsfn.get_lists(), before, sign_in)
    except Exception as e:
        logging.warning("schools: %r, so %s", e, "the published list stays" if before else "there is none")
        return before


# The npm package that reads PDFs, by version, with the hash that npm publishes for it. A new version needs its line here.
PDFJS = {"4.10.38": "sha512-/Y3fcFrXEAsMjJXeL9J8+ZG9U01LbuWaYypvDW2ycW1jL269L3js3DVBjDJ0Up9Np1uqDXsDrRihHANhZOlwdQ=="}


def pdf_reader(out):
    """PDF.js beside the pages, if the school finder uses it, as the public site runs no script from elsewhere"""
    version = re.search(r"unpkg\.com/pdfjs-dist@([\d.]+)/", (ROOT / "school-finder" / "school-finder.html").read_text(encoding="utf-8"))
    if not version:
        return
    try:
        with urllib.request.urlopen(f"https://registry.npmjs.org/pdfjs-dist/-/pdfjs-dist-{version[1]}.tgz", timeout=60) as answer:
            package = answer.read()
        found = "sha512-" + base64.b64encode(hashlib.sha512(package).digest()).decode()
        if found != PDFJS.get(version[1]):
            raise ValueError(f"pdfjs-dist {version[1]} is not the package expected: {found}")
        (out / "pdfjs").mkdir(exist_ok=True)
        with tarfile.open(fileobj=io.BytesIO(package)) as files:
            for name in ("pdf.min.mjs", "pdf.worker.min.mjs"):
                (out / "pdfjs" / name).write_bytes(files.extractfile(f"package/legacy/build/{name}").read())
    except (OSError, ValueError, KeyError) as e:
        logging.warning("PDF reader: %r, so importing a PDF won't work on the public site", e)


def main():
    parser = argparse.ArgumentParser(description="Make the lists for the public site")
    parser.add_argument("--site", default="", help="the site's address, to use its lists again while they are fresh")
    parser.add_argument("--out", type=Path, default=ROOT / "_site-data")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except ImportError:                        # on GitHub, where the keys are in the environment already
        pass
    args.out.mkdir(parents=True, exist_ok=True)
    pdf_reader(args.out)
    net, times = bus_lists(args.site)
    for name, body in (("network.json", net), ("firstlast.json", times), ("schools.json", school_list(args.site))):
        if body:
            (args.out / name).write_text(json.dumps(body, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            logging.info("%s: %d KB", name, (args.out / name).stat().st_size // 1024)


if __name__ == "__main__":
    main()
