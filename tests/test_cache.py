"""LTA's lists: fetching every page, and keeping them in /tmp for a day."""
import json
import os
import threading
import time
import urllib.error

import pytest


def test_fetch_all_reads_every_page(app):
    rows = [{"n": i} for i in range(4 * 500 + 123)]
    asked = []

    def fake_lta(path, **q):
        asked.append(q["$skip"])
        return {"value": rows[q["$skip"]:q["$skip"] + 500]}

    app.lta = fake_lta
    assert app.fetch_all("BusStops") == rows
    assert sorted(asked) == [i * 500 for i in range(8)]       # one batch of eight pages was enough


def test_fetch_all_when_the_list_fills_whole_pages(app):
    rows = [{"n": i} for i in range(8 * 500)]                 # exactly eight full pages: a second batch finds them empty
    app.lta = lambda path, **q: {"value": rows[q["$skip"]:q["$skip"] + 500]}
    assert app.fetch_all("BusRoutes") == rows


def test_fetch_all_retries_a_failing_page(app, monkeypatch):
    monkeypatch.setattr(app.time, "sleep", lambda s: None)
    failures = {"left": 2}
    lock = threading.Lock()

    def flaky(path, **q):
        if q["$skip"] == 500:
            with lock:
                if failures["left"]:
                    failures["left"] -= 1
                    raise TimeoutError("slow page")
        size = 500 if q["$skip"] < 1000 else 3 if q["$skip"] == 1000 else 0
        return {"value": [{"n": q["$skip"]}] * size}

    app.lta = flaky
    assert len(app.fetch_all("BusStops")) == 1003
    assert failures["left"] == 0


def test_fetch_all_gives_up_after_three_tries(app, monkeypatch):
    monkeypatch.setattr(app.time, "sleep", lambda s: None)

    def down(path, **q):
        raise urllib.error.URLError("down")

    app.lta = down
    with pytest.raises(urllib.error.URLError):
        app.fetch_all("BusStops")


def test_cached_keeps_a_list_for_a_day(app, tmp_path):
    path = str(tmp_path / "list.json")
    fetches = []
    fetch = lambda: fetches.append(1) or [{"a": len(fetches)}]
    assert app.cached(path, fetch) == [{"a": 1}]
    assert app.cached(path, fetch) == [{"a": 1}] and len(fetches) == 1
    old = time.time() - app.TTL - 10
    os.utime(path, (old, old))
    assert app.cached(path, fetch) == [{"a": 2}], "a list older than a day is fetched again"
    assert not [f for f in os.listdir(tmp_path) if f.endswith(".part")], "no temporary files are left behind"


def test_cached_fetches_again_when_the_file_is_damaged(app, tmp_path):
    # a half-written file used to fail every request until it was a day old
    path = tmp_path / "list.json"
    path.write_text('[{"BusStopCode": "0')
    assert app.cached(str(path), lambda: [{"ok": True}]) == [{"ok": True}]
    assert json.loads(path.read_text()) == [{"ok": True}]


def test_cached_never_shows_half_a_file_to_another_request(app, tmp_path):
    path = str(tmp_path / "list.json")
    big = [{"BusStopCode": f"{i:05d}", "Description": "x" * 50} for i in range(20000)]
    errors = []
    stop = threading.Event()

    def reader():
        while not stop.is_set():
            if os.path.exists(path):
                try:
                    with open(path) as f:
                        json.load(f)
                except ValueError as e:
                    errors.append(e)

    t = threading.Thread(target=reader)
    t.start()
    try:
        for _ in range(5):
            if os.path.exists(path):
                os.utime(path, (0, 0))             # out of date, so the next call writes it again
            app.cached(path, lambda: big)
    finally:
        stop.set()
        t.join()
    assert not errors


def test_stop_lists_use_their_own_cache_files(app, tmp_path):
    app.fetch_all = lambda path: {"BusStops": [{"BusStopCode": "1"}], "BusServices": [{"ServiceNo": "7"}],
                                  "BusRoutes": [{"ServiceNo": "7", "Direction": 1, "StopSequence": 1, "BusStopCode": "1",
                                                 "Distance": 0, "WD_FirstBus": "0600", "Extra": "dropped"}]}[path]
    assert app.stops() == [{"BusStopCode": "1"}]
    assert app.bus_services() == [{"ServiceNo": "7"}]
    route = app.bus_route_rows()[0]
    assert set(route) == set(app.ROUTE_FIELDS) and route["WD_FirstBus"] == "0600" and route["SUN_LastBus"] is None
    assert sorted(os.listdir(tmp_path)) == ["routes.json", "services.json", "stops.json"]
