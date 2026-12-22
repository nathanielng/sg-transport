"""The command-line tool, sg_transport.py, with LTA replaced by fakes."""
import json
from datetime import datetime, timedelta, timezone

import pytest

from conftest import ROOT, STOPS, load_module


@pytest.fixture
def cli(monkeypatch, tmp_path):
    monkeypatch.setenv("LTA_API_KEY", "test-key-1234")
    module = load_module(ROOT / "sg_transport.py", "sg_transport_under_test")
    module.DATA_DIR = tmp_path / "data"
    module.CACHE_FILE = module.DATA_DIR / "bus_stops_cache.json"

    def no_network(*args, **kwargs):
        raise AssertionError("a test tried to reach the network")

    monkeypatch.setattr(module.requests, "get", no_network)
    return module


def test_importing_has_no_side_effects(monkeypatch, tmp_path):
    # it used to raise without a key and create data/ in whatever folder it was imported from
    monkeypatch.delenv("LTA_API_KEY", raising=False)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: False)
    module = load_module(ROOT / "sg_transport.py", "sg_transport_no_key")
    assert module.LTA_API_KEY is None
    assert not (tmp_path / "data").exists()
    assert module.DATA_DIR == ROOT / "data"
    with pytest.raises(SystemExit, match="LTA_API_KEY"):
        module.require_api_key()


def test_haversine(cli):
    assert cli.haversine_distance(1.3, 103.8, 1.3, 103.8) == 0
    assert cli.haversine_distance(1.2834, 103.8607, 1.4382, 103.7890) == pytest.approx(18.9, abs=0.3)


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


class FakeResponse:
    def __init__(self, payload, status=200):
        self.payload, self.status_code = payload, status

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests

            raise requests.HTTPError(f"{self.status_code}")

    def json(self):
        return self.payload


def test_fetch_all_stops_pages_through_and_sets_a_timeout(cli, monkeypatch):
    calls = []

    def fake_get(url, headers=None, params=None, timeout=None):
        calls.append((url, headers, params, timeout))
        skip = params["$skip"]
        return FakeResponse({"value": STOPS[skip:skip + 2]})

    monkeypatch.setattr(cli.requests, "get", fake_get)
    assert cli.fetch_all_bus_stops_from_api() == STOPS
    assert [c[2]["$skip"] for c in calls] == [0, 2, 4]
    assert all(c[3] == cli.REQUEST_TIMEOUT for c in calls), "every request has a timeout, so a stalled one cannot hang the tool"
    assert calls[0][0].endswith("/BusStops") and calls[0][1] == {"AccountKey": "test-key-1234"}


def test_cache_round_trip_and_expiry(cli, monkeypatch):
    calls = []
    monkeypatch.setattr(cli, "fetch_all_bus_stops_from_api", lambda: calls.append(1) or STOPS)
    assert cli.get_all_bus_stops() == STOPS
    assert cli.CACHE_FILE.exists() and not list(cli.DATA_DIR.glob("*.part"))
    assert cli.get_all_bus_stops() == STOPS and len(calls) == 1
    data = json.loads(cli.CACHE_FILE.read_text())
    data["cached_at"] = (datetime.now() - timedelta(hours=25)).isoformat()
    cli.CACHE_FILE.write_text(json.dumps(data))
    assert cli.get_all_bus_stops() == STOPS and len(calls) == 2
    assert cli.get_all_bus_stops(use_cache=False) == STOPS and len(calls) == 3
    cli.CACHE_FILE.write_text("{broken")
    assert not cli.is_cache_valid()


def test_lookups(cli, monkeypatch):
    monkeypatch.setattr(cli, "get_all_bus_stops", lambda use_cache=True: STOPS)
    assert cli.get_bus_stop_by_code("83139")["Description"] == "Opp Sch"
    assert cli.get_bus_stop_by_code("00000") is None
    assert [s["BusStopCode"] for s in cli.search_bus_stops_by_road("orchard")] == ["09022", "09023"]
    near = cli.find_nearby_bus_stops(1.3042, 103.8320, 0.3)
    assert [s["BusStopCode"] for s in near] == ["09022", "09023"] and near[0]["Distance"] <= near[1]["Distance"]


def test_bus_arrival_request_and_failure(cli, monkeypatch):
    import requests

    seen = {}

    def fake_get(url, headers=None, params=None, timeout=None):
        seen.update(url=url, params=params, timeout=timeout)
        return FakeResponse({"Services": []})

    monkeypatch.setattr(cli.requests, "get", fake_get)
    assert cli.get_bus_arrival("09022", "7") == {"Services": []}
    assert seen["url"].endswith("/v3/BusArrival") and seen["params"] == {"BusStopCode": "09022", "ServiceNo": "7"}
    assert seen["timeout"] == cli.REQUEST_TIMEOUT

    def down(*a, **k):
        raise requests.ConnectionError("down")

    monkeypatch.setattr(cli.requests, "get", down)
    assert cli.get_bus_arrival("09022") is None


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
