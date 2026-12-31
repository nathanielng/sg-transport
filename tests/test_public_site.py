"""The public copy on GitHub Pages: its browser code must answer as app.py does, and its build must hold together."""
import base64
import hashlib
import json
import random
import re
import shutil
import subprocess
from datetime import datetime

import pytest

from conftest import ROOT, call, load_module

NODE = shutil.which("node")
needs_node = pytest.mark.skipif(not NODE, reason="Node.js is not installed")
NOW = datetime.fromisoformat("2027-01-06T08:05:00+08:00")


@pytest.fixture
def data():
    return load_module(ROOT / "public-site" / "data.py", "public_data")


@pytest.fixture
def build():
    return load_module(ROOT / "public-site" / "build.py", "public_build")


@pytest.fixture
def busy(planner, monkeypatch):
    """app.py on the made-up network, at a set time, with some of LTA's other fields and untidy values filled in"""
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW.astimezone(tz)
    monkeypatch.setattr(planner, "datetime", Clock)
    monkeypatch.setattr(planner, "ONEMAP_PARAM", "test")
    services, stops, rows = planner.bus_services(), planner.stops(), planner.bus_route_rows()
    for i, s in enumerate(services):
        mine = [r["BusStopCode"] for r in rows if (r["ServiceNo"], r["Direction"]) == (s["ServiceNo"], s["Direction"])]
        s.update(Operator="SBST", Category="TRUNK", OriginCode=mine[0], DestinationCode=mine[-1], LoopDesc="Some Rd " if i % 9 == 0 else "")
        if i % 7 == 0:                         # peak hours only
            s.update(AM_Offpeak_Freq="-", PM_Offpeak_Freq="", PM_Peak_Freq="-", AM_Peak_Freq="07-12")
        if i % 11 == 0:                        # evenings only
            s.update(AM_Peak_Freq="-", AM_Offpeak_Freq="-", PM_Peak_Freq="09")
    for i, s in enumerate(stops):
        s.update(Description=("Blk 2 Bef Cwealth Ave", "Opp Sch", "Bt Timah Stn")[i % 3] + f" {i}", RoadName=("Upp East Coast Rd", "C'wealth Dr")[i % 2])
    for r in rows:
        r.update({f"{d}_{k}Bus": f"{(r['StopSequence'] * 7 + n) % 2400:04d}" for n, d in enumerate(("WD", "SAT", "SUN")) for k in ("First", "Last")})
    planner.bus_services, planner.stops, planner.bus_route_rows = lambda: services, lambda: stops, lambda: rows
    planner.network_cache["net"] = None
    return planner


def ask(folder, paths, token=False, onemap=None, page="/sg-transport/bus/index.html"):
    question = {"data": str(folder), "now": NOW.timestamp() * 1000, "page": page, "token": token, "onemap": onemap or {}, "ask": paths}
    done = subprocess.run([NODE, str(ROOT / "tests" / "public_answers.mjs")], input=json.dumps(question), capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def write(folder, data, app, digits=None):
    (folder / "network.json").write_text(json.dumps(data.network(app, digits)))
    (folder / "firstlast.json").write_text(json.dumps(data.first_last(app)))


def compare(app, folder, paths, **more):
    """Both sides' answers to each path, as pairs. The paths are as the page writes them."""
    theirs = ask(folder, paths, **more)["answers"]
    out = []
    for path, (status, body) in zip(paths, theirs, strict=True):
        name, _, query = path.removeprefix("/api").partition("?")
        out.append((path, call(app, name, **dict(p.split("=", 1) for p in query.split("&"))), (status, body)))
    return out


@needs_node
def test_stops_and_services_match_the_api(busy, data, tmp_path):
    write(tmp_path, data, busy)
    code = busy.stops()[5]["BusStopCode"]
    paths = [f"/api/search?q={q}" for q in ("8", "12", "bus 1", "1a", "x", "bt timah", "bukit timah", "cwlth", "blk 2", "commonwealth drive", "opp sch 13", "00012", "zzzz")]
    paths += ["/api/nearby?lat=1.35&lon=103.85&radius=2", "/api/nearby?lat=1.35&lon=103.85&radius=99", f"/api/stop?code={code}", "/api/stop?code=99999",
              f"/api/firstlast?code={code}", "/api/service?no=8", "/api/service?no=12", "/api/service?no=9999"]
    for path, (status, body), (their_status, theirs) in compare(busy, tmp_path, paths):
        assert their_status == status, path
        if status == 200:
            assert theirs == json.loads(json.dumps(body)), path


@needs_node
@pytest.mark.parametrize("mode", ["both", "bus", "rail"])
def test_our_planner_finds_the_same_journeys(busy, data, tmp_path, mode):
    write(tmp_path, data, busy)
    rnd, paths = random.Random(mode), []
    for i in range(25):
        a, b = ((round(rnd.uniform(1.29, 1.43), 5), round(rnd.uniform(103.7, 103.95), 5)) for _ in "ab")
        if i % 5 == 0:                         # close enough to walk
            b = (round(a[0] + 0.004, 5), a[1])
        paths.append(f"/api/route?from={a[0]},{a[1]}&to={b[0]},{b[1]}&planner=own&mode={mode}&walk={rnd.choice([300, 600, 1200])}&transfer={rnd.choice([0, 5, 12])}")
    found = 0
    for path, (status, body), (their_status, theirs) in compare(busy, tmp_path, paths):
        assert (status, their_status) == (200, 200)
        found += len(body["journeys"])
        assert theirs == json.loads(json.dumps(body)), path
    assert found > (10 if mode == "rail" else 25)      # few places here are a walk from a station


@needs_node
def test_travel_times_to_schools_match(busy, data, tmp_path):
    write(tmp_path, data, busy)
    to = "1.31,103.8;1.38,103.9;1.33,103.75"
    paths = [f"/api/commutes?from=1.35,103.85&to={to}&planner=own&walk=900&leave={leave}" for leave in ("2027-01-06T06:45", "2027-01-06T17:30", "2027-01-06T22:00")]
    for path, (status, body), (their_status, theirs) in compare(busy, tmp_path, paths):
        assert (status, their_status) == (200, 200)
        assert theirs == json.loads(json.dumps(body)), path


START = NOW.timestamp() * 1000 + 240500
ONEMAP = {
    "search": {"results": [
        {"SEARCHVAL": "TOWER", "ADDRESS": "1 ROAD", "LATITUDE": "1.30012", "LONGITUDE": "103.80012"}, {"SEARCHVAL": "TOWER SHOP", "LATITUDE": "1.30013", "LONGITUDE": "103.80013"},
        {"SEARCHVAL": "NOWHERE", "LATITUDE": "NIL", "LONGITUDE": "NIL"}, {"ADDRESS": "2 ROAD", "LATITUDE": "1.4", "LONGITUDE": "103.9"}]},
    "drive": {"route_summary": {"total_time": 1234, "total_distance": 9876}},
    "pt": {"plan": {"itineraries": [
        {"duration": 1800, "walkDistance": 420.5, "transfers": 1, "fare": "1.99", "startTime": START, "legs": [
            {"mode": "WALK", "startTime": START, "endTime": START + 120000, "duration": 120, "distance": 140.4, "from": {"name": "Origin", "lat": 1.3, "lon": 103.8}, "to": {"name": "Stop", "lat": 1.301, "lon": 103.8, "stopCode": "09022"}, "legGeometry": {"points": "_p~iF~ps|U_ulLnnqC_mqNvxq`@"}},
            {"mode": "BUS", "route": "190", "startTime": START + 300000, "endTime": START + 900000, "duration": 600, "distance": 4000, "from": {"name": "Stop", "lat": 1.301, "lon": 103.8, "stopCode": "09022"}, "to": {"name": "Two", "lat": 1.32, "lon": 103.81, "stopCode": "x1"}, "intermediateStops": [{"name": "Mid", "lat": 1.31, "lon": 103.805, "stopCode": "09023"}], "legGeometry": {"points": "gzfGsxxxR"}},
            {"mode": "SUBWAY", "routeShortName": "CG1", "startTime": START + 1000000, "endTime": START + 1800000, "duration": 800, "from": {"name": "EXPO", "stopCode": "CG1"}, "to": {"name": "END", "stopCode": "CG2"}}]},
        {"duration": 900, "legs": [{"mode": "WALK", "duration": 900}]}]}},
}


@needs_node
def test_onemap_answers_are_read_the_same_way(busy, data, tmp_path):
    write(tmp_path, data, busy)
    asked = []

    def onemap_get(path, q, timeout=6):
        asked.append(q)
        return ONEMAP["search" if path.endswith("search") else q["routeType"]]

    busy.onemap_get, busy.onemap_token = onemap_get, lambda renew=False: "x"
    ends = "from=1.35,103.85&to=1.31,103.8"
    paths = ["/api/places?q=tower", f"/api/route?{ends}&planner=onemap&mode=rail&walk=900", f"/api/commutes?{ends}&by=drive", f"/api/commutes?{ends}&leave=2027-01-06T06:45&walk=900"]
    for path, (status, body), (their_status, theirs) in compare(busy, tmp_path, paths, token=True, onemap=ONEMAP):
        assert (status, their_status) == (200, 200), theirs
        assert theirs == json.loads(json.dumps(body)), path
    # and it asks OneMap the same questions, with the token in a header and never in the address
    sent = ask(tmp_path, paths, token=True, onemap=ONEMAP)["sent"]
    assert sent[0]["url"] == "https://www.onemap.gov.sg/api/auth/post/getToken" and "secret" not in sent[0]["url"]
    for theirs, ours in zip(sent[1:], asked, strict=True):
        assert dict(p.split("=") for p in theirs["url"].split("?")[1].replace("%2C", ",").replace("%3A", ":").split("&")) == {k: str(v) for k, v in ours.items()}
        assert theirs["options"]["headers"] == {"Authorization": "a.b.c"} and theirs["options"]["credentials"] == "omit"


@needs_node
def test_without_keys(busy, data, tmp_path):
    write(tmp_path, data, busy, digits=1)
    ends = "from=1.35,103.85&to=1.31,103.8"
    paths = ["/api/places?q=bishan", f"/api/route?{ends}&planner=onemap", f"/api/commutes?{ends}&by=drive", f"/api/commutes?{ends}&leave=2027-01-06T06:45",
             "/api/arrival?busStopCode=00001", "/api/buses?no=8&direction=1", "/api/crowd?line=NS", "/api/alerts"]
    found = ask(tmp_path, paths)
    assert [status for status, _ in found["answers"]] == [503] * len(paths)      # the pages take 503 to mean "not set up"
    assert not found["sent"], "nothing goes to OneMap without a login"
    [[status, body], [postal, _]] = ask(tmp_path, ["/api/places?q=bishan", "/api/places?q=570123"], page="/bus/school-finder.html")["answers"]
    assert status == 200 and body["places"][0]["Name"] == "Bishan MRT" and postal == 503


@pytest.fixture
def site(build, data, busy, tmp_path):
    lists = tmp_path / "lists"
    lists.mkdir()
    write(lists, data, busy, digits=1)
    build.build(tmp_path / "site", lists)
    return tmp_path / "site"


def test_the_site_runs_only_its_own_scripts(site):
    for name in ("index.html", "school-finder.html"):
        html = (site / "bus" / name).read_text(encoding="utf-8")
        policy = re.search(r'http-equiv="Content-Security-Policy" content="([^"]+)"', html)[1]
        rules = {rule.split()[0]: rule.split()[1:] for rule in policy.split("; ")}
        assert rules["connect-src"] == ["'self'", "https://www.onemap.gov.sg"] and rules["default-src"] == rules["form-action"] == ["'none'"]
        assert html.index("Content-Security-Policy") < html.index("<script")
        inline = re.findall(r"<script>(.*?)</script>", html, re.S)
        assert len(inline) == 2
        assert {f"'sha256-{base64.b64encode(hashlib.sha256(code.encode()).digest()).decode()}'" for code in inline} == set(rules["script-src"][1:])
        assert "'unsafe-inline'" not in rules["script-src"] and "unpkg.com" not in html
        assert not re.search(r"\son\w+=[\"']", html), "an inline handler would be blocked"
        scripts = re.findall(r'<script src="([^"]+)"', html)
        assert scripts == ["planner.js", "api.js", "keys.js"] and all((site / "bus" / s).exists() for s in scripts)
        assert (site / "bus" / "leaflet" / "leaflet.js").exists()
    assert 'href="bus/index.html"' in (site / "index.html").read_text(encoding="utf-8")


def test_a_pdf_reader_from_elsewhere_is_replaced(build):
    page = (ROOT / "school-finder" / "school-finder.html").read_text(encoding="utf-8")
    page = page.replace("<script>", '<script>const PDFJS = "https://unpkg.com/pdfjs-dist@4.10.38/legacy/build/";', 1)
    assert "unpkg.com" not in build.app_page(page, "school-finder.html", None)


def test_keys_are_never_stored_or_logged():
    code = "\n".join((ROOT / "public-site" / name).read_text(encoding="utf-8") for name in ("api.js", "planner.js", "keys.js"))
    code = re.sub(r"^\s*//.*$|\s//\s.*$", "", code, flags=re.M)
    assert not re.search(r"sessionStorage|document\.cookie|indexedDB|console\.log", code)
    assert re.findall(r"localStorage\.\w+\((\w+)", code) == ["CLOSED", "CLOSED"], "only that the note was closed"


def test_build_stops_when_a_page_has_changed(build):
    with pytest.raises(SystemExit, match="needs a look"):
        build.patch("<p>something else</p>", build.PATCHES["index.html"], "index.html")


def test_lists_are_used_again_while_fresh(data, monkeypatch):
    monkeypatch.delenv("LTA_API_KEY", raising=False)
    old = lambda days: {"format": data.FORMAT, "made": (data.today() - data.timedelta(days=days)).isoformat()}
    for days in (1, 20):                       # 20 days old, but there is no key to make another
        monkeypatch.setattr(data, "published", lambda site, path, days=days: old(days))
        assert data.bus_lists("https://example.test") == [old(days), old(days)]
    monkeypatch.setattr(data, "published", lambda site, path: None)
    assert data.bus_lists("") == [None, None]


def test_size_of_the_lists(busy, data):
    """The first visit downloads these, compressed"""
    import gzip
    body = json.dumps(data.network(busy), separators=(",", ":")).encode()
    assert len(gzip.compress(body)) < 400_000
