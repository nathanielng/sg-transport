"""Shared fixtures. Everything here runs offline: LTA and OneMap are replaced by fakes or by a synthetic network."""
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tools"), str(ROOT), str(ROOT / "mcp-server")]
sys.dont_write_bytecode = True

import synthetic_network  # noqa: E402


def load_module(path, name):
    """A fresh copy of a module, so one test's changes to its globals never leak into another's."""
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def app(tmp_path, monkeypatch):
    """shared/app.py with its caches in a temp folder and every LTA call refused, so no test reaches the network."""
    monkeypatch.setenv("LTA_API_KEY", "test-key")
    for name in ("ONEMAP_PARAM_PREFIX", "BUS_DATA_BUCKET", "BUS_DATA_FUNCTION"):
        monkeypatch.delenv(name, raising=False)
    module = load_module(ROOT / "shared" / "app.py", "app_under_test")
    module.CACHE = str(tmp_path / "stops.json")
    module.ROUTES_CACHE = str(tmp_path / "routes.json")
    module.SERVICES_CACHE = str(tmp_path / "services.json")

    def no_network(*args, **kwargs):
        raise AssertionError("a test tried to call LTA DataMall")

    module.lta = no_network
    return module


STOPS = [
    {"BusStopCode": "09022", "RoadName": "Orchard Rd", "Description": "Orchard Stn", "Latitude": 1.30413, "Longitude": 103.83220},
    {"BusStopCode": "09023", "RoadName": "Orchard Rd", "Description": "Opp Orchard Stn", "Latitude": 1.30441, "Longitude": 103.83185},
    {"BusStopCode": "40189", "RoadName": "Bt Timah Rd", "Description": "Blk 2 Bef Cwealth Ave", "Latitude": 1.32000, "Longitude": 103.81500},
    {"BusStopCode": "83139", "RoadName": "Upp East Coast Rd", "Description": "Opp Sch", "Latitude": 1.31600, "Longitude": 103.93000},
]


@pytest.fixture
def stops(app):
    """A handful of real-looking stops, served as if from LTA"""
    app.stops = lambda: STOPS
    return STOPS


@pytest.fixture(scope="session")
def synthetic():
    """A smaller made-up network than the benchmark's, so the planner tests stay quick"""
    return synthetic_network.make(seed=3, n_stops=1500, n_services=160)


@pytest.fixture
def planner(app, synthetic):
    """shared/app.py on the synthetic bus network, with the real MRT and LRT lines from bus-index.html"""
    app.fetch_all = lambda path: synthetic[path]
    app.network()
    return app


@pytest.fixture
def transport(app, synthetic):
    """transport_core.Transport over the web app's API code, with made-up data in place of LTA's"""
    import fake_lta
    import transport_core

    fake_lta.set_up(app, synthetic)
    return transport_core.Transport(app)


def call(app, path, **params):
    """Call the Lambda handler as API Gateway would; returns (status, decoded body)"""
    import json

    out = app.lambda_handler({"path": "/api" + path, "queryStringParameters": params or None}, None)
    return out["statusCode"], json.loads(out["body"])
