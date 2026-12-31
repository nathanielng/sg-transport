"""
What the command line (sg_transport.py) and the MCP servers (mcp-server/) have in common.

Everything is worked out by shared/app.py, the same code that answers the web page, so all of them give the same answers.
This module only calls it and shortens what it says: minutes instead of timestamps, names beside codes, no map lines.
It uses nothing outside Python's standard library.
"""
import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

LINE_NAMES = {"NS": "North South Line", "EW": "East West Line", "NE": "North East Line", "CC": "Circle Line",
              "DT": "Downtown Line", "TE": "Thomson-East Coast Line", "BP": "Bukit Panjang LRT", "SK": "Sengkang LRT",
              "PG": "Punggol LRT"}
LOADS = {"SEA": "seats available", "SDA": "standing available", "LSD": "limited standing"}
BUS_TYPES = {"SD": "single deck", "DD": "double deck", "BD": "bendy"}
CROWD_LEVELS = {"l": "low", "m": "moderate", "h": "high"}
PLANNERS = ("auto", "onemap", "own", "both")
NO_ANSWER = "LTA DataMall or OneMap did not answer, or refused the key. Try again in a moment."
SAME_METRES = 400            # as in bus-index.html: boarding and getting off this close together is the same journey


class TransportError(Exception):
    """Something to tell the user: a bad request, nothing found, or LTA or OneMap not answering."""


def load_local():
    """Transport on this computer: keys from .env or the environment, LTA's lists kept in the temp folder, as for the
    local web app. Exits with a message when there is no LTA key."""
    import local_server

    app, _ = local_server.load_app()
    return Transport(app)


def minutes(seconds):
    return round((seconds or 0) / 60)


def plain(text):
    """As in bus-index.html: "Bt Panjang MRT station" and "bukit panjang" are both bukitpanjang"""
    text = re.sub(r"\bbt\b", "bukit", text.lower())
    return re.sub(r"[^a-z0-9]", "", re.sub(r"\b(mrt|lrt|station|stn)\b", "", text))


class Transport:
    def __init__(self, app):
        self.app = app
        # app.py prints for Lambda's log. Here that must not mix with the answers, least of all in an MCP server's stdout.
        app.print = lambda *parts: logging.warning(" ".join(str(p) for p in parts))
        self._stations = None

    def api(self, path, **params):
        """What the web app's API answers, with the same checks and limits."""
        event = {"path": path, "queryStringParameters": {k: str(v) for k, v in params.items() if v is not None}}
        out = self.app.lambda_handler(event, None)
        body = json.loads(out["body"])
        if out["statusCode"] == 502:
            raise TransportError(NO_ANSWER)
        if out["statusCode"] != 200:
            raise TransportError(body.get("error") or f"error {out['statusCode']}")
        return body

    @property
    def has_onemap(self):
        return bool(self.app.ONEMAP_PARAM)

    # ---------------------------------------------------------------- stops, stations and places
    def stations(self):
        """[{"name": "Bishan MRT", "codes": ["CC15", "NS17"], "lines": [...], "lat", "lon"}], in name order"""
        if self._stations is None:
            rail, found = self.app.rail(), {}
            running = {code for edges in rail["lines"].values() for edge in edges for code in edge}
            for code, (name, lat, lon) in rail["stations"].items():
                if code in running:
                    line = self.app.line_key(code)
                    kind = "LRT" if line in self.app.LRT_LINES else "MRT"
                    s = found.setdefault(f"{name} {kind}", {"name": f"{name} {kind}", "codes": [], "lines": [], "lat": lat, "lon": lon})
                    s["codes"].append(code)
                    if line not in s["lines"]:
                        s["lines"].append(line)
            self._stations = [found[name] for name in sorted(found)]
        return self._stations

    def find_stations(self, query):
        wanted = plain(query)
        if len(wanted) < 3:
            return [s for s in self.stations() if query.strip().upper() in s["codes"]]
        found = [s for s in self.stations() if wanted in plain(s["name"]) or query.strip().upper() in s["codes"]]
        return sorted(found, key=lambda s: plain(s["name"]).find(wanted))[:5]

    @staticmethod
    def brief(stop):
        out = {"code": stop["BusStopCode"], "name": stop["Description"], "road": stop["RoadName"],
               "lat": stop["Latitude"], "lon": stop["Longitude"]}
        return {**out, "metres": stop["Distance"]} if "Distance" in stop else out

    def stop(self, code):
        return self.brief(self.api("/stop", code=code))

    def places(self, query):
        """Up to three places from OneMap, for a postal code, address or name"""
        return [{"name": p["Name"], "address": p["Address"], "lat": p["Latitude"], "lon": p["Longitude"]}
                for p in self.api("/places", q=query)["places"]]

    def search(self, query):
        """Bus services, stations, bus stops and (with a OneMap login) places that match"""
        query = query.strip()
        found = self.api("/search", q=query)
        out = {"services": [{"service": s["ServiceNo"], "from": s["From"], "to": s["To"], "loop": s["Loop"]} for s in found["services"]],
               "stations": self.find_stations(query), "stops": [self.brief(s) for s in found["stops"]], "places": []}
        if self.has_onemap and len(query) >= 3 and not any(s["exact"] for s in found["services"]):
            try:
                out["places"] = self.places(query)
            except TransportError as e:         # the rest is still worth showing
                out["note"] = f"No places: {e}"
        return out

    def locate(self, text):
        """One place for what the user typed: {"name", "kind", "code", "lat", "lon"}, and "others" it could have meant.
        Takes lat,lon, a bus stop code, a station name or code, a postal code, an address, or a place or stop name."""
        text = (text or "").strip()
        if not text:
            raise TransportError("a place is needed: a station, bus stop code, postal code, address or lat,lon")

        def of(kind, p, others=()):
            code = p.get("code") or (p.get("codes") or [""])[0]
            out = {"name": p["name"], "kind": kind, "code": code, "lat": p["lat"], "lon": p["lon"]}
            others = [o["name"] for o in others]
            return {**out, "others": others} if others else out

        if re.fullmatch(r"\s*-?\d+(\.\d+)?\s*,\s*-?\d+(\.\d+)?\s*", text):
            try:
                lat, lon = self.app.point(text)
            except ValueError:
                raise TransportError(f"{text} is not in Singapore (expected latitude,longitude)") from None
            return of("point", {"name": f"{lat:.5f}, {lon:.5f}", "lat": lat, "lon": lon})
        if self.app.STOP_CODE.fullmatch(text):
            return of("stop", self.stop(text))
        stations = self.find_stations(text)
        exact = [s for s in stations if plain(s["name"]) == plain(text) or text.upper() in s["codes"]]
        if exact:
            # "Bukit Panjang" is an MRT and an LRT station: the MRT one, unless the LRT one was asked for
            wants_lrt = re.search(r"\blrt\b", text, re.I)
            exact.sort(key=lambda s: s["name"].endswith("LRT") != bool(wants_lrt))
            return of("station", exact[0])
        postal = re.fullmatch(r"\d{6}", text)
        if postal and not self.has_onemap:
            raise TransportError("postal codes and addresses need a OneMap login, which is not set up")
        stops = [] if postal or len(text) < 2 else [self.brief(s) for s in self.api("/search", q=text)["stops"]]
        same = [s for s in stops if s["name"].lower() == text.lower()]
        if same:
            return of("stop", same[0], [{"name": f"{s['name']} ({s['code']}, {s['road']})"} for s in same[1:4]])
        if self.has_onemap and len(text) >= 3:
            try:
                places = self.places(text)
            except TransportError:
                if postal:
                    raise
                places = []
            if places:
                return of("place", places[0], places[1:])
        for kind, found in (("station", stations), ("stop", stops)):
            if found:
                return of(kind, found[0], found[1:4])
        raise TransportError(f"nothing found for {text!r}" + ("" if self.has_onemap else ". Addresses need a OneMap login, which is not set up"))

    def nearby(self, lat, lon, radius=0.5, limit=None):
        """Bus stops within radius km, nearest first"""
        try:
            stops = self.app.stops()
        except self.app.UPSTREAM as e:
            logging.warning(f"no bus stops: {e!r}")
            raise TransportError(NO_ANSWER) from None
        found = []
        for s in stops:
            away = self.app.dist(lat, lon, float(s["Latitude"]), float(s["Longitude"]))
            if away <= radius:
                found.append(self.brief(self.app.view(s, Distance=round(away * 1000))))
        return sorted(found, key=lambda s: s["metres"])[:limit]

    # ---------------------------------------------------------------- buses
    def arrivals(self, code, service=None):
        """The next three buses of each service at a stop"""
        found = self.api("/arrival", busStopCode=code)
        try:
            stop = self.stop(code)
        except TransportError:                  # the times are what matters
            stop = {"code": code, "name": "", "road": ""}
        services = []
        for s in found.get("Services") or []:
            if service and self.app.service_key(s["ServiceNo"]) != self.app.service_key(service):
                continue
            buses = [self.bus(s.get(k) or {}) for k in ("NextBus", "NextBus2", "NextBus3")]
            services.append({"service": s["ServiceNo"], "buses": [b for b in buses if b]})
        services.sort(key=lambda s: self.app.service_order(s["service"]))
        return {"stop": stop, "as_of": self.now(), "services": services}

    def now(self):
        return datetime.now(self.app.SG).strftime("%Y-%m-%d %H:%M:%S")

    def bus(self, bus):
        try:
            due = datetime.fromisoformat(bus.get("EstimatedArrival") or "")
        except ValueError:
            return None
        out = {"minutes": max(0, int((due - datetime.now(self.app.SG)).total_seconds() // 60)), **self.kind_of_bus(bus)}
        if bus.get("Destination"):
            out["to"] = bus["Destination"]
        # Monitored 0: from the timetable, not from tracking the bus
        return {**out, "timetable_only": True} if bus.get("Monitored") == 0 else out

    @staticmethod
    def kind_of_bus(bus):
        return {"load": LOADS.get(bus.get("Load"), ""), "type": BUS_TYPES.get(bus.get("Type"), ""),
                "wheelchair": bus.get("Feature") == "WAB"}

    def service(self, number):
        """A bus service's stops, in order, for each direction"""
        s = self.api("/service", no=number)
        return {"service": s["ServiceNo"], "operator": s["Operator"], "category": s["Category"], "loop": s["Loop"],
                "directions": [{"direction": d["direction"], "from": d["stops"][0]["Description"], "to": d["stops"][-1]["Description"],
                                "stops": [{"code": x["BusStopCode"], "name": x["Description"], "road": x["RoadName"]} for x in d["stops"]]}
                               for d in s["directions"]]}

    def live_buses(self, number, direction=None):
        """Where a service's buses are now, in one direction or in each"""
        s = self.service(number)
        ways = [d for d in s["directions"] if direction in (None, d["direction"])]
        if not ways:
            raise TransportError(f"bus {s['service']} has no direction {direction}")
        out = []
        for way in ways:
            found = self.api("/buses", no=number, direction=way["direction"])
            buses = [{"next_stop": way["stops"][b["next"]], "stops_left": len(way["stops"]) - b["next"], **self.kind_of_bus(b),
                      "lat": b["Latitude"], "lon": b["Longitude"]} for b in found["buses"]]
            note = ("LTA gave no position for some buses." if found["unplaced"] else "") if buses else \
                "LTA lists buses, but gives no position for them." if found["due"] else "LTA lists no buses now."
            if found["partial"]:
                note = (note + " Some stops did not answer, so buses may be missing.").strip()
            out.append({"direction": way["direction"], "to": way["to"], "buses": buses, **({"note": note} if note else {})})
        return {"service": s["service"], "as_of": self.now(), "directions": out}

    def first_last(self, code):
        """First and last bus times of each service at a stop"""
        stop = self.stop(code)
        clock = lambda t: f"{t[:2]}:{t[2:]}" if re.fullmatch(r"\d{4}", str(t or "")) else ""
        rows = []
        for service, *times in self.api("/firstlast", code=code)["services"]:
            t = [clock(x) for x in times]
            rows.append({"service": service, "weekday": t[0:2], "saturday": t[2:4], "sunday": t[4:6]})
        rows.sort(key=lambda r: self.app.service_order(r["service"]))
        return {"stop": stop, "services": rows}

    # ---------------------------------------------------------------- trains
    def alerts(self):
        found = self.api("/alerts")
        return {"train_disruption": found["disrupted"], "lines": found["lines"], "train_notices": found["train"], "bus_notices": found["bus"]}

    def line(self, text):
        """NS for "ns", "NSL", "North South Line" or "north south\""""
        asked = re.sub(r"[^a-z]", "", (text or "").lower())
        for key, name in LINE_NAMES.items():
            full = re.sub(r"[^a-z]", "", name.lower())
            if asked in (key.lower(), key.lower() + "l", full, re.sub(r"(line|lrt)$", "", full)):
                return key
        raise TransportError("line must be one of " + ", ".join(f"{k} ({v})" for k, v in LINE_NAMES.items()))

    def crowd(self, line):
        """How busy each station of a line is now"""
        key = self.line(line)
        found = self.api("/crowd", line=key)
        names = {code: s["name"] for s in self.stations() for code in s["codes"]}
        order = lambda code: (re.sub(r"\d", "", code), int(re.sub(r"\D", "", code) or 0))
        return {"line": key, "line_name": LINE_NAMES[key], "until": found["until"],
                "stations": [{"code": c, "name": names.get(c, ""), "crowd": CROWD_LEVELS.get(found["stations"][c], "unknown")}
                             for c in sorted(found["stations"], key=order)]}

    # ---------------------------------------------------------------- journeys
    def journey(self, origin, destination, planner="auto", mode="both", walk=600, transfer=5):
        """Up to three journeys from each planner. planner: onemap (timetables and fares, needs its login), own (our
        estimates), both, or auto: OneMap when it is set up, ours when not. As on the web page."""
        if planner not in PLANNERS:
            raise TransportError("planner must be one of " + ", ".join(PLANNERS))
        a, b = self.locate(origin), self.locate(destination)
        notes = []
        asked = {"auto": ["onemap"] if self.has_onemap else ["own"], "both": ["onemap", "own"]}.get(planner, [planner])
        if planner in ("auto", "both") and not self.has_onemap:
            asked = ["own"]
            notes.append("OneMap journey planning is not set up, so these are from our planner only.")

        def ask(which):
            return self.api("/route", **{"from": f"{a['lat']},{a['lon']}", "to": f"{b['lat']},{b['lon']}"},
                            planner=which, mode=mode, walk=walk, transfer=transfer)

        got, failed = {}, {}
        with ThreadPoolExecutor(2) as pool:
            for which, answer in [(w, pool.submit(ask, w)) for w in asked]:
                try:
                    got[which] = answer.result()
                except TransportError as e:
                    failed[which] = e
        if not got:
            raise next(iter(failed.values()))
        notes += [f"{'OneMap' if which == 'onemap' else 'Our planner'} did not answer: {e}" for which, e in failed.items()]
        found = self.merge(got, transfer)
        if "own" in got and got["own"].get("walkWidened"):
            notes.append(f"Nothing runs within {walk} m, so our planner allows up to {got['own']['walkWidened']} m on foot.")
        if any(j["by"] == ["own"] for j in found):
            notes.append("Our planner's times are estimates, from distances and LTA's bus frequencies.")
        if not found:
            notes.append("No journeys found. Try a longer walk" + (", or the other planner." if self.has_onemap else "."))
        return {"from": a, "to": b, "as_of": self.now(), "journeys": [self.brief_journey(j, a, b) for j in found],
                **({"notes": notes} if notes else {})}

    def same_journey(self, x, y):
        """As in bus-index.html: the same lines and buses in the same order, between about the same stops"""
        x, y = ([leg for leg in j["legs"] if leg["mode"] != "walk"] for j in (x, y))
        close = lambda p, q: bool(p["code"]) and p["code"] == q["code"] or \
            1000 * self.app.dist(p["lat"], p["lon"], q["lat"], q["lon"]) <= SAME_METRES
        does = lambda leg: {leg["route"], *leg.get("also", [])}
        return len(x) == len(y) and all(k["mode"] == m["mode"] and does(k) & does(m) and close(k["from"], m["from"])
                                        and close(k["to"], m["to"]) for k, m in zip(x, y))

    def merge(self, got, transfer):
        """The planners' journeys in one list, quickest first with the cost of changing counted. One that both found is
        given once, as OneMap's."""
        found = []
        for which in ("onemap", "own"):
            for j in got.get(which, {}).get("journeys", []):
                twin = next((k for k in found if which not in k["by"] and self.same_journey(k, j)), None)
                if twin:
                    twin["by"].append(which)
                else:
                    found.append({**j, "by": [which]})
        if len(got) > 1:                        # one planner's own order is kept as it is
            found.sort(key=lambda j: j["duration"] + j.get("startsIn", 0) + transfer * 60 * j["transfers"])
        return found

    @staticmethod
    def brief_journey(j, a, b):
        place = lambda p: {"name": p["name"], **({"code": p["code"]} if p["code"] else {})}
        legs = []
        for n, leg in enumerate(j["legs"]):
            out = {"mode": {"rail": "train"}.get(leg["mode"], leg["mode"]),
                   "from": place(a if n == 0 and leg["mode"] == "walk" else leg["from"]),
                   "to": place(b if n == len(j["legs"]) - 1 and leg["mode"] == "walk" else leg["to"]), "minutes": minutes(leg["duration"])}
            if leg["mode"] == "walk":
                out["metres"] = leg["distance"]
            else:
                out.update(wait_minutes=minutes(leg["wait"]), stops=leg["stops"])
                out["service" if leg["mode"] == "bus" else "line"] = leg["route"]
                if leg.get("also"):
                    out["or_services"] = leg["also"]
                if leg["mode"] == "rail":
                    out["line_name"] = LINE_NAMES.get(leg["route"], "")
            legs.append(out)
        return {"minutes": minutes(j["duration"]), "changes": j["transfers"], "walk_metres": j["walk"], "fare": j["fare"],
                "leave_in_minutes": minutes(j.get("startsIn")), "found_by": ["OneMap" if w == "onemap" else "our planner" for w in j["by"]],
                "legs": legs}
