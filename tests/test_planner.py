"""Our journey planner (/route?planner=own): on a tiny network built by hand, where the right answer is known,
and on a made-up Singapore-sized one, where every answer must hold together."""
import random
from datetime import datetime

import pytest

from conftest import call

NO_RAIL = {"lines": {}, "stations": {}, "exits": {}}


def line_of_stops(start, count, step=(0.0, 0.004)):
    """Points along a straight line, about 445 m apart by default"""
    return [(start[0] + i * step[0], start[1] + i * step[1]) for i in range(count)]


@pytest.fixture
def tiny(app, monkeypatch):
    """A hand-built network with no trains:
      service 1 runs east along the first row of stops, A0 to A9 (4 km);
      service 2 runs north from A9 up a column, B1 to B6;
      service 3 goes straight from beside A0 to beside B6, but on a road 1.6 times as long and every 30 minutes."""
    a = line_of_stops((1.30, 103.80), 10)
    b = line_of_stops((1.30, 103.80 + 9 * 0.004), 7, step=(0.004, 0.0))[1:]
    c = line_of_stops((1.3003, 103.8003), 12, step=(0.024 / 11, 0.036 / 11))
    stops = []
    for prefix, points in (("1", a), ("2", b), ("3", c)):
        for i, (lat, lon) in enumerate(points):
            stops.append({"BusStopCode": f"{prefix}{i:04d}", "Latitude": lat, "Longitude": lon, "Description": f"{prefix}-{i}", "RoadName": "Rd"})
    routes = []

    def service(no, codes):
        for d, seq in ((1, codes), (2, codes[::-1])):
            dist = 0.0
            for k, code in enumerate(seq):
                if k:
                    p = next(s for s in stops if s["BusStopCode"] == seq[k - 1])
                    q = next(s for s in stops if s["BusStopCode"] == code)
                    dist += app.km((p["Latitude"], p["Longitude"]), (q["Latitude"], q["Longitude"])) * (1.6 if no == "3" else 1)
                routes.append({"ServiceNo": no, "Direction": d, "StopSequence": k + 1, "BusStopCode": code, "Distance": round(dist, 2)})

    service("1", [f"1{i:04d}" for i in range(10)])
    service("2", ["10009"] + [f"2{i:04d}" for i in range(6)])
    service("3", [f"3{i:04d}" for i in range(12)])
    freq = lambda f: {"AM_Peak_Freq": f, "AM_Offpeak_Freq": f, "PM_Peak_Freq": f, "PM_Offpeak_Freq": f}
    services = [{"ServiceNo": n, "Direction": d, **freq(f)} for n, f in (("1", "08"), ("2", "10"), ("3", "30")) for d in (1, 2)]
    data = {"BusStops": stops, "BusRoutes": routes, "BusServices": services}
    app.fetch_all = lambda path: data[path]
    app.RAIL = NO_RAIL
    return {"a": a, "b": b, "c": c}


def rides(journey):
    return [(l["mode"], l["route"]) for l in journey["legs"] if l["mode"] != "walk"]


def check_journey(app, j, a, b, mode="both"):
    """What every journey must satisfy, whatever the network"""
    legs = j["legs"]
    assert legs, "a journey has legs"
    assert j["duration"] == sum(l["duration"] + l["wait"] for l in legs)
    assert j["walk"] == sum(l["distance"] for l in legs if l["mode"] == "walk")
    ride_legs = [l for l in legs if l["mode"] != "walk"]
    assert j["transfers"] == max(0, len(ride_legs) - 1)
    assert j["fare"] is None
    allowed = {"both": {"bus", "rail", "walk"}, "bus": {"bus", "walk"}, "rail": {"rail", "walk"}}[mode]
    assert {l["mode"] for l in legs} <= allowed
    for l in legs:
        assert set(l) >= {"mode", "route", "from", "to", "wait", "duration", "distance", "stops", "path"}
        assert not {"keys", "board", "alight", "nodes"} & set(l), "internal fields are not sent to the page"
        assert l["duration"] >= 0 and l["wait"] >= 0 and l["distance"] >= 0
        assert isinstance(l["duration"], int) and isinstance(l["wait"], int)
        assert len(l["path"]) >= 2 and all(len(p) == 2 for p in l["path"])
        if l["mode"] == "walk":
            assert l["wait"] == 0 and l["stops"] == 0 and "via" not in l
        else:
            assert l["stops"] >= 1 and l["path"][0] == [l["from"]["lat"], l["from"]["lon"]]
            assert l["path"][-1] == [l["to"]["lat"], l["to"]["lon"]]
            assert [[p["lat"], p["lon"]] for p in l["via"]] == l["path"][1:-1] and len(l["via"]) == l["stops"] - 1
            assert set(l.get("alsoOther", [])) <= set(l.get("also", []))
    for x, y in zip(legs, legs[1:]):
        assert x["to"] == y["from"], "each leg starts where the one before it ended"
    # the journey starts and ends where it was asked to (allowing for a dropped walk of a few metres)
    first, last = legs[0], legs[-1]
    assert app.km(first["path"][0], a) < 0.02 and last["to"]["name"] == "End" and last["path"][-1] == list(b)


def test_change_between_two_buses_beats_the_slow_direct_bus(tiny, app):
    a, b = tiny["a"][0], tiny["b"][-1]
    out = app.own_route(a, b, "both", 300, 5)
    assert out["planner"] == "own"
    best = out["journeys"][0]
    check_journey(app, best, a, b)
    assert rides(best) == [("bus", "1"), ("bus", "2")]
    bus1, bus2 = [l for l in best["legs"] if l["mode"] == "bus"]
    assert bus1["from"]["code"] == "10000" and bus1["to"]["code"] == "10009" and bus1["stops"] == 9
    assert bus2["from"]["code"] == "10009" and bus2["to"]["code"] == "20005"
    assert bus1["wait"] == 4 * 60 and bus2["wait"] == 5 * 60, "the wait is half the gap between buses"
    # the bus legs' time follows the published distance at the average bus speed
    assert bus1["duration"] == pytest.approx(app.km(tiny["a"][0], tiny["a"][9]) / app.BUS_KMH * 3600, abs=10)


def test_rides_name_the_stops_on_the_way_and_which_services_skip_them(tiny, app):
    rows, services = app.fetch_all("BusRoutes"), app.fetch_all("BusServices")
    # 1e calls at every other stop of service 1; 1x at all of them
    for name, codes in (("1e", range(0, 10, 3)), ("1x", range(10))):
        for seq, i in enumerate(codes, 1):
            rows.append({"ServiceNo": name, "Direction": 1, "StopSequence": seq, "BusStopCode": f"1{i:04d}", "Distance": i * 0.44})
        services.append(dict(next(s for s in services if s["ServiceNo"] == "1"), ServiceNo=name))
    best = app.own_route(tiny["a"][0], tiny["a"][9], "both", 300, 5)["journeys"][0]
    leg = next(l for l in best["legs"] if l["mode"] == "bus")
    names = {leg["route"], *leg["also"]}
    assert names == {"1", "1e", "1x"}
    if leg["route"] == "1e":
        assert [p["code"] for p in leg["via"]] == ["10003", "10006"] and leg["alsoOther"] == ["1", "1x"]
    else:
        assert [p["code"] for p in leg["via"]] == [f"1{i:04d}" for i in range(1, 9)] and leg["alsoOther"] == ["1e"]


def test_a_high_change_cost_prefers_the_direct_bus(tiny, app):
    a, b = tiny["a"][0], tiny["b"][-1]
    out = app.own_route(a, b, "both", 300, 30)
    assert rides(out["journeys"][0]) == [("bus", "3")]
    assert [("bus", "1"), ("bus", "2")] in [rides(j) for j in out["journeys"]], "the quicker journey with a change is still offered"
    scores = [j["duration"] + 30 * 60 * j["transfers"] for j in out["journeys"]]
    assert scores == sorted(scores), "journeys come best first, counting the change cost"


def test_bus_that_does_not_run_now_is_left_out(tiny, app, monkeypatch):
    # service 2 runs only in the morning peak; plan for the evening
    for d in (1, 2):
        row = next(s for s in app.fetch_all("BusServices") if s["ServiceNo"] == "2" and s["Direction"] == d)
        row.update(AM_Offpeak_Freq="-", PM_Peak_Freq="-", PM_Offpeak_Freq="-")
    monkeypatch.setattr(app, "period", lambda now: "PM_Offpeak_Freq")
    out = app.own_route(tiny["a"][0], tiny["b"][-1], "both", 300, 5)
    assert out["journeys"] and all(("bus", "2") not in rides(j) for j in out["journeys"])


def test_short_trip_offers_walking(tiny, app):
    a, b = tiny["a"][0], tiny["a"][1]                    # 445 m apart
    out = app.own_route(a, b, "both", 600, 5)
    walks = [j for j in out["journeys"] if not rides(j)]
    assert len(walks) == 1 and walks[0]["legs"][0]["distance"] == round(1000 * app.km(a, b))
    for j in out["journeys"]:
        if rides(j):
            assert j["duration"] < walks[0]["duration"], "a ride is only offered when it is quicker than walking"


def test_walk_grows_when_nothing_is_in_reach(tiny, app):
    a = (tiny["a"][0][0] - 0.006, tiny["a"][0][1])       # about 660 m south of the first stop
    out = app.own_route(a, tiny["b"][-1], "both", 300, 5)
    assert out.get("walkWidened") in (600, 1200)
    assert any(rides(j) for j in out["journeys"])


def test_nothing_in_reach_at_all(tiny, app):
    out = app.own_route((1.45, 103.70), (1.44, 103.69), "bus", 100, 5)
    assert all(not rides(j) for j in out["journeys"])


def test_a_bus_stop_right_at_the_start_needs_no_walk(tiny, app):
    a = tiny["a"][0]
    best = app.own_route(a, tiny["b"][-1], "both", 300, 5)["journeys"][0]
    assert best["legs"][0]["mode"] == "bus"


def test_a_station_right_at_the_start_keeps_its_walk_to_the_platform(app, synthetic):
    """Starting on a station's doorstep used to drop the walk leg, and with it the time down to the platform."""
    app.fetch_all = lambda path: synthetic[path]
    net = app.network()
    station = next(n for n, d in net["doors"].items() if d and net["label"][n]["code"].startswith("NS"))
    a = net["doors"][station][0]
    b = (1.2935, 103.8530)                               # City Hall area: far down the North-South line
    out = app.own_route(a, b, "rail", 600, 5)
    assert out["journeys"]
    best = out["journeys"][0]
    check_journey(app, best, a, b, "rail")
    assert best["legs"][0]["mode"] == "walk" and best["legs"][0]["duration"] >= app.ACCESS


def test_journeys_on_a_singapore_sized_network(planner):
    app = planner
    rnd = random.Random(11)
    points = [(float(s["Latitude"]), float(s["Longitude"])) for s in app.stops()]
    trips, tried = 0, 0
    while trips < 12:
        a, b = rnd.choice(points), rnd.choice(points)
        a = (a[0] + rnd.gauss(0, 0.001), a[1] + rnd.gauss(0, 0.001))
        if app.km(a, b) < 3:
            continue
        tried += 1
        for mode in ("both", "bus", "rail"):
            out = app.own_route(a, b, mode, 600, 5)
            assert len(out["journeys"]) <= 3
            for j in out["journeys"]:
                check_journey(app, j, a, b, mode)
            signs = [tuple(rides(j)) for j in out["journeys"]]
            assert len(signs) == len(set(signs)), "the same buses in the same order are not offered twice"
            if mode == "both" and out["journeys"]:
                best_both = min(j["duration"] for j in out["journeys"])
                quickest_both = min(j["duration"] for j in app.own_route(a, b, "both", 600, 0)["journeys"])
                for only in ("bus", "rail"):
                    other = app.own_route(a, b, only, 600, 0)
                    # with buses and trains both allowed, the quickest journey is never slower than with only one,
                    # as long as both had the same walk to start with (with nothing in reach, the walk grows)
                    if other["journeys"] and "walkWidened" not in other:
                        assert quickest_both <= min(j["duration"] for j in other["journeys"]) + 60, (a, b, only)
                assert best_both > 0
        trips += 1


def test_route_endpoint_on_the_synthetic_network(planner):
    status, body = call(planner, "/route", **{"from": "1.3521,103.8198", "to": "1.2840,103.8510", "mode": "both"})
    assert status == 200 and body["planner"] == "own"
    for j in body["journeys"]:
        check_journey(planner, j, (1.3521, 103.8198), (1.2840, 103.8510))


def test_network_is_built_once_a_day(planner, monkeypatch):
    first = planner.network()
    assert planner.network() is first
    planner.network_cache["at"] -= planner.TTL + 1
    assert planner.network() is not first


def test_every_period_of_the_day_plans(planner, monkeypatch):
    class Clock(datetime):
        hour_minute = (0, 0)

        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 22, *cls.hour_minute, tzinfo=tz)

    monkeypatch.setattr(planner, "datetime", Clock)
    for hm in ((7, 30), (12, 0), (18, 0), (23, 30)):
        Clock.hour_minute = hm
        assert planner.own_route((1.3521, 103.8198), (1.2840, 103.8510), "both", 600, 5)["journeys"]
