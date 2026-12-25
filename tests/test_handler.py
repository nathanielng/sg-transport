"""The Lambda handler: each route's answers, its checks on what it is sent, and how it reports failures."""
import json
import socket
import urllib.error

import pytest

from conftest import STOPS, call


def test_unknown_path_is_404(app):
    assert call(app, "/nope") == (404, {"error": "not found"})


# ------------------------------------------------------------------ /nearby
def test_nearby_lists_stops_in_range_nearest_first(app, stops):
    status, body = call(app, "/nearby", lat="1.3042", lon="103.8320", radius="0.3")
    assert status == 200
    assert [s["BusStopCode"] for s in body["stops"]] == ["09022", "09023"]
    assert body["stops"][0]["Distance"] <= body["stops"][1]["Distance"]


def test_nearby_radius_is_clamped(app, stops):
    # 0 becomes the 100 m minimum: the stop 90 m away is found, the one 130 m away is not
    status, body = call(app, "/nearby", lat="1.30413", lon="103.83300", radius="0")
    assert status == 200 and [s["BusStopCode"] for s in body["stops"]] == ["09022"]
    # 50 km becomes 5 km: the East Coast stop, 11 km away, is left out
    status, body = call(app, "/nearby", lat="1.3042", lon="103.8320", radius="50")
    assert "83139" not in [s["BusStopCode"] for s in body["stops"]]


@pytest.mark.parametrize("params", [{}, {"lat": "1.3"}, {"lat": "x", "lon": "103.8"},
                                    {"lat": "1.3", "lon": "103.8", "radius": "far"}])
def test_nearby_rejects_bad_numbers_with_400(app, stops, params):
    # a bad radius used to escape the check and come back as a 500
    status, body = call(app, "/nearby", **params)
    assert status == 400 and "error" in body


def test_nearby_radius_nan_uses_the_default(app, stops):
    status, body = call(app, "/nearby", lat="1.3042", lon="103.8320", radius="nan")
    assert status == 200 and {s["BusStopCode"] for s in body["stops"]} == {"09022", "09023"}


# ------------------------------------------------------------------ /arrival
def test_arrival_names_each_buses_destination(app, stops):
    seen = {}

    def fake_lta(path, **q):
        seen.update(path=path, **q)
        return {"BusStopCode": q["BusStopCode"], "Services": [
            {"ServiceNo": "7", "NextBus": {"DestinationCode": "83139", "EstimatedArrival": "2026-12-22T17:30:00+08:00"},
             "NextBus2": {"DestinationCode": "99999"}, "NextBus3": None}]}

    app.lta = fake_lta
    status, body = call(app, "/arrival", busStopCode="09022")
    assert status == 200
    assert seen == {"path": "v3/BusArrival", "BusStopCode": "09022"}
    bus = body["Services"][0]
    assert bus["NextBus"]["Destination"] == "Opp Sch"
    assert "Destination" not in bus["NextBus2"]           # an unknown stop is left unnamed


def test_arrival_still_works_without_stop_names(app):
    def broken():
        raise urllib.error.URLError("down")

    app.stops = broken
    app.lta = lambda path, **q: {"Services": [{"ServiceNo": "7", "NextBus": {"DestinationCode": "83139"}}]}
    status, body = call(app, "/arrival", busStopCode="09022")
    assert status == 200 and body["Services"][0]["NextBus"] == {"DestinationCode": "83139"}


@pytest.mark.parametrize("code", [None, "", "123", "abcde", "090221", "09022&x=1"])
def test_arrival_needs_a_five_digit_code(app, code):
    params = {} if code is None else {"busStopCode": code}
    status, body = call(app, "/arrival", **params)
    assert status == 400 and "five-digit" in body["error"]


# ------------------------------------------------------------------ /search, /stop, /firstlast
def test_search(app, stops):
    status, body = call(app, "/search", q="  bukit timah ")
    assert status == 200 and [s["BusStopCode"] for s in body["stops"]] == ["40189"]
    assert call(app, "/search", q="a")[0] == 400
    assert call(app, "/search")[0] == 400


def test_stop(app, stops):
    status, body = call(app, "/stop", code="83139")
    assert status == 200 and body["Description"] == "Opp Sch" and body["Latitude"] == STOPS[3]["Latitude"]
    assert call(app, "/stop", code="00000") == (404, {"error": "bus stop not found"})
    assert call(app, "/stop")[0] == 400


def test_firstlast(app):
    app.bus_route_rows = lambda: [
        {"ServiceNo": "7", "Direction": 1, "StopSequence": 1, "BusStopCode": "09022", "WD_FirstBus": "0600", "WD_LastBus": "2330",
         "SAT_FirstBus": "0600", "SAT_LastBus": "2330", "SUN_FirstBus": "0630", "SUN_LastBus": "2330"},
        {"ServiceNo": "7", "Direction": 1, "StopSequence": 2, "BusStopCode": "83139", "WD_FirstBus": "0620", "WD_LastBus": "2350",
         "SAT_FirstBus": "0620", "SAT_LastBus": "2350", "SUN_FirstBus": "0650", "SUN_LastBus": "2350"},
    ]
    status, body = call(app, "/firstlast", code="09022")
    assert status == 200 and body == {"services": [["7", "0600", "2330", "0600", "2330", "0630", "2330"]]}
    assert call(app, "/firstlast", code="12345") == (200, {"services": []})
    assert call(app, "/firstlast")[0] == 400


# ------------------------------------------------------------------ /places (OneMap)
def test_places_is_off_without_a_onemap_login(app):
    assert call(app, "/places", q="Orchard") == (503, {"error": "place search is not configured"})
    assert call(app, "/places", q="ab")[0] == 400


def test_places_drops_repeats_and_results_without_a_position(app):
    app.ONEMAP_PARAM = "test"
    app.onemap_get = lambda path, q, timeout=6: {"results": [
        {"SEARCHVAL": "ION ORCHARD", "ADDRESS": "2 ORCHARD TURN", "LATITUDE": "1.30400", "LONGITUDE": "103.83190"},
        {"SEARCHVAL": "ION ORCHARD (CARPARK)", "ADDRESS": "2 ORCHARD TURN", "LATITUDE": "1.30401", "LONGITUDE": "103.83191"},
        {"SEARCHVAL": "NO POSITION", "ADDRESS": "SOMEWHERE"},
        {"ADDRESS": "1 HAVELOCK RD", "LATITUDE": "1.2880", "LONGITUDE": "103.8440"},
    ]}
    status, body = call(app, "/places", q="orchard")
    assert status == 200
    assert body["places"] == [
        {"Name": "ION ORCHARD", "Address": "2 ORCHARD TURN", "Latitude": 1.304, "Longitude": 103.8319},
        {"Name": "1 HAVELOCK RD", "Address": "1 HAVELOCK RD", "Latitude": 1.288, "Longitude": 103.844},
    ]


def test_onemap_logs_in_again_once_when_the_token_is_refused(app):
    calls = []
    app.onemap_token = lambda renew=False: calls.append(renew) or ("new" if renew else "old")

    class Answer:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self, *a):
            return b'{"ok": true}'

    def fake_urlopen(req, timeout):
        if req.get_header("Authorization") == "old":
            raise urllib.error.HTTPError(req.full_url, 401, "expired", {}, None)
        return Answer()

    app.urllib.request.urlopen, original = fake_urlopen, app.urllib.request.urlopen
    try:
        assert app.onemap_get("common/elastic/search", {"searchVal": "x"}) == {"ok": True}
    finally:
        app.urllib.request.urlopen = original
    assert calls == [False, True]


# ------------------------------------------------------------------ /alerts and /crowd
def test_alerts_split_train_and_bus_notices(app):
    app.lta = lambda path, **q: {"value": {"Status": 2, "AffectedSegments": [{"Line": "NSL"}, {"Line": "EWL"}, {"Line": "NSL"}, {}],
                                           "Message": [{"Content": "NSL: no train service between Jurong East and Woodlands."},
                                                       {"Content": "Free bus services are available at designated bus stops."},
                                                       {"Content": "Bus service 7 is diverted."},
                                                       {"Content": ""}]}}
    status, body = call(app, "/alerts")
    assert status == 200
    assert body["disrupted"] is True and body["lines"] == ["EWL", "NSL"]
    # a bus notice is one that talks of bus services or stops and names no train line
    assert body["bus"] == ["Free bus services are available at designated bus stops.", "Bus service 7 is diverted."]
    assert body["train"] == ["NSL: no train service between Jurong East and Woodlands."]


def test_alerts_fall_back_to_the_last_answer_when_lta_fails(app, monkeypatch):
    monkeypatch.setattr(app.time, "sleep", lambda s: None)
    app.lta = lambda path, **q: {"value": {"Status": 1, "Message": []}}
    first = call(app, "/alerts")
    assert first == (200, {"disrupted": False, "lines": [], "train": [], "bus": []})

    def down(path, **q):
        raise TimeoutError("timed out")

    app.lta, app.alerts_cache["at"] = down, 0
    assert call(app, "/alerts") == first
    app.alerts_cache.update(at=0, body=None)
    assert call(app, "/alerts") == (502, {"error": "upstream API error"})


def test_crowd(app):
    asked = []

    def fake_lta(path, **q):
        asked.append(q["TrainLine"])
        return {"value": [{"Station": q["TrainLine"][:2] + "1", "CrowdLevel": "l", "EndTime": "2026-12-22T17:40:00+08:00"}]}

    app.lta = fake_lta
    status, body = call(app, "/crowd", line="EW")
    assert status == 200 and asked == ["EWL", "CGL"]
    assert body == {"stations": {"EW1": "l", "CG1": "l"}, "until": "2026-12-22T17:40:00+08:00"}
    call(app, "/crowd", line="EW")
    assert asked == ["EWL", "CGL"], "a second ask within 5 minutes is answered from the cache"
    assert call(app, "/crowd", line="XX")[0] == 400
    assert call(app, "/crowd")[0] == 400


# ------------------------------------------------------------------ /route checks (the planner itself is in test_planner.py)
@pytest.mark.parametrize("params", [
    {}, {"from": "1.3,103.8"}, {"from": "1.3,103.8", "to": "51.5,-0.1"}, {"from": "1.3,103.8", "to": "1.35,103.9", "walk": "far"},
    {"from": "1.3,103.8", "to": "1.35,103.9", "transfer": "x"},
])
def test_route_rejects_bad_places_and_numbers(app, params):
    status, body = call(app, "/route", **params)
    assert status == 400 and "error" in body


def test_route_rejects_unknown_mode(app):
    status, body = call(app, "/route", **{"from": "1.3,103.8", "to": "1.35,103.9", "mode": "ferry"})
    assert status == 400 and "mode" in body["error"]


def test_route_onemap_is_off_without_a_login(app):
    status, body = call(app, "/route", **{"from": "1.3,103.8", "to": "1.35,103.9", "planner": "onemap"})
    assert status == 503


def test_route_clamps_walk_and_transfer(app):
    got = {}
    app.own_route = lambda a, b, mode, walk, transfer: got.update(walk=walk, transfer=transfer) or {"planner": "own", "journeys": []}
    call(app, "/route", **{"from": "1.3,103.8", "to": "1.35,103.9", "walk": "5", "transfer": "99"})
    assert got == {"walk": 100, "transfer": 30.0}
    call(app, "/route", **{"from": "1.3,103.8", "to": "1.35,103.9", "walk": "99999", "transfer": "-3"})
    assert got == {"walk": 1500, "transfer": 0.0}


def test_onemap_journeys_say_how_long_until_you_set_off(app):
    app.ONEMAP_PARAM = "test"
    now = app.time.time() * 1000
    leg = {"mode": "BUS", "route": "14", "from": {}, "to": {}}
    app.onemap_get = lambda path, q, timeout=6: {"plan": {"itineraries": [
        {"duration": 600, "startTime": now + 300000, "legs": [leg]},
        {"duration": 600, "legs": [dict(leg, startTime=now + 600000)]},
        {"duration": 600, "startTime": now - 5000, "legs": []},
    ]}}
    body = call(app, "/route", **{"from": "1.3,103.8", "to": "1.35,103.9", "planner": "onemap"})[1]
    starts = [j["startsIn"] for j in body["journeys"]]
    assert abs(starts[0] - 300) <= 2 and abs(starts[1] - 600) <= 2 and starts[2] == 0


def test_onemap_route_is_converted_to_our_shape(app):
    app.ONEMAP_PARAM = "test"
    app.onemap_get = lambda path, q, timeout=6: {"plan": {"itineraries": [{
        "duration": 1500, "walkDistance": 420.4, "transfers": 1, "fare": "1.99",
        "legs": [
            {"mode": "WALK", "from": {"name": "Origin", "lat": 1.3, "lon": 103.8}, "to": {"name": "ORCHARD STN", "lat": 1.304, "lon": 103.832, "stopCode": "09022"},
             "startTime": 1000, "endTime": 301000, "duration": 300, "distance": 400, "legGeometry": {"points": "_p~iF~ps|U"}},
            {"mode": "BUS", "routeShortName": "7", "from": {"name": "ORCHARD STN", "lat": 1.304, "lon": 103.832, "stopCode": "09022"},
             "to": {"name": "OPP SCH", "lat": 1.316, "lon": 103.93, "stopCode": "83139"}, "startTime": 421000, "endTime": 1021000,
             "duration": 600, "distance": 11000, "intermediateStops": [
                 {"name": "LUCKY PLAZA", "stopCode": "09048", "lat": 1.3045, "lon": 103.8337}, {"name": "B"}, {}]},
            {"mode": "BUS", "routeShortName": "36", "from": {"name": "A", "stopCode": "EW4"}, "to": {"name": "B", "stopCode": "83139"},
             "startTime": 1021000, "endTime": 1021000, "duration": 0, "distance": 0},
            {"mode": "SUBWAY", "route": "CG", "from": {"name": "TANAH MERAH", "stopCode": "EW4"}, "to": {"name": "EXPO", "stopCode": "CG1"},
             "startTime": 1081000, "endTime": 1381000, "duration": 300, "distance": 2000},
        ]}]}}
    status, body = call(app, "/route", **{"from": "1.3,103.8", "to": "1.35,103.9", "planner": "onemap"})
    assert status == 200 and body["planner"] == "onemap"
    j = body["journeys"][0]
    assert (j["duration"], j["walk"], j["transfers"], j["fare"]) == (1500, 420, 1, "1.99")
    assert j["startsIn"] == 0           # no start time given
    walk, bus, odd, rail = j["legs"]
    assert odd["from"]["code"] == "" and odd["to"]["code"] == "83139"   # a bus leg keeps only real bus stop codes
    assert walk["mode"] == "walk" and walk["wait"] == 0 and walk["path"] == [[38.5, -120.2]]
    assert walk["to"]["code"] == "09022"
    assert bus["mode"] == "bus" and bus["route"] == "7" and bus["wait"] == 120 and bus["stops"] == 4
    assert bus["from"]["code"] == "09022" and bus["to"]["code"] == "83139"
    assert bus["via"][0] == {"name": "LUCKY PLAZA", "lat": 1.3045, "lon": 103.8337, "code": "09048"} and len(bus["via"]) == 3
    assert rail["via"] == [] and "via" not in walk
    assert rail["mode"] == "rail" and rail["route"] == "EW" and rail["wait"] == 60


# ------------------------------------------------------------------ failures
@pytest.mark.parametrize("error", [
    urllib.error.URLError("no route to host"),
    urllib.error.HTTPError("https://example", 503, "busy", {}, None),
    TimeoutError("read timed out"),            # a slow LTA used to come back as a 500, not a 502
    socket.timeout("timed out"),
    ConnectionResetError("reset"),
    json.JSONDecodeError("Expecting value", "<html>", 0),
])
def test_upstream_failures_are_502(app, error):
    def fail():
        raise error

    app.stops = fail
    assert call(app, "/search", q="orchard") == (502, {"error": "upstream API error"})


def test_unexpected_errors_are_500_and_logged(app, capsys):
    def bug():
        raise KeyError("Description")

    app.stops = bug
    assert call(app, "/search", q="orchard") == (500, {"error": "internal server error"})
    assert "KeyError" in capsys.readouterr().err, "the traceback should reach the logs"
