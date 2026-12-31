"""Pure helpers in shared/app.py: parsing, distances, search, timetables."""
from datetime import datetime

import pytest


def test_decode_polyline_matches_googles_example(app):
    # the worked example in Google's encoded polyline documentation
    assert app.decode_polyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@") == [[38.5, -120.2], [40.7, -120.95], [43.252, -126.453]]
    assert app.decode_polyline("") == []


@pytest.mark.parametrize("code, line", [
    ("NS1", "NS"), ("CG2", "EW"), ("CE1", "CC"), ("SW4", "SK"), ("SE1", "SK"), ("STC", "SK"), ("PW1", "PG"),
    ("PTC", "PG"), ("ns24", "NS"), (" TE22A ", "TE"), ("", ""), (None, ""),
])
def test_line_key(app, code, line):
    assert app.line_key(code) == line


@pytest.mark.parametrize("hh, mm, column", [
    (6, 29, "PM_Offpeak_Freq"), (6, 30, "AM_Peak_Freq"), (8, 30, "AM_Peak_Freq"), (8, 31, "AM_Offpeak_Freq"),
    (16, 59, "AM_Offpeak_Freq"), (17, 0, "PM_Peak_Freq"), (19, 0, "PM_Peak_Freq"), (19, 1, "PM_Offpeak_Freq"),
    (0, 0, "PM_Offpeak_Freq"),
])
def test_period_follows_ltas_four_columns(app, hh, mm, column):
    assert app.period(datetime(2026, 12, 22, hh, mm)) == column


def test_headway(app):
    row = {"AM_Peak_Freq": "06-08", "AM_Offpeak_Freq": "10-12", "PM_Peak_Freq": "08", "PM_Offpeak_Freq": "-"}
    assert app.headway(row, "AM_Peak_Freq") == 7
    assert app.headway(row, "PM_Peak_Freq") == 8
    # runs at other times but not now: a peak-hour service
    assert app.headway(row, "PM_Offpeak_Freq") is None
    # no frequencies at all, or no row: the default
    assert app.headway({"AM_Peak_Freq": "-", "AM_Offpeak_Freq": "", "PM_Peak_Freq": None, "PM_Offpeak_Freq": "0"}, "AM_Peak_Freq") == app.DEFAULT_HEADWAY
    assert app.headway(None, "AM_Peak_Freq") == app.DEFAULT_HEADWAY


def test_two_distance_functions_agree_across_singapore(app):
    a, b = (1.2834, 103.8607), (1.4382, 103.7890)        # Marina Bay to Woodlands, about 18.8 km
    haversine = app.dist(*a, *b)
    assert 18.5 < haversine < 19.2
    assert app.km(a, b) == pytest.approx(haversine, rel=0.005)


def test_walk_seconds(app):
    assert app.walk_seconds(0) == 0
    assert app.walk_seconds(125) == pytest.approx(125 * app.WALK_DETOUR / app.WALK_MPS)


@pytest.mark.parametrize("text, ok", [
    ("1.30,103.83", True), ("1.2,103.6", True), ("1.0,103.8", False), ("1.3,104.5", False), ("1.3", False),
    ("a,b", False), ("1,2,3", False), ("nan,nan", False), ("", False), (None, False),
])
def test_point_accepts_only_singapore(app, text, ok):
    if ok:
        lat, lon = app.point(text)
        assert (lat, lon) == tuple(float(v) for v in text.split(","))
    else:
        with pytest.raises((ValueError, TypeError)):
            app.point(text)


def test_search_matches_short_and_full_forms(app, stops):
    codes = lambda q: [s["BusStopCode"] for s in app.search(q)]
    assert codes("bukit timah") == ["40189"]          # full form of "Bt" in the road name
    assert codes("bt timah") == ["40189"]
    assert codes("commonwealth") == ["40189"]         # "Cwealth" in the description
    assert codes("83139") == ["83139"]
    assert set(codes("orchard")) == {"09022", "09023"}
    assert set(codes("orchrd")) == {"09022", "09023"}       # letters in order, one missing, still match
    assert codes("zzzz") == []
    first = app.search("orchard stn")[0]
    assert set(first) == {"BusStopCode", "RoadName", "Description", "Latitude", "Longitude"}
    assert isinstance(first["Latitude"], float)


def test_search_returns_at_most_30(app):
    app.stops = lambda: [{"BusStopCode": f"{i:05d}", "RoadName": "Orchard Rd", "Description": "Stop",
                          "Latitude": "1.3", "Longitude": "103.8"} for i in range(50)]
    assert len(app.search("orchard")) == 30


def test_build_first_last_prefers_departures_where_a_route_ends(app):
    rows = [
        # service 10 runs A -> B -> A as a loop: at A, show the departing times, not the arriving ones
        {"ServiceNo": "10", "Direction": 1, "StopSequence": 1, "BusStopCode": "A",
         "WD_FirstBus": "0600", "WD_LastBus": "2300", "SAT_FirstBus": "0610", "SAT_LastBus": "2310", "SUN_FirstBus": "0620", "SUN_LastBus": "2320"},
        {"ServiceNo": "10", "Direction": 1, "StopSequence": 2, "BusStopCode": "B",
         "WD_FirstBus": "0615", "WD_LastBus": "2315", "SAT_FirstBus": "0625", "SAT_LastBus": "2325", "SUN_FirstBus": "0635", "SUN_LastBus": "2335"},
        {"ServiceNo": "10", "Direction": 1, "StopSequence": 3, "BusStopCode": "A",
         "WD_FirstBus": "0630", "WD_LastBus": "2330", "SAT_FirstBus": "0640", "SAT_LastBus": "2340", "SUN_FirstBus": "0650", "SUN_LastBus": "2350"},
        # service 20 has two directions through B
        {"ServiceNo": "20", "Direction": 1, "StopSequence": 1, "BusStopCode": "B",
         "WD_FirstBus": "0500", "WD_LastBus": "0000", "SAT_FirstBus": "-", "SAT_LastBus": "-", "SUN_FirstBus": "-", "SUN_LastBus": "-"},
        {"ServiceNo": "20", "Direction": 1, "StopSequence": 2, "BusStopCode": "C",
         "WD_FirstBus": "0510", "WD_LastBus": "0010", "SAT_FirstBus": "-", "SAT_LastBus": "-", "SUN_FirstBus": "-", "SUN_LastBus": "-"},
        {"ServiceNo": "20", "Direction": 2, "StopSequence": 1, "BusStopCode": "C",
         "WD_FirstBus": "0520", "WD_LastBus": "0020", "SAT_FirstBus": "-", "SAT_LastBus": "-", "SUN_FirstBus": "-", "SUN_LastBus": "-"},
        {"ServiceNo": "20", "Direction": 2, "StopSequence": 2, "BusStopCode": "B",
         "WD_FirstBus": "0530", "WD_LastBus": "0030", "SAT_FirstBus": "-", "SAT_LastBus": "-", "SUN_FirstBus": "-", "SUN_LastBus": "-"},
    ]
    out = app.build_first_last(rows)
    assert out["A"] == [["10", "0600", "2300", "0610", "2310", "0620", "2320"]]
    assert out["B"][0] == ["10", "0615", "2315", "0625", "2325", "0635", "2335"]
    # at B, service 20's direction 2 ends there, so only direction 1's departure is shown
    assert [r for r in out["B"] if r[0] == "20"] == [["20", "0500", "0000", "-", "-", "-", "-"]]
    # at C, direction 1 ends and direction 2 starts: the departure wins
    assert out["C"] == [["20", "0520", "0020", "-", "-", "-", "-"]]


def test_rail_data_is_read_from_the_page(app):
    rail = app.rail()
    assert {"NS", "EW", "NE", "CC", "DT", "TE", "BP", "SK", "PG"} <= set(rail["lines"])
    for line, edges in rail["lines"].items():
        for a, b in edges:
            assert a in rail["stations"] and b in rail["stations"], (line, a, b)
    for code, (name, lat, lon) in rail["stations"].items():
        assert 1.2 < lat < 1.5 and 103.6 < lon < 104.1, code
    assert rail["exits"], "the page should carry station exits"


def test_view_converts_positions(app):
    out = app.view({"BusStopCode": "01012", "RoadName": "Victoria St", "Description": "Hotel Grand Pacific",
                    "Latitude": "1.2968", "Longitude": "103.8525", "Extra": "dropped"}, Distance=12)
    assert out == {"BusStopCode": "01012", "RoadName": "Victoria St", "Description": "Hotel Grand Pacific",
                   "Latitude": 1.2968, "Longitude": 103.8525, "Distance": 12}
