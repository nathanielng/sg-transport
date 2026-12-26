"""The command-line tool, sg_transport.py, with LTA replaced by fakes."""
import json
import os
import time
from datetime import datetime, timedelta, timezone

import pytest

from conftest import ROOT, STOPS, load_module


@pytest.fixture
def cli(monkeypatch, transport):
    monkeypatch.setenv("LTA_API_KEY", "test-key-1234")
    module = load_module(ROOT / "sg_transport.py", "sg_transport_under_test")
    module._transport = transport

    def no_network(*args, **kwargs):
        raise AssertionError("a test tried to reach the network")

    monkeypatch.setattr(module.requests, "get", no_network)
    return module


@pytest.fixture
def few_stops(cli, stops):
    """The command line with conftest's handful of stops in place of the made-up network"""
    return cli


def test_importing_has_no_side_effects(monkeypatch, tmp_path):
    # it used to raise without a key and create data/ in whatever folder it was imported from
    monkeypatch.delenv("LTA_API_KEY", raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: False)
    module = load_module(ROOT / "sg_transport.py", "sg_transport_no_key")
    assert module.LTA_API_KEY is None and module._transport is None
    assert not list(tmp_path.iterdir())
    with pytest.raises(SystemExit, match="LTA_API_KEY"):
        module.require_api_key()


def test_format_arrival_time(cli):
    now = datetime.now(timezone(timedelta(hours=8)))
    assert cli.format_arrival_time((now + timedelta(minutes=5, seconds=30)).isoformat()) == "5 min"
    assert cli.format_arrival_time((now + timedelta(seconds=20)).isoformat()) == "Arriving"
    assert cli.format_arrival_time((now - timedelta(minutes=2)).isoformat()) == "Arriving"
    assert cli.format_arrival_time("") == "N/A"
    assert cli.format_arrival_time(None) == "N/A"
    assert cli.format_arrival_time("not a time") == "N/A"


def test_load_indicator(cli):
    assert cli.get_load_indicator("SEA").endswith("Seats")
    assert cli.get_load_indicator("LSD").endswith("Limited")
    assert cli.get_load_indicator("") == "N/A"
    assert cli.get_load_indicator("XYZ") == "XYZ"


def test_no_cache_fetches_the_lists_again(cli):
    app, calls = cli.transport().app, []
    fetch = app.fetch_all
    app.fetch_all = lambda path: calls.append(path) or fetch(path)
    assert len(cli.get_all_bus_stops()) == 1500
    cli.get_all_bus_stops()
    assert calls == ["BusStops"], "kept in a file for a day"
    cli.get_all_bus_stops(use_cache=False)
    assert calls == ["BusStops"] * 2
    assert time.time() - os.path.getmtime(app.CACHE) < 60


def test_the_old_lists_survive_a_failed_refresh(cli):
    app = cli.transport().app
    cli.get_all_bus_stops()

    def down(path):
        raise TimeoutError("LTA")

    app.fetch_all = down
    with pytest.raises(TimeoutError):
        cli.get_all_bus_stops(use_cache=False)
    assert os.path.getsize(app.CACHE) > 1000


def test_lookups(cli, monkeypatch):
    monkeypatch.setattr(cli, "get_all_bus_stops", lambda use_cache=True: STOPS)
    assert cli.get_bus_stop_by_code("83139")["Description"] == "Opp Sch"
    assert cli.get_bus_stop_by_code("00000") is None
    assert [s["BusStopCode"] for s in cli.search_bus_stops_by_road("orchard")] == ["09022", "09023"]
    near = cli.find_nearby_bus_stops(1.3042, 103.8320, 0.3)
    assert [s["BusStopCode"] for s in near] == ["09022", "09023"] and near[0]["Distance"] <= near[1]["Distance"]


def test_bus_arrivals_and_failure(cli):
    data = cli.get_bus_arrival("00005")
    assert {s["ServiceNo"] for s in data["Services"]} == {"28", "154"}
    assert {s["ServiceNo"] for s in cli.get_bus_arrival("00005", "28")["Services"]} == {"28"}

    def down(*a, **k):
        raise TimeoutError("LTA")

    cli.transport().app.lta = down
    assert cli.get_bus_arrival("00005") is None
    assert cli.get_bus_arrival("not a stop") is None


def test_display_arrivals_handles_missing_buses(cli, monkeypatch, capsys):
    monkeypatch.setattr(cli, "get_bus_stop_by_code", lambda code, use_cache=True: {"Description": "Orchard Stn", "RoadName": "Orchard Rd"})
    soon = (datetime.now(timezone.utc) + timedelta(minutes=3, seconds=30)).isoformat()
    cli.display_bus_arrivals("09022", {"BusStopCode": "09022", "Services": [
        {"ServiceNo": "7", "NextBus": {"EstimatedArrival": soon, "Load": "SEA"}, "NextBus2": None, "NextBus3": {}}]})
    out = capsys.readouterr().out
    assert "Orchard Stn (Orchard Rd)" in out and "3 min" in out and "N/A" in out


@pytest.mark.parametrize("argv, message", [
    (["--lat", "1.3"], "--lat and --lon must be given together"),
    (["--lon", "103.8"], "--lat and --lon must be given together"),
    (["--radius", "0"], "--radius must be greater than 0"),
])
def test_bad_arguments(cli, argv, message, capsys):
    with pytest.raises(SystemExit) as exit_info:
        cli.parse_arguments(argv)
    assert exit_info.value.code == 2 and message in capsys.readouterr().err


def test_main_nearby_with_coordinates(cli, monkeypatch, capsys):
    monkeypatch.setattr(cli, "get_all_bus_stops", lambda use_cache=True: STOPS)
    assert cli.main(["--lat", "1.3042", "--lon", "103.8320", "--radius", "0.3"]) == 0
    out = capsys.readouterr().out
    assert "09022" in out and "83139" not in out


def test_main_detects_location_and_falls_back(cli, monkeypatch, capsys):
    monkeypatch.setattr(cli, "get_all_bus_stops", lambda use_cache=True: STOPS)
    monkeypatch.setattr(cli, "get_current_location", lambda: None)
    monkeypatch.setattr(cli, "get_gps_location", lambda: None)
    assert cli.detect_location(use_gps=True) == cli.DEFAULT_LOCATION
    assert cli.main(["--gps"]) == 0


def test_main_reports_failures_with_an_exit_code(cli, monkeypatch):
    monkeypatch.setattr(cli, "get_bus_arrival", lambda code: None)
    assert cli.main(["--bus-stop", "09022"]) == 1

    def boom(*a, **k):
        raise RuntimeError("cache folder is read-only")

    monkeypatch.setattr(cli, "get_all_bus_stops", boom)
    assert cli.main(["--search-road", "orchard"]) == 1


# ---------------------------------------------------------------- the commands
def run(cli, capsys, *argv):
    code = cli.main(list(argv))
    return code, capsys.readouterr().out


@pytest.mark.parametrize("argv, expected", [
    (["search", "bishan"], ["Bishan MRT", "CC15, NS17"]),
    (["search", "12"], ["12  ", "120", "Stop 00012"]),
    (["arrivals", "00005"], ["00005 Stop 00005", "3 min", "12 min (timetable)", "seats available, double deck, wheelchair accessible"]),
    (["stop", "00005"], ["00005 Stop 00005 (Road)", "Latitude"]),
    (["nearby", "--at", "Orchard MRT", "--radius", "1"], ["within 1.0 km of Orchard MRT", " m  0"]),
    (["nearby", "--lat", "1.3513", "--lon", "103.849"], ["within 0.5 km of 1.3513, 103.849"]),
    (["bus", "12"], ["Bus 12, direction 1", "direction 2"]),
    (["buses", "12", "--direction", "2"], ["Bus 12 to", "Next stop"]),
    (["firstlast", "00005"], ["05:30 - 23:45", "06:00 - 23:45", "none"]),
    (["route", "Bishan", "changi airport", "--mode", "rail"], ["Bishan MRT to Changi Airport MRT", "1. ", "East West Line", "Change to", "our planner"]),
    (["crowd", "north south line"], ["North South Line", "NS17", "high", "until 18:50"]),
    (["alerts"], ["Train disruption on NSL", "- NSL: trains are slower"]),
])
def test_commands(cli, capsys, argv, expected):
    code, out = run(cli, capsys, *argv)
    assert code == 0
    for text in expected:
        assert text in out
    code, as_json = run(cli, capsys, *argv, "--json")
    assert code == 0 and json.loads(as_json)
    assert run(cli, capsys, "--json", *argv)[0] == 0, "--json can come first too"


@pytest.mark.parametrize("argv", [["stop", "99999"], ["arrivals", "123"], ["bus", "999"], ["crowd", "XX"], ["route", "238801", "Bishan"],
                                  ["route", "1.0,100.0", "Bishan"], ["route", "zzqx", "Bishan"]])
def test_commands_that_fail_say_why(cli, capsys, caplog, argv):
    code, out = run(cli, capsys, *argv)
    assert code == 1 and out == "" and caplog.records[-1].levelname == "ERROR" and len(caplog.records[-1].getMessage()) > 10


def test_json_needs_a_command(cli, capsys):
    with pytest.raises(SystemExit):
        cli.main(["--json"])
    assert "--json needs a command" in capsys.readouterr().err


def test_the_older_options_print_what_they_did(cli, capsys):
    assert "Bus Stop: 00005 - Stop 00005 (Road)" in run(cli, capsys, "--bus-stop", "00005")[1]
    assert "Code:        00005" in run(cli, capsys, "-s", "00005")[1]
    assert "(1500 found)" in run(cli, capsys, "--search-road", "road")[1]
