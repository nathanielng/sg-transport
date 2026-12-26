"""Finding a bus service by its number, its route, and where its buses are. LTA is replaced by a simulated one that, like the
real one, only answers for a stop at a time and only knows the next three buses."""
import random
import urllib.error
from datetime import datetime, timedelta

import pytest

from conftest import call

KM = 1 / 110.57              # one kilometre, in degrees of latitude


def service(no, direction=1, origin="10001", destination="10009", loop="", **more):
    return {"ServiceNo": no, "Operator": "SBST", "Direction": direction, "Category": "TRUNK", "OriginCode": origin,
            "DestinationCode": destination, "LoopDesc": loop, **more}


def rows(no, direction, codes):
    return [{"ServiceNo": no, "Direction": direction, "StopSequence": i + 1, "BusStopCode": c, "Distance": i} for i, c in enumerate(codes)]


def line(prefix, n, lon=103.8, step=1.0):
    """n stops due north of each other, `step` km apart"""
    return [{"BusStopCode": f"{prefix}{i:02d}", "RoadName": "North Rd", "Description": f"Stop {prefix}{i:02d}",
             "Latitude": 1.25 + i * step * KM, "Longitude": lon} for i in range(1, n + 1)]


STOPS = line("100", 21) + line("200", 21, lon=103.801)      # 200xx: the other side of the same road
OUT = [s["BusStopCode"] for s in STOPS[:21]]
BACK = [s["BusStopCode"] for s in STOPS[21:]][::-1]


@pytest.fixture
def buses(app):
    app.stops = lambda: STOPS
    app.bus_services = lambda: [
        service("80"), service("8", 1, OUT[0], OUT[-1]), service("8", 2, BACK[0], BACK[-1]), service("8A"), service("123"),
        service("117M", 1, OUT[0], OUT[0], "Stop 10003"), service("400e"), service("CT8"), service("981"), service("12")]
    app.bus_route_rows = lambda: (rows("8", 1, OUT)[::-1] + rows("8", 2, BACK) + rows("400e", 1, OUT[:5])
                                  + rows("117M", 1, OUT[:3] + BACK[-3:] + OUT[:1]))
    return app


# ------------------------------------------------------------------ /search
def numbers(app, q):
    status, body = call(app, "/search", q=q)
    assert status == 200
    return [s["ServiceNo"] for s in body["services"]]


@pytest.mark.parametrize("q", ["117M", "117m", " 117m ", "bus 117m", "Bus117M", "117 m", "svc 117M", "service 117M"])
def test_a_bus_number_is_found_however_it_is_typed(buses, q):
    assert numbers(buses, q) == ["117M"]


def test_the_number_itself_comes_first_then_its_variants(buses):
    assert numbers(buses, "8") == ["8", "8A", "80"]          # not 981, and not CT8
    assert numbers(buses, "ct8") == ["CT8"]
    assert numbers(buses, "400E") == ["400e"]


def test_unfinished_numbers_offer_what_starts_with_them(buses):
    assert numbers(buses, "12") == ["12", "123"]
    assert numbers(buses, "11") == ["117M"]


@pytest.mark.parametrize("q", ["10001", "238801", "Blk 8", "8 Orchard Rd", "NS1", "orchard", "bus stop", "999"])
def test_other_searches_find_no_services(buses, q):
    assert numbers(buses, q) == []


def test_stop_search_is_as_it_was(buses):
    body = call(buses, "/search", q="10001")[1]
    assert [s["BusStopCode"] for s in body["stops"]] == ["10001"]
    assert len(call(buses, "/search", q="north road")[1]["stops"]) == 30
    assert call(buses, "/search", q="8")[1]["stops"] == []    # one digit is in the code of thousands of stops
    assert call(buses, "/search", q="a")[0] == 400


def test_services_say_where_they_go(buses):
    found = {s["ServiceNo"]: s for q in ("8", "117M") for s in call(buses, "/search", q=q)[1]["services"]}
    assert found["8"] == {"ServiceNo": "8", "From": "Stop 10001", "To": "Stop 10021", "Loop": "", "BothWays": True, "exact": True}
    assert found["117M"]["Loop"] == "Stop 10003" and not found["117M"]["BothWays"]
    assert found["80"]["exact"] is False


def test_stops_are_still_found_when_the_service_list_is_not(buses):
    def down():
        raise urllib.error.URLError("down")

    buses.bus_services = down
    status, body = call(buses, "/search", q="100")
    assert status == 200 and body["services"] == [] and body["stops"]


# ------------------------------------------------------------------ /service
def test_service_lists_each_directions_stops_in_order(buses):
    status, body = call(buses, "/service", no="8")
    assert status == 200 and body["Operator"] == "SBST"
    assert [[s["BusStopCode"] for s in d["stops"]] for d in body["directions"]] == [OUT, BACK]
    assert [d["direction"] for d in body["directions"]] == [1, 2]


def test_service_keeps_ltas_spelling_and_works_without_the_service_list(buses):
    def down():
        raise urllib.error.URLError("down")

    buses.bus_services = down
    status, body = call(buses, "/service", no="400E")
    assert status == 200 and body["ServiceNo"] == "400e" and len(body["directions"][0]["stops"]) == 5


def test_unknown_services(buses):
    assert call(buses, "/service", no="999")[0] == call(buses, "/buses", no="999")[0] == 404
    assert call(buses, "/buses", no="400e", direction="2")[0] == 404
    assert call(buses, "/service")[0] == call(buses, "/buses")[0] == call(buses, "/buses", no="8", direction="x")[0] == 400


# ------------------------------------------------------------------ /buses
class Road:
    """Buses at known places on known routes, asked for a stop at a time"""

    def __init__(self, app, trips, kmh=18, tracked=lambda bus: True):
        self.app, self.trips, self.kmh, self.tracked, self.asked, self.down = app, trips, kmh, tracked, [], set()
        app.lta = self.lta
        self.now = datetime.now(app.SG)

    def lta(self, path, BusStopCode, ServiceNo):
        assert path == "v3/BusArrival"
        self.asked.append(BusStopCode)
        if BusStopCode in self.down:
            raise urllib.error.URLError("down")
        _, known = self.app.service_routes()
        coming = []
        for codes, where in self.trips:
            at = [(known[c]["Latitude"], known[c]["Longitude"]) for c in codes]
            along = [0]
            for a, b in zip(at, at[1:]):
                along.append(along[-1] + self.app.km(a, b))
            for here in where:
                visits = [i for i, c in enumerate(codes) if c == BusStopCode]
                # as LTA: buses that have not set off are listed too, and the last stop lists no arrivals
                for visit, i in enumerate(visits, 1):
                    if along[i] <= here or i == len(codes) - 1:
                        continue
                    leg = max((j for j in range(len(along)) if along[j] <= max(here, 0)), default=0)
                    t = (max(here, 0) - along[leg]) / (along[leg + 1] - along[leg] or 1)
                    lat, lon = (at[leg][k] + t * (at[leg + 1][k] - at[leg][k]) for k in (0, 1))
                    live = self.tracked(here) and here >= 0
                    coming.append((along[i] - here, {
                        "OriginCode": codes[0], "DestinationCode": codes[-1], "VisitNumber": str(visit), "Load": "SEA", "Type": "DD", "Feature": "WAB",
                        "Monitored": int(live), "Latitude": str(lat) if live else "0", "Longitude": str(lon) if live else "0",
                        "EstimatedArrival": (self.now + timedelta(hours=(along[i] - here) / self.kmh)).isoformat(timespec="seconds")}))
        coming.sort(key=lambda c: c[0])
        nothing = {"EstimatedArrival": "", "Latitude": "", "Longitude": "", "Load": "", "Monitored": 0, "VisitNumber": ""}
        three = [b for _, b in coming[:3]] + [nothing] * 3
        return {"Services": [{"ServiceNo": ServiceNo, "NextBus": three[0], "NextBus2": three[1], "NextBus3": three[2]}] if coming else []}


def look(app, no="8", direction="1"):
    status, body = call(app, "/buses", no=no, direction=direction)
    assert status == 200
    return body


def test_each_bus_is_shown_once_and_where_it_is(buses):
    where = [0.5, 3.3, 7.2, 10.9, 15.6, 18.4]
    road = Road(buses, [(OUT, where)])
    body = look(buses)
    assert [b["next"] for b in body["buses"]] == [1, 4, 8, 11, 16, 19]
    assert [round((b["Latitude"] - STOPS[0]["Latitude"]) / KM, 1) for b in body["buses"]] == where
    assert body["due"] and not body["unplaced"] and not body["partial"] and body["age"] == 0
    assert body["buses"][0]["Load"] == "SEA" and "along" not in body["buses"][0]
    assert len(road.asked) <= buses.STOPS_ASKED and OUT[-1] not in road.asked


def test_two_buses_running_together_are_two(buses):
    Road(buses, [(OUT, [7.2, 7.35, 12.0])])
    assert len(look(buses)["buses"]) == 3


def test_buses_going_the_other_way_are_not_mixed_in(buses):
    # both directions use the very same stops
    buses.bus_route_rows = lambda: rows("8", 1, OUT) + rows("8", 2, OUT[::-1])
    Road(buses, [(OUT, [3.3, 9.2]), (OUT[::-1], [5.5, 6.5, 14.2])])
    assert [b["next"] for b in look(buses)["buses"]] == [4, 10]
    assert [b["next"] for b in look(buses, direction="2")["buses"]] == [6, 7, 15]


def test_a_loop_on_one_road_puts_buses_on_the_right_side(buses):
    loop = OUT[:12] + OUT[:11][::-1]                          # up the road and back by the same stops
    buses.bus_route_rows = lambda: rows("117M", 1, loop)
    Road(buses, [(loop, [2.4, 8.5, 13.3, 19.7])])
    assert [b["next"] for b in look(buses, "117M")["buses"]] == [3, 9, 14, 20]


def test_timetable_only_buses_are_never_placed(buses):
    Road(buses, [(OUT, [3.3, 9.2])], tracked=lambda here: here > 5)
    body = look(buses)
    assert [b["next"] for b in body["buses"]] == [10] and body["unplaced"]


def test_buses_that_have_not_set_off_are_no_cause_for_a_warning(buses):
    Road(buses, [(OUT, [9.2, -2, -5])])
    body = look(buses)
    assert len(body["buses"]) == 1 and not body["unplaced"]
    buses.buses_cache.clear()
    Road(buses, [(OUT, [-2])])
    assert look(buses) == {"buses": [], "due": True, "unplaced": False, "partial": False, "age": 0}


def test_no_service_at_this_hour(buses):
    Road(buses, [])
    body = look(buses)
    assert body["buses"] == [] and not body["due"]


def test_a_bus_far_from_the_route_is_not_put_on_it(buses):
    road = Road(buses, [(OUT, [9.2])])
    answer = road.lta

    def elsewhere(path, **q):
        out = answer(path, **q)
        for s in out["Services"]:
            s["NextBus"] = dict(s["NextBus"], Longitude="103.85")
        return out

    buses.lta = elsewhere
    assert look(buses)["buses"] == [] and look(buses)["unplaced"]


def test_one_silent_stop_is_said_and_all_silent_is_an_error(buses):
    road = Road(buses, [(OUT, [3.3, 9.2, 15.0])])
    road.down = {OUT[4]}
    body = look(buses)
    assert body["partial"] and len(body["buses"]) == 3        # the next stop asked knows of that bus too
    buses.buses_cache.clear()
    road.down = set(OUT)
    assert call(buses, "/buses", no="8")[0] == 502


def test_lta_is_not_asked_again_at_once(buses):
    road = Road(buses, [(OUT, [3.3])])
    look(buses)
    asked = len(road.asked)
    look(buses)
    assert len(road.asked) == asked
    look(buses, direction="2")
    assert len(road.asked) > asked
    buses.buses_cache[("8", 1)]["at"] -= 20
    look(buses)
    assert len(road.asked) > asked * 2


def test_every_bus_is_found_on_a_whole_network(planner):
    """On the made-up network, with a bus about every 10 minutes and uneven gaps"""
    rnd = random.Random(1)
    found, _ = planner.service_routes()
    true = seen = wrong = 0
    for no in sorted(found)[:60]:
        codes, back = found[no][1], found[no][2]
        _, at, along = planner.ask_at(codes, set(back))
        trips = []
        for way in (codes, back):
            here, where = rnd.uniform(0, 3), []
            while here < along[-2]:
                where.append(here)
                here += rnd.uniform(1.5, 4.5)
            trips.append((way, where))
        Road(planner, trips)
        got = [b["next"] for b in look(planner, no)["buses"]]
        want = [next(i for i, a in enumerate(along) if a > here) for here in trips[0][1]]
        true += len(want)
        seen += sum(min(got.count(i), want.count(i)) for i in set(want))
        wrong += sum(max(0, got.count(i) - want.count(i)) for i in set(got))
    assert true > 150
    assert seen / true > 0.95 and wrong / true < 0.05, (true, seen, wrong)
