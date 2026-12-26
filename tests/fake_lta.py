"""Stands in for LTA DataMall and OneMap in the command line's and the MCP servers' tests: a few made-up bus services on
top of a small synthetic network, live buses, crowds and alerts."""
from datetime import datetime, timedelta, timezone

SG = timezone(timedelta(hours=8))


def lists(network):
    """The three lists as LTA gives them, with the fields that synthetic_network leaves out"""
    routes = [{**r, "WD_FirstBus": "0530", "WD_LastBus": "2345", "SAT_FirstBus": "0600", "SAT_LastBus": "2345",
               "SUN_FirstBus": "-", "SUN_LastBus": "-"} for r in network["BusRoutes"]]
    ends = {}
    for r in routes:
        ends.setdefault((r["ServiceNo"], r["Direction"]), []).append(r["BusStopCode"])
    services = [{**s, "Operator": "SBST", "Category": "TRUNK", "LoopDesc": "", "OriginCode": ends[(s["ServiceNo"], s["Direction"])][0],
                 "DestinationCode": ends[(s["ServiceNo"], s["Direction"])][-1]} for s in network["BusServices"]]
    return {"BusStops": network["BusStops"], "BusRoutes": routes, "BusServices": services}


def answer(data):
    """lta(path, **query) for app.lta. At every stop, each service going on from there comes in 3.5 and 12 minutes. The first
    of the two is at the stop before."""
    where = {s["BusStopCode"]: s for s in data["BusStops"]}
    ways = {}
    for r in data["BusRoutes"]:
        ways.setdefault((r["ServiceNo"], r["Direction"]), []).append(r["BusStopCode"])

    def lta(path, **q):
        if path == "v3/BusArrival":
            now, code, services = datetime.now(SG), q["BusStopCode"], []
            for (no, _), codes in ways.items():
                if code in codes[:-1] and q.get("ServiceNo") in (None, no):
                    at = where[codes[max(0, codes.index(code) - 1)]]
                    bus = {"Load": "SEA", "Type": "DD", "Feature": "WAB", "DestinationCode": codes[-1], "VisitNumber": "1",
                           "Latitude": str(at["Latitude"]), "Longitude": str(at["Longitude"])}
                    due = lambda minutes: (now + timedelta(minutes=minutes)).isoformat()
                    services.append({"ServiceNo": no, "NextBus": {**bus, "EstimatedArrival": due(3.5), "Monitored": 1},
                                     "NextBus2": {**bus, "EstimatedArrival": due(12.2), "Monitored": 0}, "NextBus3": {"EstimatedArrival": ""}})
            return {"BusStopCode": code, "Services": services}
        if path == "PCDRealTime":
            return {"value": [{"Station": "NS1", "CrowdLevel": "l", "EndTime": "2026-12-26T18:50:00+08:00"},
                              {"Station": "NS17", "CrowdLevel": "h", "EndTime": "2026-12-26T18:50:00+08:00"},
                              {"Station": "NS2", "CrowdLevel": "NA", "EndTime": "2026-12-26T18:50:00+08:00"}]}
        if path == "TrainServiceAlerts":
            return {"value": {"Status": 2, "AffectedSegments": [{"Line": "NSL"}], "Message": [{"Content": "NSL: trains are slower"}]}}
        raise AssertionError(f"unexpected call to LTA: {path}")

    return lta


def set_up(app, network):
    """Have app.py answer from here, with no network"""
    data = lists(network)
    app.fetch_all = lambda path: data[path]
    app.lta = answer(data)
    return data
