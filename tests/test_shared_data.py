"""The shared copy of LTA's bus lists in S3: how app.py reads it, and how datafn.py writes it. S3 and Lambda are fakes."""
import gzip
import io
import json
import os
import sys
import threading
import time
import types
from datetime import datetime, timezone

import pytest
import yaml_lite

from conftest import ROOT, call, load_module

HOUR = 3600


class FakeAws:
    """boto3's S3 and Lambda clients, as far as the code uses them"""

    def __init__(self):
        self.objects, self.invoked, self.down = {}, [], False

    def client(self, service, **kwargs):
        return self

    def put(self, name, rows, age=0, body=None):
        body = gzip.compress(json.dumps(rows).encode()) if body is None else body
        self.objects[f"bus-data/{name}.json.gz"] = (body, time.time() - age)

    def get_object(self, Bucket, Key):
        assert Bucket == "the-bucket"
        if self.down or Key not in self.objects:
            raise RuntimeError("AccessDenied")
        body, stored = self.objects[Key]
        return {"Body": io.BytesIO(body), "LastModified": datetime.fromtimestamp(stored, timezone.utc)}

    def put_object(self, Bucket, Key, Body, ContentType):
        assert Bucket == "the-bucket"
        self.objects[Key] = (Body, time.time())

    def delete_object(self, Bucket, Key):
        if self.down:
            raise RuntimeError("AccessDenied")
        self.objects.pop(Key, None)

    def invoke(self, FunctionName, InvocationType, Payload):
        assert InvocationType == "Event", "a search never waits for the refresh"
        if self.down:
            raise RuntimeError("TooManyRequests")
        self.invoked.append(FunctionName)


@pytest.fixture
def aws(monkeypatch):
    fake = FakeAws()
    config = types.ModuleType("botocore.config")
    config.Config = lambda **kwargs: kwargs
    monkeypatch.setitem(sys.modules, "boto3", types.SimpleNamespace(client=fake.client))
    monkeypatch.setitem(sys.modules, "botocore", types.ModuleType("botocore"))
    monkeypatch.setitem(sys.modules, "botocore.config", config)
    return fake


@pytest.fixture
def shared(app, aws):
    """app.py as on AWS; LTA still refuses every call unless a test replaces fetch_all"""
    app.SHARED_BUCKET, app.REFRESH_FUNCTION = "the-bucket", "the-function"
    return app


STOP = {"BusStopCode": "09022", "RoadName": "Orchard Rd", "Description": "Orchard Stn", "Latitude": 1.3, "Longitude": 103.8}


# ------------------------------------------------------------ reading
def test_a_new_lambda_plans_a_route_from_the_copy_without_calling_lta(shared, aws, synthetic):
    for name in shared.LISTS:
        aws.put(name, [{k: r.get(k) for k in shared.ROUTE_FIELDS} for r in synthetic[name]] if name == "BusRoutes" else synthetic[name])
    first, *_, last = [r["BusStopCode"] for r in synthetic["BusRoutes"] if r["ServiceNo"] == "1" and r["Direction"] == 1]
    a, b = (next(s for s in synthetic["BusStops"] if s["BusStopCode"] == c) for c in (first, last))
    where = lambda s: f"{s['Latitude']},{s['Longitude']}"
    status, body = call(shared, "/route", **{"from": where(a), "to": where(b)})       # lta() raises if it is called
    assert status == 200 and body["journeys"]
    assert aws.invoked == []


def test_the_copy_is_read_once_then_kept_in_tmp(shared, aws):
    aws.put("BusStops", [STOP])
    assert shared.stops() == [STOP]
    aws.objects.clear()
    assert shared.stops() == [STOP]


def test_the_file_in_tmp_is_as_old_as_the_copy(shared, aws):
    # otherwise data could be used for a day in S3 and then another in /tmp
    aws.put("BusStops", [STOP], age=20 * HOUR)
    shared.stops()
    assert time.time() - os.path.getmtime(shared.CACHE) == pytest.approx(20 * HOUR, abs=5)
    shared.stop_names()
    assert time.time() - shared.names["at"] == pytest.approx(20 * HOUR, abs=5)


def test_an_old_copy_is_used_at_once_and_a_new_one_asked_for(shared, aws):
    for name, row in (("BusStops", STOP), ("BusServices", {"ServiceNo": "7", "Direction": 1})):
        aws.put(name, [row], age=30 * 24 * HOUR)
    assert shared.stops() == [STOP]
    assert shared.bus_services()[0]["ServiceNo"] == "7"
    assert aws.invoked == ["the-function"], "one request for both lists"
    # and it is not kept for a day: the new copy is looked for ten minutes later
    left = os.path.getmtime(shared.CACHE) + shared.TTL - time.time()
    assert left == pytest.approx(shared.RETRY, abs=5)


@pytest.mark.parametrize("damage", ["missing", "cut short", "not gzip", "empty list", "older format", "s3 down"])
def test_without_a_usable_copy_lta_is_asked(shared, aws, damage):
    good = gzip.compress(json.dumps([STOP]).encode())
    if damage == "cut short":
        aws.put("BusStops", None, body=good[:-12])
    elif damage == "not gzip":
        aws.put("BusStops", None, body=b"<html>")
    elif damage == "empty list":
        aws.put("BusStops", [])
    elif damage == "older format":
        aws.put("BusStops", [{"BusStopCode": "09022"}])
    elif damage == "s3 down":
        aws.put("BusStops", [STOP])
        aws.down = True
    fresh = dict(STOP, Description="From LTA")
    shared.fetch_all = lambda path: [fresh]
    assert shared.stops() == [fresh]
    assert aws.invoked == ([] if aws.down else ["the-function"]), "a good copy is asked for, for next time"


def test_no_copy_and_no_lta_is_an_upstream_error(shared, aws):
    def down(path):
        raise TimeoutError("LTA")

    shared.fetch_all = down
    assert call(shared, "/search", q="orchard")[0] == 502


def test_an_old_copy_still_answers_when_lta_is_down(shared, aws):
    aws.put("BusStops", [STOP], age=5 * 24 * HOUR)
    status, body = call(shared, "/search", q="orchard")
    assert status == 200 and body["stops"][0]["BusStopCode"] == "09022"


def test_without_a_bucket_aws_is_never_used(app, monkeypatch):
    monkeypatch.setitem(sys.modules, "boto3", None)          # importing it would fail
    app.fetch_all = lambda path: [STOP]
    assert app.stops() == [STOP]


def test_requests_at_the_same_time_fetch_a_list_once(app):
    fetches = []

    def slow(path):
        fetches.append(path)
        time.sleep(0.1)
        return [STOP]

    app.fetch_all = slow
    threads = [threading.Thread(target=app.stops) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert fetches == ["BusStops"]


# ------------------------------------------------------------ writing: the data function as build.py put it in the template
@pytest.fixture
def data(aws, monkeypatch, tmp_path):
    sent = []
    respond = types.ModuleType("cfnresponse")
    respond.send = lambda e, c, status, data, pid, reason=None: sent.append((status, pid))
    monkeypatch.setitem(sys.modules, "cfnresponse", respond)
    monkeypatch.setenv("BUS_DATA_BUCKET", "the-bucket")
    code = next(c for c in yaml_lite.zipfile_blocks((ROOT / "shared" / "bus-stop-finder.yaml").read_text()) if "def refresh" in c)
    (tmp_path / "index.py").write_text(code)
    module = load_module(tmp_path / "index.py", "data_function_under_test")
    module.sent = sent
    module.LEAST = {name: 1 for name in module.LISTS}
    rows = {"BusStops": [STOP], "BusServices": [{"ServiceNo": "7", "Direction": 1}],
            "BusRoutes": [{**{k: "x" for k in module.ROUTE_FIELDS}, "Operator": "dropped"}]}
    module.fetch_all = lambda name: rows[name]
    return module


def event(kind):
    return {"RequestType": kind, "PhysicalResourceId": "the-bucket", "ResourceProperties": {"Bucket": "the-bucket"}}


def test_what_the_data_function_stores_the_api_reads(data, shared, aws):
    data.handler({}, None)
    assert data.sent == [], "only CloudFormation is answered"
    assert shared.stops() == [STOP] and shared.bus_services() == [{"ServiceNo": "7", "Direction": 1}]
    assert set(shared.bus_route_rows()[0]) == set(shared.ROUTE_FIELDS)
    assert aws.invoked == []


@pytest.mark.parametrize("kind", ["Create", "Update"])
def test_a_deployment_makes_the_copy(data, aws, kind):
    data.handler(event(kind), None)
    assert data.sent == [("SUCCESS", "the-bucket")] and len(aws.objects) == 3


def test_a_deployment_does_not_fail_when_lta_does(data, aws):
    def refused(name):
        raise OSError("401")

    data.fetch_all = refused
    with pytest.raises(OSError):                   # so that Lambda tries again
        data.handler(event("Create"), None)
    assert data.sent == [("SUCCESS", "the-bucket")]


def test_a_list_cut_short_does_not_replace_a_good_copy(data, aws):
    aws.put("BusStops", [STOP, STOP])
    before = dict(aws.objects)
    data.LEAST = {"BusStops": 2, "BusRoutes": 2, "BusServices": 2}
    with pytest.raises(ValueError):
        data.handler({}, None)
    assert aws.objects == before


def test_deleting_the_stack_empties_the_bucket(data, aws):
    data.handler({}, None)
    data.handler(event("Delete"), None)
    assert aws.objects == {} and data.sent == [("SUCCESS", "the-bucket")]


def test_a_failed_delete_is_reported_and_nothing_is_stored(data, aws):
    aws.down = True
    data.handler(event("Delete"), None)
    assert data.sent == [("FAILED", "the-bucket")] and aws.objects == {}
