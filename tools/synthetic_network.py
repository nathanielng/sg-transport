#!/usr/bin/env python3
"""
A made-up bus network the size and shape of Singapore's, in LTA DataMall's formats, for testing the journey planner
without an LTA key or anyone else's data. Nothing in it is real: stops are scattered around random town centres and
each service runs from one town towards another, 15 to 40 stops long.

About 5,200 stops, 600 services (1,200 directions) and 29,500 route rows, close to LTA's real tables.
The real MRT and LRT lines still come from bus-index.html.
"""
import logging
import random
from math import cos, pi, sin, sqrt

SG_BOUNDS = ((1.24, 1.46), (103.62, 104.0))


def km(a, b):
    return sqrt(((a[0] - b[0]) * 110.57) ** 2 + ((a[1] - b[1]) * 111.3) ** 2)


def make(seed=42, n_stops=5200, n_services=600):
    """{"BusStops": [...], "BusRoutes": [...], "BusServices": [...]} with the fields the API code reads"""
    rnd = random.Random(seed)
    towns = [(rnd.uniform(1.29, 1.44), rnd.uniform(103.68, 103.97)) for _ in range(28)] + [(1.285, 103.85), (1.30, 103.835), (1.32, 103.89)]
    (lat0, lat1), (lon0, lon1) = SG_BOUNDS
    stops = []
    while len(stops) < n_stops:
        town = rnd.choice(towns)
        r, a = abs(rnd.gauss(0, 1.6)) / 111, rnd.uniform(0, 2 * pi)
        p = (town[0] + r * sin(a), town[1] + r * cos(a))
        if lat0 < p[0] < lat1 and lon0 < p[1] < lon1:
            stops.append(p)
    cell = 0.01
    grid = {}
    for i, p in enumerate(stops):
        grid.setdefault((int(p[0] / cell), int(p[1] / cell)), []).append(i)

    served = set()

    def ahead(i, goal, used, reach=0.9):
        """A nearby unused stop, 250 m to `reach` km away, that moves towards the goal. Stops no bus serves yet come
        first, as in Singapore nearly every stop has a bus."""
        p = stops[i]
        ci, cj = int(p[0] / cell), int(p[1] / cell)
        best = None
        for di in (-2, -1, 0, 1, 2):
            for dj in (-2, -1, 0, 1, 2):
                for j in grid.get((ci + di, cj + dj), []):
                    d = km(p, stops[j])
                    if j not in used and 0.25 < d < reach and km(stops[j], goal) < km(p, goal) - 0.1:
                        rank = d - (0.3 if j not in served else 0)
                        if best is None or rank < best[0]:
                            best = (rank, j)
        return best and best[1]

    bus_stops = [{"BusStopCode": f"{i:05d}", "Latitude": p[0], "Longitude": p[1], "Description": f"Stop {i:05d}", "RoadName": "Road"}
                 for i, p in enumerate(stops)]
    routes, services = [], []
    n = 0
    while n < n_services:
        # real services run between towns: start near one town's centre, or at a stop with no bus yet, and head for another
        home, goal = rnd.choice(towns), rnd.choice(towns)
        unserved = [i for i in rnd.sample(range(len(stops)), 400) if i not in served]
        start = rnd.choice(unserved) if unserved and n % 2 else min(rnd.sample(range(len(stops)), 400), key=lambda i: km(stops[i], home))
        path, used = [start], {start}
        want = rnd.randint(15, 40)
        while len(path) < want:
            j = ahead(path[-1], goal, used)
            if j is None:
                goal = rnd.choice(towns)
                j = ahead(path[-1], goal, used) or ahead(path[-1], goal, used, reach=1.8)
                if j is None:
                    break
            path.append(j)
            used.add(j)
        if len(path) < 12:
            continue
        n += 1
        served.update(path)
        frequency = rnd.choice(["06-08", "08-12", "10-15", "12-18"])
        for direction, codes in enumerate((path, path[::-1]), 1):
            distance = 0.0
            for k, s in enumerate(codes):
                if k:
                    distance += km(stops[codes[k - 1]], stops[s]) * 1.25
                routes.append({"ServiceNo": str(n), "Direction": direction, "StopSequence": k + 1, "BusStopCode": f"{s:05d}",
                               "Distance": round(distance, 1)})
            services.append({"ServiceNo": str(n), "Direction": direction, "AM_Peak_Freq": frequency, "AM_Offpeak_Freq": frequency,
                             "PM_Peak_Freq": frequency, "PM_Offpeak_Freq": frequency})
    logging.info("Synthetic network: %d stops (%d with a bus), %d services, %d route rows", len(bus_stops), len(served), n, len(routes))
    return {"BusStops": bus_stops, "BusRoutes": routes, "BusServices": services}
