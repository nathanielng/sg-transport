import heapq, json, os, re, time, urllib.request, urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from math import radians, cos, sin, sqrt, atan2

KEY = os.environ["LTA_API_KEY"]
BASE = "https://datamall2.mytransport.sg/ltaodataservice/"
CACHE = "/tmp/stops.json"
ROUTES_CACHE = "/tmp/bus_routes.json"
SERVICES_CACHE = "/tmp/bus_services.json"
TTL = 86400
ONEMAP = "https://www.onemap.gov.sg/api/"
# Parameter Store prefix of the OneMap login (<prefix>-email, <prefix>-password). Empty = place search is off.
ONEMAP_PARAM = os.environ.get("ONEMAP_PARAM_PREFIX", "")
token = {"value": "", "expires": 0}


def resp(code, body):
 return {"statusCode": code, "headers": {"Content-Type": "application/json"}, "body": json.dumps(body)}


def lta(path, **q):
 url = BASE + path + "?" + urllib.parse.urlencode(q)
 req = urllib.request.Request(url, headers={"AccountKey": KEY})
 with urllib.request.urlopen(req, timeout=10) as r:
  return json.load(r)


def fetch_all(path):
 """Every page of a LTA list (500 rows each), eight pages at a time."""
 def page(i):
  for attempt in (1, 2, 3):
   try:
    return lta(path, **{"$skip": i * 500}).get("value", [])
   except urllib.error.URLError:
    if attempt == 3:
     raise
    time.sleep(0.5)
 rows, start, done = [], 0, False
 with ThreadPoolExecutor(8) as pool:
  while not done:
   pages = list(pool.map(page, range(start, start + 8)))
   rows += [r for p in pages for r in p]
   done = any(len(p) < 500 for p in pages)
   start += 8
 return rows


def cached(path, fetch):
 """A list kept in /tmp for a day, so a warm Lambda does not fetch it again."""
 if os.path.exists(path) and time.time() - os.path.getmtime(path) < TTL:
  with open(path) as f:
   return json.load(f)
 out = fetch()
 with open(path, "w") as f:
  json.dump(out, f)
 return out


def stops():
 return cached(CACHE, lambda: fetch_all("BusStops"))


# Only the fields the first and last bus times and the journey planner use
ROUTE_FIELDS = ("ServiceNo", "Direction", "StopSequence", "BusStopCode", "Distance",
                "WD_FirstBus", "WD_LastBus", "SAT_FirstBus", "SAT_LastBus", "SUN_FirstBus", "SUN_LastBus")


# LTA only serves the route table whole (about 27,000 rows), so fetch it once a day and keep it.
def bus_route_rows():
 return cached(ROUTES_CACHE, lambda: [{k: r.get(k) for k in ROUTE_FIELDS} for r in fetch_all("BusRoutes")])


def bus_services():
 return cached(SERVICES_CACHE, lambda: fetch_all("BusServices"))


names = {"at": 0, "by_code": {}}


def stop_names():
 if time.time() - names["at"] > TTL:
  names.update(at=time.time(), by_code={s["BusStopCode"]: s["Description"] for s in stops()})
 return names["by_code"]


def arrival(code):
 data = lta("v3/BusArrival", BusStopCode=code)
 try:
  known = stop_names()
 except Exception as e:                    # arrivals are still worth showing without destination names
  print("no stop names", e)
  known = {}
 for service in data.get("Services", []):
  for key in ("NextBus", "NextBus2", "NextBus3"):
   bus = service.get(key) or {}
   if bus.get("DestinationCode") in known:
    bus["Destination"] = known[bus["DestinationCode"]]
 return data


def dist(a, b, c, d):
 a, b, c, d = map(radians, (a, b, c, d))
 h = sin((c - a) / 2) ** 2 + cos(a) * cos(c) * sin((d - b) / 2) ** 2
 return 6371 * 2 * atan2(sqrt(h), sqrt(1 - h))


def norm(t):
 return "".join(c for c in t.lower() if c.isalnum() or c == " ")


def subseq(a, b):
 it = iter(b)
 return all(c in it for c in a)


# Short forms used in LTA stop and road names. Search matches either form.
ABBR = {
 "aft": "after", "apts": "apartments", "ave": "avenue", "bef": "before", "bet": "between", "bldg": "building",
 "blk": "block", "blks": "blocks", "blvd": "boulevard", "bt": "bukit", "cc": "community club", "ch": "church",
 "cl": "close", "cp": "carpark", "cres": "crescent", "ct": "court", "ctr": "centre", "ctrl": "central",
 "cwealth": "commonwealth", "dr": "drive", "est": "estate", "gdn": "garden", "gdns": "gardens", "govt": "government", "gr": "grove",
 "hosp": "hospital", "hts": "heights", "ind": "industrial", "int": "interchange", "jln": "jalan", "kg": "kampong",
 "lib": "library", "lk": "link", "lor": "lorong", "mkt": "market", "mt": "mount", "natl": "national",
 "nth": "north", "opp": "opposite", "pk": "park", "pl": "place", "poly": "polytechnic", "pr": "primary",
 "pt": "point", "rd": "road", "sch": "school", "sec": "secondary", "sg": "sungei", "sq": "square",
 "st": "street saint", "sth": "south", "stn": "station", "svc": "service", "ter": "terminal", "tg": "tanjong",
 "upp": "upper", "v": "village", "amk": "ang mo kio", "cck": "choa chu kang",
}


def search(q):
 tokens = norm(q).split()
 res = []
 for s in stops():
  text = norm(s["Description"] + " " + s["RoadName"] + " " + s["BusStopCode"])
  words = text.split()
  full = " ".join([text] + [ABBR[w] for w in words if w in ABBR])
  exact = typed = 0
  for t in tokens:
   if t in full:
    exact += 1
    typed += t in text
   elif not (len(t) >= 3 and any(w[0] == t[0] and (subseq(t, w) or (len(w) > 3 and subseq(w, t))) for w in words)):
    break
  else:
   res.append((-exact, -typed, s["RoadName"], s["Description"], s))
 res.sort(key=lambda r: r[:4])
 return [view(r[4]) for r in res[:30]]


def view(s, **extra):
 return {"BusStopCode": s["BusStopCode"], "RoadName": s["RoadName"], "Description": s["Description"],
         "Latitude": float(s["Latitude"]), "Longitude": float(s["Longitude"]), **extra}


def onemap_login():
 import boto3
 ssm = boto3.client("ssm")
 get = lambda n: ssm.get_parameter(Name=ONEMAP_PARAM + n, WithDecryption=True)["Parameter"]["Value"]
 return {"email": get("-email"), "password": get("-password")}


def onemap_token(renew=False):
 if renew or time.time() > token["expires"] - 3600:
  req = urllib.request.Request(ONEMAP + "auth/post/getToken", data=json.dumps(onemap_login()).encode(),
                               headers={"Content-Type": "application/json"})
  with urllib.request.urlopen(req, timeout=6) as r:
   d = json.load(r)
  token.update(value=d["access_token"], expires=int(d["expiry_timestamp"]))
 return token["value"]


def onemap_get(path, q, timeout=6):
 """GET a OneMap API with the login token, logging in again once if the token was refused."""
 url = ONEMAP + path + "?" + urllib.parse.urlencode(q)
 for renew in (False, True):
  try:
   req = urllib.request.Request(url, headers={"Authorization": onemap_token(renew)})
   with urllib.request.urlopen(req, timeout=timeout) as r:
    return json.load(r)
  except urllib.error.HTTPError as e:
   if renew or e.code not in (401, 403):
    raise


def places(q):
 found = onemap_get("common/elastic/search", {"searchVal": q, "returnGeom": "Y", "getAddrDetails": "Y", "pageNum": 1}).get("results", [])
 out, seen = [], set()
 for p in found:
  lat, lon = float(p["LATITUDE"]), float(p["LONGITUDE"])
  spot = (round(lat, 3), round(lon, 3))  # OneMap often lists one spot under several names
  if spot not in seen:
   seen.add(spot)
   out.append({"Name": p["SEARCHVAL"], "Address": p["ADDRESS"], "Latitude": lat, "Longitude": lon})
 return out[:3]


def build_first_last(rows):
 """{stop code: [[service, weekday first, last, Saturday first, last, Sunday first, last], ...]}"""
 end, at = {}, {}
 for r in rows:
  route = (r["ServiceNo"], r["Direction"])
  end[route] = max(end.get(route, 0), r["StopSequence"])
  at.setdefault((r["BusStopCode"], r["ServiceNo"]), []).append(r)
 out = {}
 for (code, service), found in at.items():
  # where a route also ends here, show the departing times rather than the arriving ones
  departing = [r for r in found if r["StopSequence"] < end[(service, r["Direction"])]] or found
  seen = set()
  for r in sorted(departing, key=lambda r: r["StopSequence"]):
   if r["Direction"] not in seen:
    seen.add(r["Direction"])
    out.setdefault(code, []).append([service] + [r[d + k] for d in ("WD_", "SAT_", "SUN_") for k in ("FirstBus", "LastBus")])
 return out


routes = {"at": 0, "stops": {}}


def first_last():
 if time.time() - routes["at"] > TTL:
  routes.update(at=time.time(), stops=build_first_last(bus_route_rows()))
 return routes["stops"]


# Station crowd levels, which LTA serves for one line at a time: our line key -> LTA's codes
CROWD_LINES = {"NS": ["NSL"], "EW": ["EWL", "CGL"], "NE": ["NEL"], "CC": ["CCL", "CEL"], "DT": ["DTL"], "TE": ["TEL"],
               "BP": ["BPL"], "SK": ["SLRT"], "PG": ["PLRT"]}
crowd_cache = {}


def crowd(line):
 """{"stations": {"NS1": "l", ...}, "until": ISO time}: low, moderate or high. LTA updates it every 10 minutes."""
 hit = crowd_cache.get(line)
 if hit and time.time() - hit["at"] < 300:
  return hit["body"]
 stations, until = {}, ""
 try:
  for code in CROWD_LINES[line]:
   for r in lta("PCDRealTime", TrainLine=code).get("value", []):
    stations[r["Station"]] = r["CrowdLevel"]
    until = max(until, r.get("EndTime", ""))
 except urllib.error.URLError:
  if hit:
   return hit["body"]
  raise
 body = {"stations": stations, "until": until}
 crowd_cache[line] = {"at": time.time(), "body": body}
 return body


alerts_cache = {"at": 0, "body": None}
# LTA's alert feed carries bus notices as well as train ones.
TRAIN_WORDS = re.compile(r"\b(MRT|LRT|train|trains|NSL|EWL|NEL|CCL|DTL|TEL|BPLRT|SKLRT|PGLRT)\b", re.I)
BUS_WORDS = re.compile(r"\bbus (services?|stops?)\b", re.I)


def train_alerts():
 if time.time() - alerts_cache["at"] > 60:
  # this LTA endpoint fails now and then: try twice, then fall back to the last answer
  try:
   v = lta("TrainServiceAlerts").get("value") or {}
  except urllib.error.URLError:
   time.sleep(0.5)
   try:
    v = lta("TrainServiceAlerts").get("value") or {}
   except urllib.error.URLError:
    if alerts_cache["body"]:
     return alerts_cache["body"]
    raise
  messages = [m.get("Content", "") for m in v.get("Message") or [] if m.get("Content")]
  bus = [m for m in messages if BUS_WORDS.search(m) and not TRAIN_WORDS.search(m)]
  alerts_cache["body"] = {
   "disrupted": v.get("Status") == 2,
   "lines": sorted({s.get("Line") for s in v.get("AffectedSegments") or [] if s.get("Line")}),
   "train": [m for m in messages if m not in bus][:5],
   "bus": bus[:5],
  }
  alerts_cache["at"] = time.time()
 return alerts_cache["body"]


# ---------------------------------------------------------------- journey planning
# Two planners answer /route in the same shape, so the page can switch between them:
#   onemap  OneMap's journey planner, which knows the bus and train timetables (needs the OneMap login)
#   own     ours, built from LTA's bus routes and the MRT and LRT lines, with settings the page can change
# {"journeys": [{"duration": s, "walk": m, "transfers": n, "fare": "1.99" or None,
#   "legs": [{"mode": "walk" | "bus" | "rail", "route": "190" or "NS", "from": place, "to": place,
#             "wait": s, "duration": s, "distance": m, "stops": n, "path": [[lat, lon], ...]}]}]}
# A place is {"name", "lat", "lon", "code"}; code is the bus stop or station code, where there is one.
SG = timezone(timedelta(hours=8))
MODES = {"both": "TRANSIT", "bus": "BUS", "rail": "RAIL"}     # our names -> OneMap's


def line_key(code):
 """The line a route or station code belongs to, as the page's MRT key names it: CG2 -> EW, SW4 -> SK."""
 code = re.sub(r"\d+[A-Z]?$", "", (code or "").strip().upper())
 return {"CG": "EW", "CE": "CC", "SE": "SK", "SW": "SK", "STC": "SK", "PE": "PG", "PW": "PG", "PTC": "PG"}.get(code, code)


def decode_polyline(text):
 """Google's encoded polyline, which OneMap uses for each leg's path -> [[lat, lon], ...]"""
 out, i, lat, lon = [], 0, 0, 0
 while i < len(text):
  for which in (0, 1):
   shift = value = 0
   while True:
    b = ord(text[i]) - 63
    i += 1
    value |= (b & 0x1f) << shift
    shift += 5
    if b < 0x20:
     break
   step = ~(value >> 1) if value & 1 else value >> 1
   if which:
    lon += step
   else:
    lat += step
  out.append([round(lat / 1e5, 5), round(lon / 1e5, 5)])
 return out


def onemap_route(a, b, mode, walk):
 now = datetime.now(SG)
 plan = onemap_get("public/routingsvc/route", {
  "start": f"{a[0]},{a[1]}", "end": f"{b[0]},{b[1]}", "routeType": "pt", "mode": MODES[mode],
  "date": now.strftime("%m-%d-%Y"), "time": now.strftime("%H:%M:%S"), "maxWalkDistance": walk, "numItineraries": 3,
 }, timeout=12)
 journeys = []
 for it in (plan.get("plan") or {}).get("itineraries") or []:
  legs, last_end = [], None
  for leg in it.get("legs") or []:
   kind = {"WALK": "walk", "BUS": "bus"}.get(leg.get("mode"), "rail")
   route = str(leg.get("routeShortName") or leg.get("route") or "")
   def place(p):
    code = str(p.get("stopCode") or "")
    if kind == "bus" and not re.fullmatch(r"\d{5}", code):
     code = ""
    return {"name": p.get("name") or "", "lat": p.get("lat"), "lon": p.get("lon"), "code": code}
   start, end = leg.get("startTime"), leg.get("endTime")
   legs.append({
    "mode": kind, "route": line_key(route) if kind == "rail" else route,
    "from": place(leg.get("from") or {}), "to": place(leg.get("to") or {}),
    "wait": max(0, round((start - last_end) / 1000)) if start and last_end and kind != "walk" else 0,
    "duration": round(leg.get("duration") or 0), "distance": round(leg.get("distance") or 0),
    "stops": len(leg.get("intermediateStops") or []) + 1 if kind != "walk" else 0,
    "path": decode_polyline((leg.get("legGeometry") or {}).get("points") or ""),
   })
   last_end = end or last_end
  journeys.append({"duration": round(it.get("duration") or 0), "walk": round(it.get("walkDistance") or 0),
                   "transfers": it.get("transfers") or max(0, sum(l["mode"] != "walk" for l in legs) - 1),
                   "fare": it.get("fare") or None, "legs": legs})
 return {"planner": "onemap", "journeys": journeys}


# Our own planner. Everything is a guess from distances and LTA's published frequencies, so these are the knobs.
WALK_MPS = 1.25              # walking speed, 4.5 km/h
WALK_DETOUR = 1.3            # streets do not run in straight lines
BUS_KMH = 18                 # average bus speed, stops and traffic lights included
RAIL_KMH = {"MRT": 50, "LRT": 25}
RAIL_DWELL = 35              # s at each station on the way
RAIL_WAIT = {"MRT": 180, "LRT": 240}   # average wait on the platform, s
ACCESS = 120                 # s between the street and the platform
INTERCHANGE = 150            # s to walk between the lines of one station
LINK_KM = 0.4                # longest walk between stops and stations when changing
DEFAULT_HEADWAY = 12         # minutes, where LTA gives no frequency
LRT_LINES = ("BP", "SK", "PG")
CELL = 0.004                 # degrees, about 445 m: the grid used to find what is near a point

# MRT and LRT lines and station exits. build.py writes them in from bus-index.html; run locally, they are read from the page.
RAIL = None


def rail_from_page(html):
 grab = lambda name: json.loads(re.search(r"const " + name + r" = (\{.*?\});\n", html).group(1))
 network = grab("NETWORK")
 return {"lines": {k: v["edges"] for k, v in network["lines"].items()}, "stations": network["stations"], "exits": grab("EXITS")}


def rail():
 global RAIL
 if RAIL is None:
  with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bus-index.html"), encoding="utf-8") as f:
   RAIL = rail_from_page(f.read())
 return RAIL


def km(a, b):
 """Straight-line distance; flat-earth is close enough across Singapore."""
 return sqrt(((a[0] - b[0]) * 110.57) ** 2 + ((a[1] - b[1]) * 111.30 * 0.99972) ** 2)


def walk_seconds(metres):
 return metres * WALK_DETOUR / WALK_MPS


def numbers(text):
 return [int(n) for n in re.findall(r"\d+", text or "") if int(n) > 0]


def period(now):
 """Which of LTA's four frequency columns applies now"""
 m = now.hour * 60 + now.minute
 return "AM_Peak_Freq" if 390 <= m <= 510 else "AM_Offpeak_Freq" if m < 1020 and m > 510 else \
  "PM_Peak_Freq" if 1020 <= m <= 1140 else "PM_Offpeak_Freq"


def headway(row, column):
 """Minutes between buses, or None when the service runs only at other times of day (such as peak-hour services)."""
 if not row:
  return DEFAULT_HEADWAY
 found = {c: numbers(row.get(c)) for c in ("AM_Peak_Freq", "AM_Offpeak_Freq", "PM_Peak_Freq", "PM_Offpeak_Freq")}
 if found[column]:
  return sum(found[column]) / len(found[column])
 return None if any(found.values()) else DEFAULT_HEADWAY


network_cache = {"at": 0, "net": None}


def network():
 """The graph: a node for each bus stop and station, and one for being on each bus or train at each of its stops.
 Edges are (to, seconds, kind, key): walk (key = metres), board and alight (key = the route), ride."""
 if network_cache["net"] and time.time() - network_cache["at"] < TTL:
  return network_cache["net"]
 pos, label, adj = [], [], []

 def node(at, place):
  pos.append(at)
  label.append(place)
  adj.append([])
  return len(pos) - 1

 stop_node = {}
 for s in stops():
  at = (float(s["Latitude"]), float(s["Longitude"]))
  if at[0] and at[1]:
   stop_node[s["BusStopCode"]] = node(at, {"name": s["Description"], "code": s["BusStopCode"], "lat": at[0], "lon": at[1]})

 r = rail()
 kind = {c: "LRT" if line in LRT_LINES else "MRT" for line, edges in r["lines"].items() for e in edges for c in e}
 exits = {k.lower(): v for k, v in r["exits"].items()}
 station_node, doors = {}, {}
 for code, (name, lat, lon) in r["stations"].items():
  if code in kind:
   n = station_node[code] = node((lat, lon), {"name": f"{name} {kind[code]}", "code": code, "lat": lat, "lon": lon})
   # where the station meets the street: its exits, or its centre when the exits are not known
   doors[n] = [(la, lo) for _, la, lo in exits.get(f"{name} {kind[code]}".lower(), [])] or [(lat, lon)]

 # buses: one pattern for each service and direction, in stop order
 patterns = {}
 order, serves = {}, {}         # route -> {stop code: [places in its order]}; stop code -> routes calling there
 for row in bus_route_rows():
  if row["BusStopCode"] in stop_node:
   patterns.setdefault((row["ServiceNo"], int(row["Direction"])), []).append(row)
 for (service, direction), rows in patterns.items():
  rows.sort(key=lambda row: int(row["StopSequence"]))
  key = ("bus", service, direction)
  last = None
  for i, row in enumerate(rows):
   s = stop_node[row["BusStopCode"]]
   order.setdefault(key, {}).setdefault(row["BusStopCode"], []).append(i)
   serves.setdefault(row["BusStopCode"], set()).add(key)
   on = node(pos[s], label[s])
   if i < len(rows) - 1:
    adj[s].append((on, 0, "board", key))
   if i:
    adj[on].append((s, 0, "alight", key))
    try:
     along = float(row["Distance"]) - float(rows[i - 1]["Distance"])
    except (TypeError, ValueError):
     along = 0
    if not 0 < along < 20:          # no usable distance: estimate it from the map
     along = km(pos[last], pos[on]) * 1.25
    adj[last].append((on, max(30, along / BUS_KMH * 3600), "ride", key))
   last = on

 # trains: lines are drawn as station pairs, ridden either way
 for line, edges in r["lines"].items():
  key = ("rail", line)
  on = {}
  for c in {c for e in edges for c in e}:
   s = station_node[c]
   on[c] = node(pos[s], label[s])
   adj[s].append((on[c], 0, "board", key))
   adj[on[c]].append((s, 0, "alight", key))
  for a, b in edges:
   seconds = km(pos[on[a]], pos[on[b]]) * 1.1 / RAIL_KMH[kind[a]] * 3600 + RAIL_DWELL
   adj[on[a]].append((on[b], seconds, "ride", key))
   adj[on[b]].append((on[a], seconds, "ride", key))

 # walks between stops and stations close enough to change between
 grid = {}
 places = list(stop_node.values()) + list(station_node.values())
 for n in places:
  grid.setdefault((int(pos[n][0] / CELL), int(pos[n][1] / CELL)), []).append(n)
 is_station = set(station_node.values())

 def link(a, b):
  """(seconds, metres) to walk between two places, counting the walk down to the platform"""
  if a in is_station and b in is_station and label[a]["name"] == label[b]["name"]:
   return INTERCHANGE, 0
  ends_a, ends_b = doors.get(a, [pos[a]]), doors.get(b, [pos[b]])
  metres = 1000 * min(km(x, y) for x in ends_a for y in ends_b)
  return walk_seconds(metres) + ACCESS * ((a in is_station) + (b in is_station)), round(metres)

 for (i, j), here in grid.items():
  near = [m for di in (-1, 0, 1) for dj in (-1, 0, 1) for m in grid.get((i + di, j + dj), [])]
  for a in here:
   for b in near:
    if a < b and km(pos[a], pos[b]) <= LINK_KM:
     seconds, metres = link(a, b)
     adj[a].append((b, seconds, "walk", metres))
     adj[b].append((a, seconds, "walk", metres))

 services = {(s["ServiceNo"], int(s["Direction"])): s for s in bus_services()}
 net = {"pos": pos, "label": label, "adj": adj, "grid": grid, "doors": doors, "services": services, "kind": kind,
        "order": order, "serves": serves}
 network_cache.update(at=time.time(), net=net)
 return net


def nearby_places(net, at, metres):
 """Stops and stations within a walk of a point: {node: (seconds, metres)}"""
 reach = int(metres / 1000 / (CELL * 110)) + 1
 i, j = int(at[0] / CELL), int(at[1] / CELL)
 out = {}
 for di in range(-reach, reach + 1):
  for dj in range(-reach, reach + 1):
   for n in net["grid"].get((i + di, j + dj), []):
    m = 1000 * min(km(at, d) for d in net["doors"].get(n, [net["pos"][n]]))
    if m <= metres:
     out[n] = (walk_seconds(m) + (ACCESS if n in net["doors"] else 0), round(m))
 return out


def own_route(a, b, mode, walk, transfer_minutes):
 """Up to three journeys, each by a different main ride. With nothing in reach, the walk is allowed to grow."""
 out = plan_own(a, b, mode, walk, transfer_minutes)
 longer = walk
 while not any(any(l["mode"] != "walk" for l in j["legs"]) for j in out["journeys"]) and longer < 1500:
  longer = min(1500, longer * 2)
  wider = plan_own(a, b, mode, longer, transfer_minutes)
  if any(any(l["mode"] != "walk" for l in j["legs"]) for j in wider["journeys"]):
   out = dict(wider, walkWidened=longer)
 return out


def plan_own(a, b, mode, walk, transfer_minutes):
 net = network()
 pos, label, adj = net["pos"], net["label"], net["adj"]
 column = period(datetime.now(SG))
 penalty = transfer_minutes * 60
 waits = {}

 def wait(key):
  """Average wait for a bus or train, or None when it is not running now"""
  if key not in waits:
   if key[0] == "bus":
    h = headway(net["services"].get(key[1:]), column)
    waits[key] = None if h is None else h * 30
   else:
    waits[key] = RAIL_WAIT["LRT" if key[1] in LRT_LINES else "MRT"]
  return waits[key]

 allowed = {"both": ("bus", "rail"), "bus": ("bus",), "rail": ("rail",)}[mode]
 start, finish = nearby_places(net, a, walk), nearby_places(net, b, walk)
 start_place = {"name": "Start", "lat": a[0], "lon": a[1], "code": ""}
 end_place = {"name": "End", "lat": b[0], "lon": b[1], "code": ""}

 def search(banned):
  """Dijkstra from the start to the end. Cost is time plus the transfer penalty at each boarding.
  A state is (node, walked): walked is 1 after a walk, which may not be followed by another walk,
  so every walk is one stretch, from the start, to the end, or between two rides."""
  best, came = {}, {}
  heap = []
  for n, (seconds, metres) in start.items():
   best[n, 1] = seconds
   came[n, 1] = (None, (n, seconds, "walk", metres))
   heap.append((seconds, n, 1))
  heapq.heapify(heap)
  done_cost, done_at = float("inf"), None
  while heap:
   cost, n, walked = heapq.heappop(heap)
   if cost >= done_cost:
    break
   if cost > best.get((n, walked), float("inf")):
    continue
   if not walked and n in finish and cost + finish[n][0] < done_cost:
    done_cost, done_at = cost + finish[n][0], n
   for edge in adj[n]:
    to, seconds, kind, key = edge
    if kind == "walk" and walked:
     continue
    if kind == "board":
     if key[0] not in allowed or key in banned:
      continue
     w = wait(key)
     if w is None:
      continue
     seconds = w + penalty
    c = cost + seconds
    state = (to, int(kind == "walk"))
    if c < best.get(state, float("inf")):
     best[state] = c
     came[state] = ((n, walked), edge)
     heapq.heappush(heap, (c, to, state[1]))
  if done_at is None:
   return None
  edges, state = [], (done_at, 0)
  while state is not None:
   prev, edge = came[state]
   edges.append(edge)
   state = prev
  edges.reverse()
  return journey(edges, finish[done_at], banned)

 def journey(edges, last_walk, banned):
  legs, leg = [], None

  def walk_leg(to, seconds, metres):
   nonlocal leg
   if leg and leg["mode"] == "walk":
    leg.update(to=to, duration=leg["duration"] + seconds, distance=leg["distance"] + metres)
   else:
    leg = {"mode": "walk", "route": "", "from": legs[-1]["to"] if legs else start_place, "to": to, "wait": 0,
           "duration": seconds, "distance": metres, "stops": 0, "path": [[(legs[-1]["to"] if legs else start_place)[k] for k in ("lat", "lon")]]}
    legs.append(leg)
   leg["path"].append([to["lat"], to["lon"]])

  for to, seconds, kind, key in edges:
   if kind == "walk":
    walk_leg(label[to], seconds, key)
   elif kind == "board":
    leg = {"mode": key[0], "route": key[1], "from": label[to], "to": label[to], "wait": wait(key), "duration": 0,
           "distance": 0, "stops": 0, "path": [[label[to]["lat"], label[to]["lon"]]], "direction": key[2] if key[0] == "bus" else None}
    legs.append(leg)
   elif kind == "ride":
    leg["duration"] += seconds
    leg["stops"] += 1
    leg["distance"] += round(1000 * km(leg["path"][-1], pos[to]))
    leg["path"].append(list(pos[to]))
    leg["to"] = label[to]
   elif kind == "alight":
    leg = None
  walk_leg(end_place, *last_walk)
  for l in legs:
   l["duration"] = round(l["duration"])
   l["wait"] = round(l["wait"])
   if l["mode"] == "walk" and l["distance"] < 15 and l["from"] is start_place:
    l["skip"] = True
  legs = [l for l in legs if not l.pop("skip", False)]
  for l in legs:
   if l["mode"] == "bus":
    # other buses from this stop that also reach the stop where this ride ends: any of them will do
    a, b = l["from"]["code"], l["to"]["code"]
    same = sorted((k for k in net["serves"].get(a, ()) if k[1] != l["route"] and k not in banned and wait(k) is not None
                   and any(j > i for i in net["order"][k][a] for j in net["order"][k].get(b, []))),
                  key=lambda k: (len(k[1]), k[1]))
    l["also"] = [k[1] for k in same]
    l["keys"] = [("bus", l["route"], l["direction"])] + same
    # buses arrive independently, so with several to choose from the wait is shorter
    l["wait"] = round(max(60, 30 / sum(1 / headway(net["services"].get(k[1:]), column) for k in l["keys"])))
  rides = [l for l in legs if l["mode"] != "walk"]
  return {"duration": sum(l["duration"] + l["wait"] for l in legs), "walk": sum(l["distance"] for l in legs if l["mode"] == "walk"),
          "transfers": max(0, len(rides) - 1), "fare": None, "legs": legs}

 journeys, banned, seen = [], set(), set()
 for _ in range(4):
  j = search(banned)
  if not j:
   break
  rides = [l for l in j["legs"] if l["mode"] != "walk"]
  sign = tuple((l["mode"], frozenset([l["route"]] + l.get("also", []))) for l in rides)
  if sign not in seen and (not journeys or j["duration"] <= journeys[0]["duration"] * 1.5 + 600):
   seen.add(sign)
   journeys.append(j)
  if not rides or len(journeys) == 3:
   break
  # next time, leave out this journey's longest ride (and the buses that could stand in for it) to find a different way
  main = max(rides, key=lambda l: l["duration"])
  banned.update(main["keys"] if main["mode"] == "bus" else [("rail", main["route"])])
 # walking all the way is a journey too, when it is short
 direct = 1000 * km(a, b)
 if direct <= max(walk, 1000) and not any(not any(l["mode"] != "walk" for l in j["legs"]) for j in journeys):
  seconds = round(walk_seconds(direct))
  # a ride that is no quicker than walking is not worth offering
  journeys = [j for j in journeys if j["duration"] < seconds]
  journeys.append({"duration": seconds, "walk": round(direct), "transfers": 0, "fare": None, "legs": [
   {"mode": "walk", "route": "", "from": start_place, "to": end_place, "wait": 0, "duration": seconds,
    "distance": round(direct), "stops": 0, "path": [list(a), list(b)]}]})
 # best first, by the same measure the search used: time, plus the transfer penalty for each change
 journeys.sort(key=lambda j: j["duration"] + penalty * j["transfers"])
 for j in journeys:
  for l in j["legs"]:
   l.pop("direction", None)
   l.pop("keys", None)
 return {"planner": "own", "journeys": journeys}


def point(text):
 lat, lon = (float(v) for v in (text or "").split(","))
 if not (1.1 < lat < 1.5 and 103.5 < lon < 104.2):
  raise ValueError("outside Singapore")
 return lat, lon


def lambda_handler(event, context):
 p = event.get("queryStringParameters") or {}
 path = event.get("path") or ""
 try:
  if path.endswith("/nearby"):
   try:
    lat, lon = float(p["lat"]), float(p["lon"])
   except (KeyError, TypeError, ValueError):
    return resp(400, {"error": "lat and lon query parameters are required numbers"})
   r = max(0.1, min(float(p.get("radius", 0.5)), 5.0))
   res = []
   for s in stops():
    d = dist(lat, lon, float(s["Latitude"]), float(s["Longitude"]))
    if d <= r:
     res.append(view(s, Distance=round(d * 1000)))
   res.sort(key=lambda s: s["Distance"])
   return resp(200, {"stops": res})
  if path.endswith("/arrival"):
   if not p.get("busStopCode"):
    return resp(400, {"error": "busStopCode query parameter is required"})
   return resp(200, arrival(p["busStopCode"]))
  if path.endswith("/search"):
   q = (p.get("q") or "").strip()[:40]
   if len(q) < 2:
    return resp(400, {"error": "q must be at least 2 characters"})
   return resp(200, {"stops": search(q)})
  if path.endswith("/places"):
   q = (p.get("q") or "").strip()[:80]
   if len(q) < 3:
    return resp(400, {"error": "q must be at least 3 characters"})
   if not ONEMAP_PARAM:
    return resp(503, {"error": "place search is not configured"})
   return resp(200, {"places": places(q)})
  if path.endswith("/stop"):
   if not p.get("code"):
    return resp(400, {"error": "code query parameter is required"})
   for s in stops():
    if s["BusStopCode"] == p["code"]:
     return resp(200, view(s))
   return resp(404, {"error": "bus stop not found"})
  if path.endswith("/firstlast"):
   if not p.get("code"):
    return resp(400, {"error": "code query parameter is required"})
   return resp(200, {"services": first_last().get(p["code"], [])})
  if path.endswith("/alerts"):
   return resp(200, train_alerts())
  if path.endswith("/route"):
   try:
    a, b = point(p.get("from")), point(p.get("to"))
    walk = max(100, min(int(p.get("walk", 600)), 1500))
    transfer = max(0.0, min(float(p.get("transfer", 5)), 30.0))
   except (TypeError, ValueError):
    return resp(400, {"error": "from and to must be lat,lon in Singapore; walk and transfer numbers"})
   mode = p.get("mode", "both")
   if mode not in MODES:
    return resp(400, {"error": "mode must be one of " + ", ".join(MODES)})
   if p.get("planner") == "onemap":
    if not ONEMAP_PARAM:
     return resp(503, {"error": "OneMap journey planning is not configured"})
    return resp(200, onemap_route(a, b, mode, walk))
   return resp(200, own_route(a, b, mode, walk, transfer))
  if path.endswith("/crowd"):
   if p.get("line") not in CROWD_LINES:
    return resp(400, {"error": "line must be one of " + ", ".join(CROWD_LINES)})
   return resp(200, crowd(p["line"]))
  return resp(404, {"error": "not found"})
 except urllib.error.URLError as e:
  print("upstream error", e)
  return resp(502, {"error": "upstream API error"})
 except Exception as e:
  print("error", e)
  return resp(500, {"error": "internal server error"})
