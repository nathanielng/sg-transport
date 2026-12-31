"""The school finder: travel times to many places (/commutes), and the script that makes its list of schools."""
import json
import re
import urllib.error

import pytest

from conftest import ROOT, call, load_module

HOME = "1.3000,103.8000"
MORNING = "2027-01-06T06:45"          # a Wednesday


def itinerary(seconds, starts=None, mode="BUS"):
    spot = {"name": "A", "lat": 1.3, "lon": 103.8, "stopCode": "10009"}
    return {"duration": seconds, "startTime": starts, "walkDistance": 100, "transfers": 0,
            "legs": [{"mode": mode, "route": "14", "from": spot, "to": spot, "duration": seconds, "startTime": starts, "endTime": None}]}


@pytest.fixture
def onemap(app):
    """OneMap with a login, answering /route by the longitude of the destination. Collects what it was asked."""
    app.ONEMAP_PARAM = "on"
    app.onemap_token = lambda renew=False: "token"
    asked = []

    def get(path, q, timeout=6):
        asked.append(q)
        lon = float(q["end"].split(",")[1])
        if lon == 103.9:
            raise urllib.error.URLError("busy")
        if lon == 103.95:
            return {"error": "no route"}
        return {"plan": {"itineraries": [itinerary(1800), itinerary(round(lon * 10))]}}

    app.onemap_get = get
    app.asked = asked
    return app


def test_commutes_are_in_order_and_for_the_time_asked(onemap):
    status, body = call(onemap, "/commutes", **{"from": HOME, "to": "1.31,103.81;1.32,103.82", "leave": MORNING})
    assert status == 200 and body["planner"] == "onemap" and body["leave"] == MORNING
    assert [c["duration"] for c in body["commutes"]] == [1038, 1038]          # the quicker of the two itineraries
    assert [(q["date"], q["time"], q["maxWalkDistance"]) for q in onemap.asked] == [("01-06-2027", "06:45:00", 900)] * 2
    leg = body["commutes"][0]["legs"][0]
    assert leg["from"] == {"name": "A", "code": "10009"} and "path" not in leg


def test_commute_counts_the_wait_until_it_starts(onemap):
    starts = onemap.datetime(2027, 1, 6, 6, 50, tzinfo=onemap.SG).timestamp() * 1000
    onemap.onemap_get = lambda path, q, timeout=6: {"plan": {"itineraries": [itinerary(600, starts)]}}
    body = call(onemap, "/commutes", **{"from": HOME, "to": "1.31,103.81", "leave": MORNING})[1]
    assert body["commutes"][0]["duration"] == 900


def test_one_failed_or_missing_commute_leaves_the_others(onemap):
    status, body = call(onemap, "/commutes", **{"from": HOME, "to": "1.31,103.81;1.31,103.9;1.31,103.95", "leave": MORNING})
    assert status == 200
    assert body["commutes"][0]["duration"] and body["commutes"][1:] == [{"failed": True}, None]


def test_commutes_fail_when_onemap_answers_none(onemap):
    assert call(onemap, "/commutes", **{"from": HOME, "to": "1.31,103.9", "leave": MORNING})[0] == 502


def test_commutes_check_what_they_are_given(onemap):
    good = {"from": HOME, "to": "1.31,103.81", "leave": MORNING}
    for wrong in ({"from": "x"}, {"to": ""}, {"to": "1.31,103.81;"}, {"to": "51.5,0.1"}, {"leave": "tomorrow"}, {"leave": ""}, {"walk": "far"},
                  {"planner": "both"}, {"to": ";".join(["1.31,103.81"] * 17)}):
        assert call(onemap, "/commutes", **{**good, **wrong})[0] == 400, wrong
    onemap.ONEMAP_PARAM = ""
    assert call(onemap, "/commutes", **good)[0] == 503


def test_own_planner_goes_by_the_time_asked_not_now(planner):
    asked = []
    real = planner.period
    planner.period = lambda when: asked.append(when) or real(when)
    status, body = call(planner, "/commutes", **{"from": "1.3521,103.8198", "to": "1.3100,103.8550;1.3300,103.8500", "leave": MORNING, "planner": "own"})
    assert status == 200 and all(c["duration"] > 0 and c["legs"] for c in body["commutes"])
    assert {w.strftime("%Y-%m-%dT%H:%M") for w in asked} == {MORNING}


# ---- tools/update_schools.py

HEADER = ("School Name,Url Address,Address,Postal Code,Telephone No,Email Address,Mrt Desc,Bus Desc,Principal Name,First Vp Name,Type Code,"
          "Nature Code,Session Code,Mainlevel Code,Sap Ind,Autonomous Ind,Gifted Ind,Ip Ind,Mothertongue1 Code,Mothertongue2 Code,Mothertongue3 Code")
ROWS = [
    "EXAMPLE PRIMARY SCHOOL,https://one.example,1 EXAMPLE STREET 11,10001,61112222,ONE@example.com,Example Station,\"1, 2\",MR SECRET NAME,na,"
    "GOVERNMENT SCHOOL,CO-ED SCHOOL,FULL DAY,PRIMARY,No,No,No,No,CHINESE,MALAY,na",
    "ST. EXAMPLE'S GIRLS' SCHOOL,na,2 EXAMPLE ROAD,100002,61112223,two@example.com,na,3,MDM SECRET NAME,MR SECRET NAME,"
    "GOVERNMENT-AIDED SCH,GIRLS' SCHOOL,SINGLE SESSION,MIXED LEVEL (P1-S4),Yes,Yes,No,Yes,CHINESE,MALAY,TAMIL",
]


@pytest.fixture
def tool(monkeypatch, tmp_path):
    module = load_module(ROOT / "tools" / "update_schools.py", "update_schools_under_test")
    monkeypatch.setattr(module, "LEAST", 2)
    monkeypatch.setattr(module, "OUT", tmp_path / "schools.json")
    monkeypatch.setattr(module.time, "sleep", lambda s: None)
    monkeypatch.setattr(module.subprocess, "run", lambda *a, **k: None)
    monkeypatch.setattr(module, "load_dotenv", lambda path: None)
    monkeypatch.setenv("ONEMAP_EMAIL", "someone@example.com")
    monkeypatch.setenv("ONEMAP_PASSWORD", "made-up")
    folder = tmp_path / "lists"
    folder.mkdir()
    (folder / "a.csv").write_text("\n".join([HEADER, *ROWS]))
    (folder / "b.csv").write_text("School_name,school_section,cca_grouping_desc,cca_generic_name,cca_customized_name\n"
                                  "EXAMPLE PRIMARY SCHOOL,PRIMARY,PHYSICAL SPORTS,BASKETBALL,na\nEXAMPLE PRIMARY SCHOOL,PRIMARY,Choir,VISUAL AND PERFORMING ARTS,\n"
                                  "CLOSED SCHOOL,PRIMARY,PHYSICAL SPORTS,TENNIS,na\n")
    (folder / "c.csv").write_text("School,MOE Programme\nSt. Example's Girls' School,Art Elective Programme\n")
    module.folder = folder
    return module


def run(tool, monkeypatch, *args):
    monkeypatch.setattr(tool.sys, "argv", ["update_schools.py", "--folder", str(tool.folder), *args])
    tool.main()
    return json.loads(tool.OUT.read_text())


def test_school_list_has_what_the_page_shows_and_no_staff_names(tool, monkeypatch):
    asked = []
    monkeypatch.setattr(tool, "login", lambda: "token")
    monkeypatch.setattr(tool, "position", lambda postal, token: asked.append(postal) or (1.3, 103.8))
    data = run(tool, monkeypatch)
    one, two = data["schools"][:2]
    assert one["name"] == "Example Primary School" and one["postal"] == "010001" and one["levels"] == ["primary"]
    assert one["ccas"] == ["Basketball", "Choir"] and one["email"] == "one@example.com" and one["languages"] == ["Chinese", "Malay"]
    assert two["name"] == "St. Example's Girls' School" and two["levels"] == ["primary", "secondary"]
    assert two["tags"] == ["Integrated Programme", "SAP", "Autonomous"] and two["programmes"] == ["Art Elective Programme"]
    assert "url" not in two and "mrt" not in two
    assert sum(s["levels"] == ["polytechnic"] for s in data["schools"]) == 5
    assert "SECRET" not in tool.OUT.read_text().upper()
    run(tool, monkeypatch)
    assert len(asked) == 7, "positions already known are not asked for again"


def test_levels(tool):
    for code, expected in {"PRIMARY": ["primary"], "SECONDARY (S1-S5)": ["secondary"], "SECONDARY (S1-S4)": ["secondary"], "JUNIOR COLLEGE": ["jc"],
                           "CENTRALISED INSTITUTE": ["jc"], "MIXED LEVEL (P1-S4)": ["primary", "secondary"], "MIXED LEVEL (S1-JC2)": ["secondary", "jc"],
                           "MIXED LEVEL (P1-JC2)": ["primary", "secondary", "jc"]}.items():
        assert tool.levels(code) == expected
    with pytest.raises(ValueError):
        tool.levels("SOMETHING NEW")


def test_position_wants_the_same_postal_code(tool, monkeypatch):
    place = {"POSTAL": "100001", "LATITUDE": "1.3000001", "LONGITUDE": "103.8"}
    monkeypatch.setattr(tool, "fetch", lambda url, data=None, headers=None: json.dumps({"results": [{**place, "POSTAL": "999999"}, place]}).encode())
    assert tool.position("100001", "t") == (1.3, 103.8)
    assert tool.position("100002", "t") is None


def test_nothing_is_changed_when_the_list_is_cut_short_or_places_are_missing(tool, monkeypatch):
    monkeypatch.setattr(tool, "login", lambda: "token")
    monkeypatch.setattr(tool, "position", lambda postal, token: None)
    monkeypatch.setattr(tool, "LEAST", 300)
    with pytest.raises(SystemExit, match="cut short"):
        run(tool, monkeypatch)
    assert not tool.OUT.exists()


# ---- what is in the repo

def test_no_figures_in_the_repo_and_the_prompt_is_the_same_in_the_guide():
    schools = json.loads((ROOT / "schools.json").read_text())
    shown = {"name", "levels", "address", "postal", "url", "phone", "email", "type", "nature", "session", "tags", "languages", "mrt", "buses",
             "programmes", "ccas", "lat", "lon"}
    assert all(set(s) <= shown for s in schools["schools"]), "schools.json has fields that the page does not show"
    page = (ROOT / "school-finder.html").read_text()
    prompt = re.search(r"const FIGURES_PROMPT = `(.*?)`;", page, re.S).group(1)
    assert prompt.strip() in (ROOT / "docs" / "school-figures.md").read_text()
    assert "MOE" not in prompt


def test_train_colours_match_the_bus_page(app):
    lines = json.loads(re.search(r"const NETWORK = (\{.*?\});\n", (ROOT / "bus-index.html").read_text()).group(1))["lines"]
    page = (ROOT / "school-finder.html").read_text()
    here = dict(re.findall(r'(\w\w): "(\w{6})"', re.search(r"const LINES = \{(.*?)\}", page).group(1)))
    assert here == {k: v["colour"] for k, v in lines.items()}


def test_the_bus_page_does_not_link_to_the_school_finder():
    assert "school" not in re.sub(r"const (STATIONS|EXITS|NETWORK) = .*", "", (ROOT / "bus-index.html").read_text()).lower()
