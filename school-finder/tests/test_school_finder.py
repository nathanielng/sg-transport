"""The school finder: travel times to many places (/commutes), and the script that makes its list of schools."""
import io
import json
import re
import sys
import types
import urllib.error
from datetime import datetime, timedelta, timezone

import pytest

from conftest import ROOT, app, call, load_module, planner, synthetic  # noqa: F401  (fixtures shared with tests/)

HERE = ROOT / "school-finder"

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


def test_driving_times_need_no_departure_time(onemap):
    answers = {"1.31,103.81": {"status": 0, "route_summary": {"total_time": 754, "total_distance": 6120}}, "1.32,103.82": {"status": 207, "status_message": "no route"}}
    onemap.onemap_get = lambda path, q, timeout=6: onemap.asked.append(q) or answers[q["end"]]
    status, body = call(onemap, "/commutes", **{"from": HOME, "to": ";".join(answers), "by": "drive"})
    assert status == 200 and body["by"] == "drive"
    assert body["commutes"] == [{"duration": 754, "distance": 6120, "legs": []}, None]
    assert all(q["routeType"] == "drive" for q in onemap.asked)
    assert call(onemap, "/commutes", **{"from": HOME, "to": "1.31,103.81", "by": "fly", "leave": MORNING})[0] == 400
    assert call(onemap, "/commutes", **{"from": HOME, "to": "1.31,103.81", "by": "drive", "planner": "own"})[0] == 400
    onemap.ONEMAP_PARAM = ""
    assert call(onemap, "/commutes", **{"from": HOME, "to": "1.31,103.81", "by": "drive"})[0] == 503


def test_a_search_asks_for_a_new_school_list_once_a_day_and_does_not_need_it(onemap, monkeypatch):
    invoked = []

    class Lambda:
        def invoke(self, **kwargs):
            invoked.append(kwargs)
            raise RuntimeError("AccessDenied")

    monkeypatch.setattr(onemap, "aws", lambda service: Lambda())
    ask = lambda: call(onemap, "/commutes", **{"from": HOME, "to": "1.31,103.81", "leave": MORNING})[0]
    assert ask() == 200 and not invoked, "nothing to ask when run locally"
    onemap.SCHOOLS_FUNCTION = "schools"
    assert ask() == ask() == 200
    assert [(i["FunctionName"], i["InvocationType"]) for i in invoked] == [("schools", "Event")]


# ---- the school list: schoolsfn.py, and update_schools.py around it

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
    monkeypatch.syspath_prepend(HERE)
    module = load_module(HERE / "update_schools.py", "update_schools_under_test")
    module.made = sys.modules["schoolsfn"]
    monkeypatch.setattr(module.made, "LISTS", {k: (dataset, column, 1) for k, (dataset, column, _) in module.made.LISTS.items()})
    monkeypatch.setattr(module, "OUT", tmp_path / "schools.json")
    monkeypatch.setattr(module.made.time, "sleep", lambda s: None)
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
    (folder / "d.csv").write_text("School_Name,Subject_Desc\nEXAMPLE PRIMARY SCHOOL,Art\nEXAMPLE PRIMARY SCHOOL,eCDQ(LSM)\nEXAMPLE PRIMARY SCHOOL,CCE (EL)\n"
                                  "ST. EXAMPLE'S GIRLS' SCHOOL,Art\nST. EXAMPLE'S GIRLS' SCHOOL,Design & Technology\nST. EXAMPLE'S GIRLS' SCHOOL,Design and Technology\n")
    # this one is not in UTF-8, and leaves out "School" or adds a level to a name
    (folder / "e.csv").write_bytes(b"school_name,alp_domain,alp_title,llp_domain1,llp_title\nExample Primary,Languages,Example\x92s Stories,Sports & Outdoor Education,Example Trails\n"
                                   b"St Example's Girls' School (Secondary),na,na,Community Youth Leadership,Example Leaders\n")
    module.folder = folder
    return module


def run(tool, monkeypatch, *args):
    monkeypatch.setattr(tool.sys, "argv", ["update_schools.py", "--folder", str(tool.folder), *args])
    tool.main()
    return json.loads(tool.OUT.read_text())


def test_school_list_has_what_the_page_shows_and_no_staff_names(tool, monkeypatch):
    asked = []
    monkeypatch.setattr(tool.made, "login", lambda email, password: "token")
    monkeypatch.setattr(tool.made, "position", lambda postal, token: asked.append(postal) or (1.3, 103.8))
    data = run(tool, monkeypatch)
    one, two = data["schools"][:2]
    assert one["name"] == "Example Primary School" and one["postal"] == "010001" and one["levels"] == ["primary"]
    assert one["ccas"] == {"Sports": ["Basketball"], "Arts": ["Choir"]} and one["email"] == "one@example.com" and one["languages"] == ["Chinese", "Malay"]
    assert two["name"] == "St. Example's Girls' School" and two["levels"] == ["primary", "secondary"]
    assert two["tags"] == ["Integrated Programme", "SAP", "Autonomous"] and two["programmes"] == ["Art Elective Programme"]
    assert "url" not in two and "mrt" not in two
    assert data["subjects"] == ["Art", "Design and Technology"], "timetable codes are not subjects, and & is the same as and"
    assert (one["subjects"], two["subjects"]) == ([0], [0, 1])
    assert one["alp"] == [["Languages", "Example\u2019s Stories"]] and one["llp"] == [["Sports & Outdoor Education", "Example Trails"]]
    assert "alp" not in two and two["llp"] == [["Community Youth Leadership", "Example Leaders", "secondary"]]
    assert "missing" not in data
    assert sum(s["levels"] == ["polytechnic"] for s in data["schools"]) == 5
    assert "SECRET" not in tool.OUT.read_text().upper()
    run(tool, monkeypatch)
    assert len(asked) == 7, "positions already known are not asked for again"


def test_levels(tool):
    for code, expected in {"PRIMARY": ["primary"], "SECONDARY (S1-S5)": ["secondary"], "SECONDARY (S1-S4)": ["secondary"], "JUNIOR COLLEGE": ["jc"],
                           "CENTRALISED INSTITUTE": ["jc"], "MIXED LEVEL (P1-S4)": ["primary", "secondary"], "MIXED LEVEL (S1-JC2)": ["secondary", "jc"],
                           "MIXED LEVEL (P1-JC2)": ["primary", "secondary", "jc"],
                           "MIXED LEVEL (S1-S5, JC1-JC2)": ["secondary", "jc"], "MIXED LEVEL (P1-P6, S1-S4)": ["primary", "secondary"],
                           "JUNIOR COLLEGE (JC1-JC2)": ["jc"], "PRIMARY (P1-P6)": ["primary"]}.items():
        assert tool.made.levels(code) == expected
    with pytest.raises(ValueError):
        tool.made.levels("SOMETHING NEW")


def test_a_new_wording_costs_one_school_not_the_list(tool, caplog):
    rows = [{"school_name": n, "mainlevel_code": c} for n, c in (("ONE", "PRIMARY"), ("TWO", "SOMETHING NEW"))]
    assert tool.made.known_levels(rows) == rows[:1] and "TWO (SOMETHING NEW)" in caplog.text
    with pytest.raises(ValueError, match="too many"):
        tool.made.known_levels(rows[1:] * 11)


def test_ccas_are_told_apart_by_level_only_where_the_list_does(tool):
    row = lambda section, name, kind="CLUBS AND SOCIETIES", own="na": tool.made.cca(
        {"school_name": "x", "school_section": section, "cca_grouping_desc": name, "cca_generic_name": kind, "cca_customized_name": own})
    assert row("PRIMARY", "ART AND CRAFTS", own="VISUAL ARTS") == ("Clubs", "Art and Crafts", "Visual Arts", ("primary",))
    # the columns the other way round, should MOE put them right
    assert row("PRIMARY", "PHYSICAL SPORTS", "FOOTBALL")[:2] == ("Sports", "Football")
    general = [dict(zip(tool.made.read_csv(HEADER + "\n" + ROWS[1])[0], tool.made.read_csv(HEADER + "\n" + ROWS[1])[0].values()))]
    cca = lambda section, name: {"school_name": "St Example's Girls' School", "school_section": section, "cca_grouping_desc": name, "cca_generic_name": "PHYSICAL SPORTS"}
    apart = tool.made.read_schools({"general": general, "ccas": [cca("PRIMARY", "NETBALL"), cca("SECONDARY (S1-S4)", "HOCKEY")]})[0][0]
    assert apart["ccasBy"] == {"primary": {"Sports": ["Netball"]}, "secondary": {"Sports": ["Hockey"]}} and "ccas" not in apart
    together = tool.made.read_schools({"general": general, "ccas": [cca("MIXED LEVEL (P1-S4)", "NETBALL")]})[0][0]
    assert together["ccas"] == {"Sports": ["Netball"]} and "ccasBy" not in together


def test_a_name_that_could_be_two_schools_is_left_out(tool):
    find = tool.made.finder({"Example School": ["primary"], "Example": ["primary"], "Other High School": ["primary", "secondary"]})
    assert find("EXAMPLE SCHOOL") == ("EXAMPLE SCHOOL", None)
    assert find("Example-") is None and find("Somewhere Else") is None
    assert find("Other High (Primary)") == ("OTHER HIGH SCHOOL", "primary") and find("Other High School Secondary Section") == ("OTHER HIGH SCHOOL", "secondary")


def test_position_wants_the_same_postal_code(tool, monkeypatch):
    place = {"POSTAL": "100001", "LATITUDE": "1.3000001", "LONGITUDE": "103.8"}
    monkeypatch.setattr(tool.made, "fetch", lambda url, data=None, headers=None: json.dumps({"results": [{**place, "POSTAL": "999999"}, place]}).encode())
    assert tool.made.position("100001", "t") == (1.3, 103.8)
    assert tool.made.position("100002", "t") is None


def test_nothing_is_changed_when_the_list_is_cut_short_or_places_are_missing(tool, monkeypatch):
    monkeypatch.setattr(tool.made, "login", lambda email, password: "token")
    monkeypatch.setattr(tool.made, "position", lambda postal, token: None)
    dataset, column, _ = tool.made.LISTS["general"]
    monkeypatch.setitem(tool.made.LISTS, "general", (dataset, column, 300))
    with pytest.raises(SystemExit, match="cut short"):
        run(tool, monkeypatch)
    assert not tool.OUT.exists()


class Cloud:
    """boto3's S3 and Parameter Store, and cfnresponse, as far as the function uses them"""

    def __init__(self):
        self.stored, self.age, self.log = None, 0, []

    def client(self, service):
        return self

    def get_object(self, Bucket, Key):
        if self.stored is None:
            raise RuntimeError("AccessDenied")
        return {"Body": io.BytesIO(self.stored), "LastModified": datetime.now(timezone.utc) - timedelta(days=self.age)}

    def put_object(self, Bucket, Key, Body, ContentType, CacheControl):
        self.log.append(f"put {Bucket}/{Key}")
        self.stored, self.age = Body, 0

    def delete_object(self, Bucket, Key):
        self.log.append(f"delete {Bucket}/{Key}")

    def get_parameter(self, Name, WithDecryption):
        return {"Parameter": {"Value": Name}}

    def send(self, event, context, status, data, physical_id, reason=None):
        self.log.append(status)


@pytest.fixture
def cloud(tool, monkeypatch):
    fake = Cloud()
    monkeypatch.setitem(sys.modules, "boto3", types.SimpleNamespace(client=fake.client))
    monkeypatch.setitem(sys.modules, "cfnresponse", fake)
    monkeypatch.setenv("WEB_BUCKET", "web")
    monkeypatch.setenv("ONEMAP_PARAM_PREFIX", "/onemap")
    fake.logins, fake.downloads = [], []
    lists = tool.from_folder(tool.folder)
    monkeypatch.setattr(tool.made, "get_lists", lambda: fake.downloads.append(1) or lists)
    monkeypatch.setattr(tool.made, "login", lambda *login: fake.logins.append(login) or "token")
    monkeypatch.setattr(tool.made, "position", lambda postal, token: (1.3, 103.8))
    return fake


def test_the_first_deployment_makes_the_list_after_answering(tool, cloud):
    tool.made.handler({"RequestType": "Create"}, None)
    assert cloud.log == ["SUCCESS", "put web/bus/schools.json"]
    assert len(json.loads(cloud.stored)["schools"]) == 7
    assert cloud.logins == [("/onemap-email", "/onemap-password")]


def test_a_fresh_list_is_kept_through_deployments_and_searches(tool, cloud):
    tool.made.handler({"RequestType": "Create"}, None)
    cloud.age = 29
    tool.made.handler({"RequestType": "Update", "PhysicalResourceId": "x"}, None)
    tool.made.handler({}, None)
    assert len(cloud.downloads) == 1
    cloud.age = 30
    tool.made.handler({}, None)
    assert len(cloud.downloads) == 2 and len(cloud.logins) == 1, "positions it has are not asked for again"
    tool.made.FORMAT += 1
    try:
        tool.made.handler({"RequestType": "Update", "PhysicalResourceId": "x"}, None)
    finally:
        tool.made.FORMAT -= 1
    assert len(cloud.downloads) == 3, "a list of another format is made again at once"


def test_without_one_of_the_lists_the_rest_is_shown_and_it_is_tried_again_soon(tool, cloud, monkeypatch):
    whole = tool.made.get_lists
    part = lambda: {k: v for k, v in whole().items() if k != "distinctive"}
    monkeypatch.setattr(tool.made, "get_lists", part)
    tool.made.handler({"RequestType": "Create"}, None)
    data = json.loads(cloud.stored)
    assert data["missing"] == ["distinctive"] and data["schools"][0]["subjects"] == [0]
    tool.made.handler({}, None)
    assert len(cloud.downloads) == 1
    cloud.age = 1
    monkeypatch.setattr(tool.made, "get_lists", whole)
    tool.made.handler({}, None)
    assert "missing" not in json.loads(cloud.stored)
    before, cloud.age = cloud.stored, 31
    monkeypatch.setattr(tool.made, "get_lists", part)
    with pytest.raises(ValueError, match="kept"):
        tool.made.handler({}, None)
    assert cloud.stored == before, "a complete list is not replaced by one with a part missing"


def test_a_list_that_fails_to_download_is_left_out_unless_it_is_the_schools(tool, monkeypatch):
    texts = {tool.made.LISTS[k][0]: (tool.folder / f"{f}.csv").read_bytes() for k, f in zip(("general", "ccas", "programmes", "subjects", "distinctive"), "abcde")}
    broken = set()

    def fetch(url, data=None, headers=None):
        dataset = next(d for d in texts if d in url)
        if dataset in broken:
            raise urllib.error.URLError("busy")
        return texts[dataset] if url.startswith("file:") else json.dumps({"data": {"url": f"file:{dataset}"}}).encode()

    monkeypatch.setattr(tool.made, "fetch", fetch)
    assert list(tool.made.get_lists()) == list(tool.made.LISTS)
    broken.add(tool.made.LISTS["subjects"][0])
    assert "subjects" not in tool.made.get_lists()
    broken.add(tool.made.LISTS["general"][0])
    with pytest.raises(OSError):
        tool.made.get_lists()


def test_a_failure_keeps_the_old_list_and_a_deployment_still_succeeds(tool, cloud, monkeypatch):
    tool.made.handler({"RequestType": "Create"}, None)
    before, cloud.age, cloud.log = cloud.stored, 40, []

    def broken():
        raise OSError("data.gov.sg is down")

    monkeypatch.setattr(tool.made, "get_lists", broken)
    with pytest.raises(OSError):             # so that Lambda tries again
        tool.made.handler({"RequestType": "Update", "PhysicalResourceId": "x"}, None)
    assert cloud.log == ["SUCCESS"] and cloud.stored == before
    tool.made.handler({"RequestType": "Delete", "PhysicalResourceId": "x"}, None)
    assert cloud.log == ["SUCCESS", "delete web/bus/schools.json", "SUCCESS"]


# ---- what is in the repo

def test_the_figures_prompt_is_the_same_in_the_guide():
    page = (HERE / "school-finder.html").read_text()
    prompt = re.search(r"const FIGURES_PROMPT = `(.*?)`;", page, re.S).group(1)
    assert prompt.strip() in (HERE / "school-figures.md").read_text()
    assert "MOE" not in prompt


def test_train_colours_match_the_bus_page(app):
    lines = json.loads(re.search(r"const NETWORK = (\{.*?\});\n", (ROOT / "bus-index.html").read_text()).group(1))["lines"]
    page = (HERE / "school-finder.html").read_text()
    here = dict(re.findall(r'(\w\w): "(\w{6})"', re.search(r"const LINES = \{(.*?)\}", page).group(1)))
    assert here == {k: v["colour"] for k, v in lines.items()}


def test_the_bus_page_does_not_link_to_the_school_finder():
    assert "school" not in re.sub(r"const (STATIONS|EXITS|NETWORK) = .*", "", (ROOT / "bus-index.html").read_text()).lower()
