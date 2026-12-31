#!/usr/bin/env python3
"""
Time the journey planner ("Our planner", /route?planner=own) on random trips.

    python3 tools/bench_route.py                # on a made-up Singapore-sized bus network (tools/synthetic_network.py)
    python3 tools/bench_route.py --real         # on LTA's real bus data: needs LTA_API_KEY in .env or the environment

Each trip is timed --repeat times and the fastest kept, as other programs on the machine make single timings noisy.
The planner is single-threaded, so this is the latency on one CPU core. On AWS that holds while the Lambda has
1,769 MB or more; with less, Lambda gives it a share of a core and requests take longer in proportion.
"""
import argparse
import importlib.util
import logging
import os
import random
import statistics
import sys
import tempfile
import time
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import synthetic_network  # noqa: E402

CACHE_DIR = Path(tempfile.gettempdir()) / "sg-transport-bench"


def load_app(path=ROOT / "shared" / "app.py", name="app"):
    """A fresh copy of the API code. It finds the MRT data in bus-index.html, one folder above the file."""
    os.environ.setdefault("LTA_API_KEY", "")
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def use_data(app, real=False, synthetic=None):
    """Point the API code at LTA's real data (kept in a temp folder for a day) or at a synthetic network."""
    # real data is kept between runs, as LTA's limits make it slow to fetch; a synthetic network is made afresh
    folder = CACHE_DIR if real else Path(tempfile.mkdtemp(prefix="sg-transport-synthetic-"))
    folder.mkdir(exist_ok=True)
    app.CACHE = str(folder / "stops.json")
    app.ROUTES_CACHE = str(folder / "routes.json")
    app.SERVICES_CACHE = str(folder / "services.json")
    if real:
        app.KEY = os.getenv("LTA_API_KEY")
    else:
        app.fetch_all = lambda path: synthetic[path]


def make_trips(app, count, seed, min_km=3):
    """Pairs of points near random bus stops, at least min_km apart"""
    rnd = random.Random(seed)
    points = [(float(s["Latitude"]), float(s["Longitude"])) for s in app.stops() if float(s["Latitude"])]
    near = lambda p: (p[0] + rnd.gauss(0, 0.0012), p[1] + rnd.gauss(0, 0.0012))
    trips = []
    while len(trips) < count:
        a, b = near(rnd.choice(points)), near(rnd.choice(points))
        if app.km(a, b) > min_km:
            trips.append((a, b))
    return trips


def fastest(fn, repeat):
    best = float("inf")
    for _ in range(repeat):
        start = time.perf_counter()
        fn()
        best = min(best, time.perf_counter() - start)
    return best


def summary(times):
    ms = lambda s: f"{s * 1000:.0f} ms"
    return ms(statistics.median(times)), ms(statistics.quantiles(times, n=10)[8]), ms(max(times))


def add_data_args(parser):
    parser.add_argument("--real", action="store_true", help="use LTA's real bus data (needs LTA_API_KEY)")
    parser.add_argument("--trips", type=int, default=40)
    parser.add_argument("--seed", type=int, default=7, help="which random trips")
    parser.add_argument("--repeat", type=int, default=3, help="times each trip is run; the fastest counts")


def prepare(args):
    load_dotenv(ROOT / ".env")
    if args.real and not os.getenv("LTA_API_KEY"):
        sys.exit("--real needs LTA_API_KEY in .env or the environment")
    return None if args.real else synthetic_network.make()


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0].strip())
    add_data_args(parser)
    parser.add_argument("--walk", type=int, default=600, help="longest walk to and from stops, in metres")
    parser.add_argument("--transfer", type=float, default=5, help="minutes each change costs")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    data = prepare(args)

    app = load_app()
    use_data(app, args.real, data)
    if args.real:
        logging.info("Fetching bus stops, routes and services from LTA DataMall (cached for a day in %s)", CACHE_DIR)
    start = time.perf_counter()
    app.stops(), app.bus_route_rows(), app.bus_services()
    logging.info("Bus data ready in %.1fs", time.perf_counter() - start)
    start = time.perf_counter()
    net = app.network()
    logging.info("Graph: %d stops and stations, %d bus patterns, built in %.2fs (once a day)",
                 len(net["pos"]), len(net["patterns"]), time.perf_counter() - start)
    trips = make_trips(app, args.trips, args.seed)
    logging.info("%d trips, %.0f to %.0f km apart, fastest of %d runs each\n", len(trips),
                 min(app.km(a, b) for a, b in trips), max(app.km(a, b) for a, b in trips), args.repeat)

    print(f"{'Travel by':10} {'median':>8} {'90th pct':>9} {'slowest':>8}  no journey")
    for mode in ("both", "bus", "rail"):
        times, empty = [], 0
        for a, b in trips:
            times.append(fastest(lambda: app.own_route(a, b, mode, args.walk, args.transfer), args.repeat))
            empty += not app.own_route(a, b, mode, args.walk, args.transfer)["journeys"]
        print(f"{mode:10} {summary(times)[0]:>8} {summary(times)[1]:>9} {summary(times)[2]:>8}  {empty} of {len(trips)}")


if __name__ == "__main__":
    main()
