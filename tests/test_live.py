"""Live checks against LTA DataMall, including the journey planner on LTA's real bus network.
They run only when LTA_API_KEY is set (in .env or the environment):  python -m pytest -m live
The real bus lists are cached for a day in the temp folder, as in tools/bench_route.py."""
import os
import random
import tempfile
from pathlib import Path

import pytest

from conftest import ROOT, load_module

pytestmark = pytest.mark.live
CACHE_DIR = Path(tempfile.gettempdir()) / "sg-transport-bench"     # shared with tools/bench_route.py --real


@pytest.fixture(scope="module")
def real_app():
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    key = os.getenv("LTA_API_KEY")
    if not key or key == "your_actual_api_key_here":
        pytest.skip("LTA_API_KEY is not set: live tests against LTA DataMall are skipped")
    module = load_module(ROOT / "shared" / "app.py", "app_live")
    module.KEY = key
    CACHE_DIR.mkdir(exist_ok=True)
    module.CACHE = str(CACHE_DIR / "stops.json")
    module.ROUTES_CACHE = str(CACHE_DIR / "routes.json")
    module.SERVICES_CACHE = str(CACHE_DIR / "services.json")
    return module


def test_real_bus_lists_look_complete(real_app):
    stops, rows, services = real_app.stops(), real_app.bus_route_rows(), real_app.bus_services()
    assert len(stops) > 4500, "Singapore has about 5,000 bus stops"
    assert len(rows) > 20000 and len(services) > 400
    assert {"BusStopCode", "RoadName", "Description", "Latitude", "Longitude"} <= set(stops[0])


def test_real_arrivals_and_search(real_app):
    found = real_app.search("orchard stn")
    assert found, "searching Orchard Stn should find stops"
    code = found[0]["BusStopCode"]
    status = real_app.lambda_handler({"path": "/api/arrival", "queryStringParameters": {"busStopCode": code}}, None)["statusCode"]
    assert status == 200


def test_real_alerts(real_app):
    body = real_app.train_alerts()
    assert set(body) == {"disrupted", "lines", "train", "bus"}


def test_planner_on_real_data(real_app):
    """The journey planner on LTA's real bus routes and frequencies, with the real MRT and LRT lines."""
    net = real_app.network()
    assert len(net["patterns"]) > 400
    trips = {
        "Orchard to Tampines": ((1.3040, 103.8320), (1.3530, 103.9450)),
        "Jurong East to Raffles Place": ((1.3330, 103.7420), (1.2840, 103.8510)),
        "Woodlands to Bishan": ((1.4370, 103.7860), (1.3510, 103.8480)),
        "Punggol to Changi Airport": ((1.4050, 103.9020), (1.3570, 103.9880)),
    }
    for name, (a, b) in trips.items():
        for mode in ("both", "bus", "rail"):
            out = real_app.own_route(a, b, mode, 600, 5)
            assert out["journeys"], f"{name} by {mode}: no journey"
            for j in out["journeys"]:
                assert j["duration"] == sum(l["duration"] + l["wait"] for l in j["legs"])
                assert 5 * 60 < j["duration"] < 3 * 3600, f"{name} by {mode}: {j['duration']} s is not believable"
                assert all(x["to"] == y["from"] for x, y in zip(j["legs"], j["legs"][1:]))


def test_planner_speed_on_real_data(real_app):
    """The README quotes a median of about 70 ms on one core; allow generous slack for slower machines."""
    import statistics
    import time

    rnd = random.Random(7)
    points = [(float(s["Latitude"]), float(s["Longitude"])) for s in real_app.stops() if float(s["Latitude"])]
    times = []
    while len(times) < 20:
        a, b = rnd.choice(points), rnd.choice(points)
        if real_app.km(a, b) < 3:
            continue
        start = time.perf_counter()
        real_app.own_route(a, b, "both", 600, 5)
        times.append(time.perf_counter() - start)
    assert statistics.median(times) < 1.0
