"""local_server.py: reading .env, and serving only the page, the icon and the API."""
import json
import threading
import urllib.error
import urllib.request

import pytest

from conftest import ROOT, load_module


@pytest.fixture
def server_module():
    return load_module(ROOT / "local_server.py", "local_server_under_test")


def test_load_env_reads_values_and_lets_the_environment_win(server_module, tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text('# a comment\nLTA_API_KEY="abc123"\nexport ONEMAP_EMAIL=me@example.com\nNOT_A_SETTING\nEMPTY=\nKEEP=from-file\n')
    monkeypatch.delenv("LTA_API_KEY", raising=False)
    monkeypatch.delenv("ONEMAP_EMAIL", raising=False)
    monkeypatch.setenv("KEEP", "from-environment")
    server_module.load_env(env)
    import os

    assert os.environ["LTA_API_KEY"] == "abc123"
    assert os.environ["ONEMAP_EMAIL"] == "me@example.com"
    assert os.environ["KEEP"] == "from-environment"
    assert "NOT_A_SETTING" not in os.environ
    server_module.load_env(tmp_path / "missing.env")        # a missing file is fine


def test_load_app_needs_a_key(server_module, monkeypatch, tmp_path):
    monkeypatch.setattr(server_module, "ROOT", tmp_path)    # no .env here
    (tmp_path / "shared").mkdir()
    monkeypatch.delenv("LTA_API_KEY", raising=False)
    with pytest.raises(SystemExit, match="LTA_API_KEY"):
        server_module.load_app()


class FakeApp:
    def __init__(self):
        self.events = []

    def lambda_handler(self, event, context):
        self.events.append(event)
        return {"statusCode": 200, "body": json.dumps({"ok": True})}


@pytest.fixture
def served(server_module):
    import http.server

    fake = FakeApp()
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), server_module.make_handler(fake))
    thread = threading.Thread(target=lambda: server.serve_forever(poll_interval=0.05), daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}", fake
    server.shutdown()
    server.server_close()


def get(url):
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None

    try:
        with urllib.request.build_opener(NoRedirect).open(url, timeout=5) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


def test_serves_the_page_and_icon(served):
    base, _ = served
    status, headers, body = get(base + "/bus/index.html")
    assert status == 200 and headers["Content-Type"].startswith("text/html") and body == (ROOT / "bus-index.html").read_bytes()
    status, headers, body = get(base + "/bus/apple-touch-icon.png")
    assert status == 200 and headers["Content-Type"] == "image/png" and body[:4] == b"\x89PNG"


def test_root_redirects_to_the_page(served):
    status, headers, _ = get(served[0] + "/")
    assert status == 302 and headers["Location"] == "/bus/index.html"


@pytest.mark.parametrize("path", ["/.env", "/bus/../.env", "/shared/app.py", "/bus-stop-finder.yaml", "/local_server.py", "/bus/", "/bus/%2e%2e/.env"])
def test_nothing_else_is_served(served, path):
    assert get(served[0] + path)[0] == 404


def test_api_calls_go_to_the_lambda_code(served):
    base, fake = served
    status, headers, body = get(base + "/api/nearby?lat=1.3&lon=103.8&radius=0.5")
    assert status == 200 and json.loads(body) == {"ok": True} and headers["Content-Type"] == "application/json"
    assert fake.events[-1] == {"path": "/nearby", "queryStringParameters": {"lat": "1.3", "lon": "103.8", "radius": "0.5"}}


def test_bus_data_is_fetched_at_start_and_a_failure_does_not_stop_the_server(server_module, capsys):
    class App:
        def network(self):
            raise TimeoutError("LTA")

    server_module.warm_up(App())
    assert "tried again when you search" in capsys.readouterr().out
