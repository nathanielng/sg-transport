#!/usr/bin/env python3
"""
Compare the journey planner with the one in an earlier commit: speed, and whether they find equally good journeys.

    python3 tools/compare_planners.py 1999d86              # the Dijkstra planner, before RAPTOR
    python3 tools/compare_planners.py HEAD~1 --real        # on LTA's real bus data (needs LTA_API_KEY)
    python3 tools/compare_planners.py 1999d86 --search-only

A journey's score is its time plus the change cost for each change, which is how both versions rank journeys.
After the search, both shorten the wait on a leg that several buses make; near-equal journeys can swap places
because of that. --search-only switches it off in both, to compare the searches themselves.
"""
import argparse
import logging
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bench_route import ROOT, add_data_args, fastest, load_app, make_trips, prepare, summary, use_data  # noqa: E402

GROUPED_WAIT = re.compile(r'(\n\s+)l\["wait"\] = (round\()?max\(60, 30 / sum\(')


def app_at(rev, folder, name, search_only):
    """The API code as it was at a commit, next to a copy of today's page (which holds the MRT data)"""
    show = lambda path: subprocess.run(["git", "show", f"{rev}:{path}"], cwd=ROOT, capture_output=True, text=True)
    found = show("shared/app.py")
    if found.returncode:
        found = show("build/app.py")        # where it was before the shared folder
    if found.returncode:
        sys.exit(f"no API code at {rev}: {found.stderr.strip()}")
    code = found.stdout
    return write_app(code, folder / name, name, search_only)


def write_app(code, folder, name, search_only):
    if search_only:
        code, n = GROUPED_WAIT.subn(r'\1l["grouped_wait"] = \2max(60, 30 / sum(', code)
        if not n:
            sys.exit(f"{name}: could not find the grouped wait to switch off")
    (folder / "shared").mkdir(parents=True)
    (folder / "shared" / "app.py").write_text(code)
    shutil.copy(ROOT / "bus-index.html", folder / "bus-index.html")
    return load_app(folder / "shared" / "app.py", name)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0].strip())
    parser.add_argument("rev", help="the earlier commit, e.g. 1999d86 or HEAD~1")
    add_data_args(parser)
    parser.add_argument("--search-only", action="store_true", help="leave out the shorter wait for legs several buses make")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    data = prepare(args)

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        before = app_at(args.rev, tmp, "before", args.search_only)
        now = write_app((ROOT / "shared" / "app.py").read_text(), tmp / "now", "now", args.search_only)
        for name, app in (("before", before), ("now", now)):
            use_data(app, args.real, data)
            start = time.perf_counter()
            app.network()
            logging.info("Graph build, %s: %.2fs", name, time.perf_counter() - start)
        trips = make_trips(now, args.trips, args.seed)
        logging.info("%d trips, fastest of %d runs each\n", len(trips), args.repeat)

        print(f"{'Travel by':10} {'change':>6}  {'median':>17}  {'slowest':>17}   best journey: same / now better / before better")
        for mode, penalty in (("both", 5), ("bus", 5), ("rail", 5), ("both", 0), ("both", 20)):
            times = {"before": [], "now": []}
            same = better = worse = 0
            gaps = []
            for a, b in trips:
                best = {}
                for name, app in (("before", before), ("now", now)):
                    times[name].append(fastest(lambda: app.own_route(a, b, mode, 600, penalty), args.repeat))
                    journeys = app.own_route(a, b, mode, 600, penalty)["journeys"]
                    best[name] = min((j["duration"] + penalty * 60 * j["transfers"] for j in journeys), default=None)
                if best["now"] == best["before"]:
                    same += 1
                elif best["before"] is None or (best["now"] is not None and best["now"] < best["before"]):
                    better += 1
                    gaps.append((best["now"] or 0) - (best["before"] or 0))
                else:
                    worse += 1
                    gaps.append(best["now"] - best["before"])
            b, n = summary(times["before"]), summary(times["now"])
            print(f"{mode:10} {penalty:>4}m  {b[0]:>7} -> {n[0]:>6}  {b[2]:>7} -> {n[2]:>6}   {same} / {better} / {worse}"
                  + (f"   differences, s: {sorted(gaps)}" if gaps else ""))


if __name__ == "__main__":
    main()
