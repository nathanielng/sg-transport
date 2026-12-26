"""transport_core.py: what the command line and the MCP servers share."""
import pytest

import transport_core
from conftest import call
from transport_core import TransportError


def test_answers_are_the_web_apps(app, transport):
    """The same stops, times and journeys as the API gives the page"""
    _, page = call(app, "/service", no="12")
    ours = transport.service("12")
    assert [[s["code"] for s in d["stops"]] for d in ours["directions"]] == [[s["BusStopCode"] for s in d["stops"]] for d in page["directions"]]
    a, b = transport.locate("Bishan"), transport.locate("Changi Airport")
    _, page = call(app, "/route", **{"from": f"{a['lat']},{a['lon']}", "to": f"{b['lat']},{b['lon']}"})
    ours = transport.journey("Bishan", "Changi Airport")
    assert [j["minutes"] for j in ours["journeys"]] == [round(j["duration"] / 60) for j in page["journeys"]]
    assert "path" not in str(ours), "the map lines are left out"


@pytest.mark.parametrize("text, name, kind", [
    ("bt panjang mrt", "Bukit Panjang MRT", "station"),
    ("Bukit Panjang LRT", "Bukit Panjang LRT", "station"),
    ("ns17", "Bishan MRT", "station"),
    ("00005", "Stop 00005", "stop"),
    ("stop 00005", "Stop 00005", "stop"),
    ("1.35, 103.85", "1.35000, 103.85000", "point"),
    ("chang", "Changi Airport MRT", "station"),
])
def test_locate(transport, text, name, kind):
    found = transport.locate(text)
    assert (found["name"], found["kind"]) == (name, kind)


@pytest.mark.parametrize("text, says", [("", "a place is needed"), ("48.85, 2.35", "not in Singapore"), ("99999", "not found"),
                                        ("238801", "OneMap login"), ("qqqq zzzz", "nothing found")])
def test_locate_says_what_is_wrong(transport, text, says):
    with pytest.raises(TransportError, match=says):
        transport.locate(text)


@pytest.fixture
def with_onemap(transport):
    app = transport.app
    app.ONEMAP_PARAM = "test"
    app.places = lambda q: [{"Name": "ION ORCHARD", "Address": "2 ORCHARD TURN", "Latitude": 1.304, "Longitude": 103.832},
                            {"Name": "ANOTHER", "Address": "", "Latitude": 1.31, "Longitude": 103.84}]
    return transport


def test_places_come_from_onemap_when_it_is_set_up(with_onemap):
    found = with_onemap.locate("238801")
    assert found == {"name": "ION ORCHARD", "kind": "place", "code": "", "lat": 1.304, "lon": 103.832, "others": ["ANOTHER"]}
    assert with_onemap.locate("orchard")["name"] == "Orchard MRT", "a station's own name comes first"
    assert with_onemap.search("ion orchard")["places"][0]["name"] == "ION ORCHARD"


def test_a_failing_onemap_does_not_hide_the_rest(with_onemap):
    def down(q):
        raise TimeoutError("OneMap")

    with_onemap.app.places = down
    found = with_onemap.search("bishan")
    assert found["stations"] and "did not answer" in found["note"]
    with pytest.raises(TransportError, match="did not answer"):
        with_onemap.locate("238801")


def test_both_planners_in_one_list(with_onemap):
    app = with_onemap.app
    own = with_onemap.journey("Bishan", "Changi Airport", planner="own", mode="rail")
    raw = app.own_route((1.3513, 103.84925), (1.35747, 103.98789), "rail", 600, 5)["journeys"][0]
    app.onemap_route = lambda *a: {"planner": "onemap", "journeys": [{**raw, "fare": "1.99", "startsIn": 120}]}
    both = with_onemap.journey("Bishan", "Changi Airport", planner="both", mode="rail")
    assert len(both["journeys"]) == len(own["journeys"]), "the one they agree on is given once"
    shared = [j for j in both["journeys"] if len(j["found_by"]) == 2]
    assert len(shared) == 1 and shared[0]["fare"] == "1.99" and shared[0]["leave_in_minutes"] == 2
    assert with_onemap.journey("Bishan", "Changi Airport", mode="rail")["journeys"][0]["found_by"] == ["OneMap"], "auto uses OneMap"

    def down(*a):
        raise TimeoutError("OneMap")

    app.onemap_route = down
    both = with_onemap.journey("Bishan", "Changi Airport", planner="both", mode="rail")
    assert both["journeys"] and any("OneMap did not answer" in n for n in both["notes"])
    with pytest.raises(TransportError, match="did not answer"):
        with_onemap.journey("Bishan", "Changi Airport", planner="onemap")


def test_without_onemap_it_says_whose_journeys_these_are(transport):
    for planner in ("auto", "both"):
        assert "our planner only" in transport.journey("Bishan", "Orchard", planner=planner)["notes"][0]
    with pytest.raises(TransportError, match="not configured"):
        transport.journey("Bishan", "Orchard", planner="onemap")


def test_live_buses(transport):
    found = transport.live_buses("12")
    assert [d["direction"] for d in found["directions"]] == [1, 2]
    assert found["directions"][0]["buses"][0]["next_stop"]["code"]
    with pytest.raises(TransportError, match="no direction 3"):
        transport.live_buses("12", 3)


def test_lta_not_answering(transport):
    def down(*a, **k):
        raise TimeoutError("LTA")

    transport.app.lta = transport.app.fetch_all = down
    for ask in (lambda: transport.arrivals("00005"), lambda: transport.crowd("NS"), lambda: transport.nearby(1.3, 103.8), lambda: transport.service("12")):
        with pytest.raises(TransportError, match="did not answer"):
            ask()


def test_nothing_reaches_stdout(transport, capsys):
    """The local MCP server's stdout is for the protocol only"""
    transport.app.print("a message for Lambda's log")
    assert capsys.readouterr().out == ""


def test_every_line_has_a_name(app):
    assert set(transport_core.LINE_NAMES) == set(app.CROWD_LINES) == set(app.rail()["lines"])
