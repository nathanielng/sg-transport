import gzip, heapq, http.client, json, os, re, threading, time, traceback, urllib.error, urllib.request, urllib.parse
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from datetime import datetime, timedelta, timezone
from math import radians, cos, sin, sqrt, atan2

KEY = os.environ.get("LTA_API_KEY", "")   # set on the Lambda; empty only when the code is imported to build or test it
BASE = "https://datamall2.mytransport.sg/ltaodataservice/"
CACHE = "/tmp/stops.json"
ROUTES_CACHE = "/tmp/bus_routes.json"
SERVICES_CACHE = "/tmp/bus_services.json"
TTL = 86400
ONEMAP = "https://www.onemap.gov.sg/api/"
# Parameter Store prefix of the OneMap login (<prefix>-email, <prefix>-password). Empty = place search is off.
ONEMAP_PARAM = os.environ.get("ONEMAP_PARAM_PREFIX", "")
token = {"value": "", "expires": 0}
# What an upstream call can fail with: HTTP errors, timeouts, dropped connections and half-read answers
UPSTREAM = (OSError, http.client.HTTPException, json.JSONDecodeError)
STOP_CODE = re.compile(r"\d{5}")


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
   except UPSTREAM:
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


# Only the fields the first and last bus times and the journey planner use
ROUTE_FIELDS = ("ServiceNo", "Direction", "StopSequence", "BusStopCode", "Distance",
                "WD_FirstBus", "WD_LastBus", "SAT_FirstBus", "SAT_LastBus", "SUN_FirstBus", "SUN_LastBus")
# LTA's bus lists, and the fields every row of each must have
LISTS = {"BusStops": ("BusStopCode", "RoadName", "Description", "Latitude", "Longitude"), "BusRoutes": ROUTE_FIELDS,
         "BusServices": ("ServiceNo", "Direction")}


def from_lta(name):
 """One of LISTS, from LTA. LTA only serves them whole: the route table alone is about 27,000 rows."""
 rows = fetch_all(name)
 return [{k: r.get(k) for k in ROUTE_FIELDS} for r in rows] if name == "BusRoutes" else rows


# Fetching the lists takes about 88 calls to LTA, which a new Lambda would make before its first answer. So on AWS a
# copy of each is kept in S3. datafn.py writes them: when the stack is deployed, and whenever this code asks it to.
SHARED_BUCKET = os.environ.get("BUS_DATA_BUCKET", "")   # empty = no shared copy, as when run locally
REFRESH_FUNCTION = os.environ.get("BUS_DATA_FUNCTION", "")


def shared_key(name):
 return f"bus-data/{name}.json.gz"
# ---- end of the part that build.py also puts in the data function


RETRY = 600                  # s an out-of-date copy is used for before looking for a newer one
asked = {"at": 0}


def aws(service):
 import boto3
 from botocore.config import Config
 # give up quickly: without the shared copy there is still LTA to ask
 return boto3.client(service, config=Config(connect_timeout=2, read_timeout=4, retries={"total_max_attempts": 2}))


def ask_refresh():
 """Have the data function fetch the lists again, without waiting for it"""
 if not REFRESH_FUNCTION or time.time() - asked["at"] < RETRY:
  return
 asked["at"] = time.time()
 try:
  aws("lambda").invoke(FunctionName=REFRESH_FUNCTION, InvocationType="Event", Payload=b"{}")
 except Exception as e:
  print("could not ask for new bus data", repr(e))


def shared_copy(name):
 """(rows, when they were stored) from S3, or (None, 0) if there is no usable copy. An old copy is still used, as bus
 stops and routes change little and LTA takes many seconds, but a new one is asked for."""
 if not SHARED_BUCKET:
  return None, 0
 try:
  found = aws("s3").get_object(Bucket=SHARED_BUCKET, Key=shared_key(name))
  rows, stored = json.loads(gzip.decompress(found["Body"].read())), found["LastModified"].timestamp()
  if not (rows and isinstance(rows, list) and all(k in rows[0] for k in LISTS[name])):
   raise ValueError("not the list expected")
 except Exception as e:      # missing, damaged or out of reach
  print("no shared copy of", name, repr(e))
  rows, stored = None, 0
 if time.time() - stored > TTL:
  ask_refresh()
 return rows, stored


locks = {}


def cached(path, fetch, name=None):
 """A list kept in /tmp until it is a day old, so a warm Lambda does not fetch it again. With a name, the shared copy
 is tried before fetch."""
 with locks.setdefault(path, threading.Lock()):     # local_server.py answers several requests at once: fetch only once
  if os.path.exists(path) and time.time() - os.path.getmtime(path) < TTL:
   try:
    with open(path) as f:
     return json.load(f)
   except ValueError:              # a damaged file: fetch it again rather than fail for the rest of the day
    pass
  out, stored = shared_copy(name) if name else (None, 0)
  if out is None:
   out, stored = fetch(), time.time()
  # write a temporary file and swap it in, so a request running at the same time never reads half a file
  part = f"{path}.{os.getpid()}.{time.monotonic_ns()}.part"
  with open(part, "w") as f:
   json.dump(out, f)
  # the file is as old as its data, so that it is replaced when the data is a day old
  stored = max(stored, time.time() - TTL + RETRY)
  os.utime(part, (stored, stored))
  os.replace(part, path)
  return out


def data_time(*paths):
 """When the oldest of these files' data was fetched; what is worked out from them goes out of date with it"""
 return min([time.time()] + [os.path.getmtime(p) for p in paths if os.path.exists(p)])


def stops():
 return cached(CACHE, lambda: from_lta("BusStops"), "BusStops")


def bus_route_rows():
 return cached(ROUTES_CACHE, lambda: from_lta("BusRoutes"), "BusRoutes")


def bus_services():
 return cached(SERVICES_CACHE, lambda: from_lta("BusServices"), "BusServices")


names = {"at": 0, "by_code": {}}


def stop_names():
 if time.time() - names["at"] > TTL:
  by_code = {s["BusStopCode"]: s["Description"] for s in stops()}
  names.update(at=data_time(CACHE), by_code=by_code)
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


# ---------------------------------------------------------------- bus services by number
# "8", "123", "117M", "bus 8", "117 m". Services have at most a few letters around up to three digits (CT8, NR7, 400e).
SERVICE_QUERY = re.compile(r"(?:(?:bus|svc|service)\s*)?([a-z]{0,3}\d{1,3}\s?[a-z]{0,2})", re.I)
SERVICES_SHOWN = 8


def service_key(no):
 return re.sub(r"\s", "", no).upper()


def service_order(no):
 """8 before 8A before 80 before 117"""
 letters, digits, rest = re.fullmatch(r"(\D*)(\d*)(.*)", no, re.S).groups()
 return letters.upper(), int(digits or 0), rest.upper()


def find_services(q):
 """Bus services whose number is q, then its variants (8A for 8), then other numbers that start with it."""
 asked = SERVICE_QUERY.fullmatch(q.strip())
 if not asked:
  return []
 key = service_key(asked[1])
 found = {}
 for s in bus_services():
  no = service_key(s["ServiceNo"])
  if no.startswith(key):
   rank = 0 if no == key else 2 if no[len(key)].isdigit() else 1
   found.setdefault((rank, service_order(s["ServiceNo"])), []).append(s)
 names = stop_names() if found else {}
 out = []
 for (rank, _), rows in sorted(found.items())[:SERVICES_SHOWN]:
  s = min(rows, key=lambda r: int(r["Direction"]))
  name = lambda k: names.get(s.get(k), "")
  out.append({"ServiceNo": s["ServiceNo"], "From": name("OriginCode"), "To": name("DestinationCode"),
              "Loop": (s.get("LoopDesc") or "").strip(), "BothWays": len(rows) > 1, "exact": rank == 0})
 return out


service_index = {"at": 0, "routes": {}, "stops": {}, "spelt": {}}


def service_routes():
 """{service number in capitals: {direction: [stop code, ...] in order}}, and {stop code: LTA's row for the stop}"""
 if time.time() - service_index["at"] > TTL:
  known = {s["BusStopCode"]: s for s in stops()}
  rows, found, spelt = {}, {}, {}
  for r in bus_route_rows():
   spelt[service_key(r["ServiceNo"])] = r["ServiceNo"]      # as LTA writes it: 400e, not 400E
   rows.setdefault((service_key(r["ServiceNo"]), int(r["Direction"])), []).append(r)
  for (no, direction), along in rows.items():
   along.sort(key=lambda r: int(r["StopSequence"]))
   found.setdefault(no, {})[direction] = [r["BusStopCode"] for r in along if r["BusStopCode"] in known]
  service_index.update(at=data_time(CACHE, ROUTES_CACHE), routes=found, stops=known, spelt=spelt)
 return service_index["routes"], service_index["stops"]


def service_route(no):
 """A service's stops in each direction, or None if there is no such service"""
 found, known = service_routes()
 ways = found.get(service_key(no))
 if not ways:
  return None
 info = {}
 try:
  info = {int(s["Direction"]): s for s in bus_services() if service_key(s["ServiceNo"]) == service_key(no)}
 except UPSTREAM as e:                     # the stops are what matters
  print("no bus services", repr(e))
 first = info[min(info)] if info else {}
 return {"ServiceNo": service_index["spelt"][service_key(no)], "Operator": first.get("Operator") or "",
         "Category": first.get("Category") or "", "Loop": (first.get("LoopDesc") or "").strip(),
         "directions": [{"direction": d, "stops": [view(known[c]) for c in ways[d]]} for d in sorted(ways) if ways[d]]}


# Where a service's buses are. LTA has no list of them: it gives, for one stop at a time, the next three buses and the
# position of each. So several stops along the route are asked at once, and a bus that more than one of them knows of is
# counted once.
STOPS_ASKED = 8              # calls to LTA for one look at a direction, at most
ASK_EVERY = 4                # km of route between the stops asked: 13 minutes at BUS_KMH, so three buses usually cover it
SAME_BUS = 0.4               # km along the route within which two stops are taken to speak of one bus
BUSES_KEPT = 15              # s an answer is used again
buses_cache = {}


def ask_at(codes, elsewhere):
 """Which stops of a direction to ask: [place in codes]. The last stop is left out, as buses end there and LTA lists
 only departures. Stops the service calls at once are better, as their buses can only be going one way."""
 _, known = service_routes()
 at = [(float(known[c]["Latitude"]), float(known[c]["Longitude"])) for c in codes]
 along = [0]
 for a, b in zip(at, at[1:]):
  along.append(along[-1] + km(a, b))
 last = max(1, len(codes) - 2)
 n = max(1, min(STOPS_ASKED, round(along[last] / ASK_EVERY)))
 shared = lambda i: codes[i] in elsewhere or codes.count(codes[i]) > 1
 chosen = set()
 for k in range(1, n + 1):
  want = along[last] * k / n
  chosen.add(min(range(1, last + 1), key=lambda i: abs(along[i] - want) + (1 if shared(i) else 0)))
 return sorted(chosen), at, along


def on_route(spot, at, along, before, expected):
 """(km along the route, place of the next stop) of a bus on its way to stop `before`, or None if it is not on the way.
 Where the route passes one road twice, it is taken to be on the pass nearer to where its arrival time puts it."""
 best = None
 for i in range(before):
  a, b = at[i], at[i + 1]
  dy, dx = (b[0] - a[0]) * 110.57, (b[1] - a[1]) * 111.27
  py, px = (spot[0] - a[0]) * 110.57, (spot[1] - a[1]) * 111.27
  long = dx * dx + dy * dy
  t = max(0, min(1, (px * dx + py * dy) / long)) if long else 0
  off = sqrt((px - t * dx) ** 2 + (py - t * dy) ** 2)
  # roads bend between stops, most of all on an expressway
  if off > 0.3 + 0.25 * sqrt(long):
   continue
  here = along[i] + t * sqrt(long)
  rank = off + abs(here - expected) * 0.1
  if best is None or rank < best[0]:
   best = (rank, here, i + 1)
 return best and best[1:]


def look_for_buses(no, codes, elsewhere):
 chosen, at, along = ask_at(codes, elsewhere)

 def ask(i):
  try:
   found = lta("v3/BusArrival", BusStopCode=codes[i], ServiceNo=no).get("Services") or []
   return [s for s in found if service_key(s.get("ServiceNo") or "") == service_key(no)]
  except UPSTREAM as e:
   return e

 with ThreadPoolExecutor(STOPS_ASKED) as pool:
  answers = list(pool.map(ask, chosen))
 failed = [a for a in answers if isinstance(a, Exception)]
 if len(failed) == len(answers):
  raise failed[0]
 now = datetime.now(SG)
 out, due, unplaced = [], False, False
 for i, services in zip(chosen, answers):
  if isinstance(services, Exception):
   continue
  for bus in [s.get(k) or {} for s in services for k in ("NextBus", "NextBus2", "NextBus3")]:
   # at a stop both directions share, the destination tells them apart
   if not bus.get("EstimatedArrival") or (codes[i] in elsewhere and bus.get("DestinationCode") != codes[-1]):
    continue
   due = True
   here = i
   visits = [j for j, c in enumerate(codes) if c == codes[i]]
   if len(visits) > 1:                     # a loop that calls here twice: VisitNumber says which time
    here = visits[min(int(bus.get("VisitNumber") or 1), len(visits)) - 1]
   try:
    seconds = max(0, (datetime.fromisoformat(bus["EstimatedArrival"]) - now).total_seconds())
    spot = (float(bus.get("Latitude") or 0), float(bus.get("Longitude") or 0))
   except (TypeError, ValueError):
    continue
   expected = along[here] - seconds / 3600 * BUS_KMH
   # Monitored 0: from the timetable, not from tracking the bus
   placed = on_route(spot, at, along, here, expected) if spot[0] and spot[1] and bus.get("Monitored") != 0 else None
   # far too long a wait for the distance: it is still on its trip the other way, on the same roads
   if placed and seconds > 600 and (along[here] - placed[0]) / (seconds / 3600) < 5:
    continue
   if not placed:
    unplaced = unplaced or expected > 0.5       # it should have set off by now
    continue
   same = [b for b in out if (i, here) not in b["seen"] and abs(b["along"] - placed[0]) < SAME_BUS]
   if same:                                # the stop asked before is nearer to it, so that answer is kept
    min(same, key=lambda b: abs(b["along"] - placed[0]))["seen"].add((i, here))
    continue
   out.append({"Latitude": spot[0], "Longitude": spot[1], "next": placed[1], "Load": bus.get("Load") or "",
               "Type": bus.get("Type") or "", "Feature": bus.get("Feature") or "", "along": placed[0], "seen": {(i, here)}})
 out.sort(key=lambda b: b["along"])
 for b in out:
  del b["along"], b["seen"]
 return {"buses": out, "due": due, "unplaced": unplaced, "partial": bool(failed)}


def live_buses(no, direction):
 """{"buses": [{"Latitude", "Longitude", "next": place of the next stop in the direction's list, "Load", "Type",
 "Feature"}], "due": LTA lists buses, "unplaced": some have no usable position, "partial": some stops did not answer,
 "age": seconds since LTA was asked}, or None if there is no such service and direction"""
 found, _ = service_routes()
 ways = found.get(service_key(no)) or {}
 codes = ways.get(direction)
 if not codes or len(codes) < 2:
  return None
 key = (service_key(no), direction)
 hit = buses_cache.get(key)
 if not hit or time.time() - hit["at"] > BUSES_KEPT:
  elsewhere = {c for d, other in ways.items() if d != direction for c in other}
  asked = time.time()
  hit = buses_cache[key] = {"at": asked, "body": look_for_buses(service_index["spelt"][key[0]], codes, elsewhere)}
 return dict(hit["body"], age=round(time.time() - hit["at"]))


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
  try:
   lat, lon = float(p["LATITUDE"]), float(p["LONGITUDE"])
  except (KeyError, TypeError, ValueError):   # a result with no usable position cannot be shown on the map
   continue
  spot = (round(lat, 3), round(lon, 3))  # OneMap often lists one spot under several names
  if spot not in seen:
   seen.add(spot)
   out.append({"Name": p.get("SEARCHVAL") or p.get("ADDRESS") or q, "Address": p.get("ADDRESS") or "", "Latitude": lat, "Longitude": lon})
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
  found = build_first_last(bus_route_rows())
  routes.update(at=data_time(ROUTES_CACHE), stops=found)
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
 except UPSTREAM:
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
  except UPSTREAM:
   time.sleep(0.5)
   try:
    v = lta("TrainServiceAlerts").get("value") or {}
   except UPSTREAM:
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
#             "wait": s, "duration": s, "distance": m, "stops": n, "path": [[lat, lon], ...],
#             "via": [place, ...]}]}]}                        rides only: the stops or stations in between, in order
# Our planner's bus legs also have "also", the other services that will do, and "alsoOther", those of them that
# do not call at the same stops on the way. OneMap's journeys also have "startsIn", the seconds from now until you set
# off: its durations start then, while ours start now and include the usual wait.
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


def onemap_route(a, b, mode, walk, when=None):
 """Up to three journeys, for leaving now, or at `when`"""
 now = when or datetime.now(SG)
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
   via = leg.get("intermediateStops") or []
   legs.append({
    "mode": kind, "route": line_key(route) if kind == "rail" else route,
    "from": place(leg.get("from") or {}), "to": place(leg.get("to") or {}),
    "wait": max(0, round((start - last_end) / 1000)) if start and last_end and kind != "walk" else 0,
    "duration": round(leg.get("duration") or 0), "distance": round(leg.get("distance") or 0),
    "stops": len(via) + 1 if kind != "walk" else 0,
    "path": decode_polyline((leg.get("legGeometry") or {}).get("points") or ""),
    **({"via": [place(p) for p in via]} if kind != "walk" else {}),
   })
   last_end = end or last_end
  begins = it.get("startTime") or ((it.get("legs") or [{}])[0]).get("startTime")
  journeys.append({"duration": round(it.get("duration") or 0), "walk": round(it.get("walkDistance") or 0),
                   "transfers": it.get("transfers") or max(0, sum(l["mode"] != "walk" for l in legs) - 1),
                   "fare": it.get("fare") or None, "legs": legs,
                   "startsIn": max(0, round(begins / 1000 - now.timestamp())) if begins else 0})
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
 """What the planner searches, rebuilt once a day:
 a node for each bus stop and station, with its position and place;
 bus patterns, one for each service and direction: (key, [stop nodes in order], [seconds between them]);
 rail lines as small graphs of stations, ridden either way;
 walks between stops and stations close enough to change between: walks[node] = [(node, seconds, metres)]."""
 if network_cache["net"] and time.time() - network_cache["at"] < TTL:
  return network_cache["net"]
 pos, label = [], []

 def node(at, place):
  pos.append(at)
  label.append(place)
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
 rows_by = {}
 for row in bus_route_rows():
  if row["BusStopCode"] in stop_node:
   rows_by.setdefault((row["ServiceNo"], int(row["Direction"])), []).append(row)
 patterns, routes_at, order = [], {}, []    # routes_at[node] = [(pattern, place in it)]; order[pattern] = {node: [places]}
 for (service, direction), rows in rows_by.items():
  if len(rows) < 2:
   continue
  rows.sort(key=lambda row: int(row["StopSequence"]))
  nodes = [stop_node[row["BusStopCode"]] for row in rows]
  seconds = []
  for i in range(1, len(rows)):
   try:
    along = float(rows[i]["Distance"]) - float(rows[i - 1]["Distance"])
   except (TypeError, ValueError):
    along = 0
   if not 0 < along < 20:          # no usable distance: estimate it from the map
    along = km(pos[nodes[i - 1]], pos[nodes[i]]) * 1.25
   seconds.append(max(30, along / BUS_KMH * 3600))
  p = len(patterns)
  patterns.append((("bus", service, direction), nodes, seconds))
  order.append({})
  for i, n in enumerate(nodes):
   routes_at.setdefault(n, []).append((p, i))
   order[p].setdefault(n, []).append(i)

 # trains: lines are drawn as station pairs, ridden either way
 lines, lines_at = {}, {}
 for line, edges in r["lines"].items():
  near = lines[line] = {}
  for a, b in edges:
   s, t = station_node[a], station_node[b]
   seconds = km(pos[s], pos[t]) * 1.1 / RAIL_KMH[kind[a]] * 3600 + RAIL_DWELL
   near.setdefault(s, []).append((t, seconds))
   near.setdefault(t, []).append((s, seconds))
  for s in near:
   lines_at.setdefault(s, []).append(line)

 # walks between stops and stations close enough to change between
 grid = {}
 for n in range(len(pos)):
  grid.setdefault((int(pos[n][0] / CELL), int(pos[n][1] / CELL)), []).append(n)
 is_station = set(station_node.values())

 def link(a, b):
  """(seconds, metres) to walk between two places, counting the walk down to the platform"""
  if a in is_station and b in is_station and label[a]["name"] == label[b]["name"]:
   return INTERCHANGE, 0
  ends_a, ends_b = doors.get(a, [pos[a]]), doors.get(b, [pos[b]])
  metres = 1000 * min(km(x, y) for x in ends_a for y in ends_b)
  return walk_seconds(metres) + ACCESS * ((a in is_station) + (b in is_station)), round(metres)

 walks = {}
 for (i, j), here in grid.items():
  near = [m for di in (-1, 0, 1) for dj in (-1, 0, 1) for m in grid.get((i + di, j + dj), [])]
  for a in here:
   for b in near:
    if a < b and km(pos[a], pos[b]) <= LINK_KM:
     seconds, metres = link(a, b)
     walks.setdefault(a, []).append((b, seconds, metres))
     walks.setdefault(b, []).append((a, seconds, metres))

 services = {(s["ServiceNo"], int(s["Direction"])): s for s in bus_services()}
 net = {"pos": pos, "label": label, "grid": grid, "doors": doors, "services": services, "patterns": patterns,
        "routes_at": routes_at, "order": order, "lines": lines, "lines_at": lines_at, "walks": walks}
 network_cache.update(at=data_time(CACHE, ROUTES_CACHE, SERVICES_CACHE), net=net)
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


def own_route(a, b, mode, walk, transfer_minutes, when=None):
 """Up to three journeys. With nothing in reach, the walk is allowed to grow."""
 out = plan_own(a, b, mode, walk, transfer_minutes, when)
 longer = walk
 while not any(any(l["mode"] != "walk" for l in j["legs"]) for j in out["journeys"]) and longer < 1500:
  longer = min(1500, longer * 2)
  wider = plan_own(a, b, mode, longer, transfer_minutes, when)
  if any(any(l["mode"] != "walk" for l in j["legs"]) for j in wider["journeys"]):
   out = dict(wider, walkWidened=longer)
 return out


MAX_RIDES = 8                # at most seven changes
INF = float("inf")
NONE = (INF,)


def plan_own(a, b, mode, walk, transfer_minutes, when=None):
 """RAPTOR (Delling, Pajor and Werneck, 2012), with average waits in place of a timetable.
 Round k finds the quickest way to every stop and station using k rides, so one search gives the quickest journey
 for each number of changes. The change cost then picks between them: it is not part of the search."""
 net = network()
 pos, label, patterns, walks = net["pos"], net["label"], net["patterns"], net["walks"]
 column = period(when or datetime.now(SG))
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

 def raptor(banned):
  """{rides: (seconds to the end, last stop)} for each number of rides that is quicker than any with fewer.
  rounds[k] records how each stop was reached in round k, for building the journey afterwards."""
  best, came_by = {}, {}          # quickest arrival with fewer rides than this round, by ride or on foot; and how
  best_ride = {}                  # quickest arrival by a ride: only these may walk on, or walk to the end
  for n, (seconds, metres) in start.items():
   best[n], came_by[n] = seconds, ("start", 0, n)
  rounds = [{"start": start}]
  marked = set(start)
  target, found = INF, {}
  for k in range(1, MAX_RIDES + 1):
   ride = {}                      # node -> (seconds, how) for arrivals by a ride in this round

   def arrive(n, cost, how):
    if cost < target and cost < best_ride.get(n, INF) and cost < ride.get(n, NONE)[0]:
     ride[n] = (cost, how)

   # buses: scan each service from the first stop reached last round, carrying the best bus to have boarded so far
   if "bus" in allowed:
    first = {}
    for n in marked:
     for p, i in net["routes_at"].get(n, ()):
      if i < first.get(p, INF):
       first[p] = i
    for p, i in first.items():
     key, nodes, seconds = patterns[p]
     w = None if key in banned else wait(key)
     if w is None:
      continue
     cost = INF
     board = None
     for j in range(i, len(nodes)):
      n = nodes[j]
      if board:
       cost += seconds[j - 1]
       # arrive(), written out: this loop runs millions of times
       if cost < target and cost < best_ride.get(n, INF) and cost < ride.get(n, NONE)[0]:
        ride[n] = (cost, ("bus", p, board[0], j, board[1]))
      if n in best and best[n] + w < cost and j < len(nodes) - 1:
       cost, board = best[n] + w, (j, came_by[n])

   # trains: each line is a small graph, so search it whole from every station already reached
   if "rail" in allowed:
    for line in {line for n in marked for line in net["lines_at"].get(n, ())}:
     key = ("rail", line)
     if key in banned:
      continue
     near, w = net["lines"][line], wait(key)
     reached = {n: (best[n] + w, None) for n in near if n in best}     # station -> (seconds, previous station)
     heap = [(c, n) for n, (c, _) in reached.items()]
     heapq.heapify(heap)
     while heap:
      c, n = heapq.heappop(heap)
      if c > reached[n][0]:
       continue
      for t, s in near[n]:
       if c + s < reached.get(t, (INF,))[0]:
        reached[t] = (c + s, n)
        heapq.heappush(heap, (c + s, t))
     for n, (c, prev) in reached.items():
      if prev is not None and c < target and c < best_ride.get(n, INF):
       path = [n]
       while reached[path[-1]][1] is not None:
        path.append(reached[path[-1]][1])
       path.reverse()
       arrive(n, c, ("rail", line, path, came_by[path[0]]))

   # the end, reached on foot from a stop this round's rides arrived at
   for n, (c, _) in ride.items():
    if n in finish and c + finish[n][0] < target:
     target = c + finish[n][0]
     found[k] = (target, n)
   # then walk on to other stops and stations, to change there next round
   walked = {}
   for n, (c, _) in ride.items():
    for t, s, metres in walks.get(n, ()):
     if c + s < target and c + s < best.get(t, INF) and c + s < walked.get(t, (INF,))[0]:
      walked[t] = (c + s, ("walk", n, s, metres))
   rounds.append({"ride": ride, "walk": walked})
   marked = set()
   for n, (c, _) in ride.items():
    best_ride[n] = c
    if c < best.get(n, INF):
     best[n], came_by[n] = c, ("ride", k, n)
     marked.add(n)
   for n, (c, _) in walked.items():
    if c < best.get(n, INF):
     best[n], came_by[n] = c, ("walk", k, n)
     marked.add(n)
   if not marked:
    break
  return found, rounds

 def journey(k, n, rounds, banned):
  """The legs of the journey that ends with ride k at stop n, built backwards"""
  walk_to_end = finish[n]
  legs = [{"mode": "walk", "route": "", "from": label[n], "to": end_place, "wait": 0, "duration": walk_to_end[0],
           "distance": walk_to_end[1], "stops": 0, "path": [list(pos[n]), [b[0], b[1]]]}]
  step = ("ride", k, n)
  while True:
   how_kind, k, n = step
   if how_kind == "start":
    seconds, metres = start[n]
    legs.append({"mode": "walk", "route": "", "from": start_place, "to": label[n], "wait": 0, "duration": seconds,
                 "distance": metres, "stops": 0, "path": [[a[0], a[1]], list(pos[n])]})
    break
   if how_kind == "walk":
    _, (_, frm, seconds, metres) = rounds[k]["walk"][n]
    legs.append({"mode": "walk", "route": "", "from": label[frm], "to": label[n], "wait": 0, "duration": seconds,
                 "distance": metres, "stops": 0, "path": [list(pos[frm]), list(pos[n])]})
    step = ("ride", k, frm)
    continue
   _, how = rounds[k]["ride"][n]
   if how[0] == "bus":
    _, p, i, j, step = how
    key, nodes, seconds = patterns[p]
    stations, duration = nodes[i:j + 1], sum(seconds[i:j])
   else:
    _, line, stations, step = how
    key, near = ("rail", line), net["lines"][line]
    duration = sum(next(s for t, s in near[x] if t == y) for x, y in zip(stations, stations[1:]))
   path = [list(pos[x]) for x in stations]
   legs.append({"mode": key[0], "route": key[1], "from": label[stations[0]], "to": label[stations[-1]], "wait": wait(key),
                "duration": duration, "distance": round(1000 * sum(km(x, y) for x, y in zip(path, path[1:]))),
                "stops": len(stations) - 1, "path": path, "via": [label[x] for x in stations[1:-1]], "nodes": stations, "keys": [key], "board": stations[0], "alight": stations[-1]})
  legs.reverse()
  # a few metres to the first bus stop is not worth a leg; a station keeps its walk, which carries the time down to the platform
  legs = [l for l in legs if not (l["mode"] == "walk" and l["distance"] < 15 and l["from"] is start_place
                                  and STOP_CODE.fullmatch(l["to"]["code"]))]
  for l in legs:
   if l["mode"] == "bus":
    # other buses from this stop that also reach the stop where this ride ends: any of them will do
    own = l["keys"][0]
    same, other = [], set()
    for p, i in net["routes_at"].get(l["board"], ()):
     key, nodes, _ = patterns[p]
     if key[1] != own[1] and key not in banned and key not in same and wait(key) is not None \
        and any(j > i for j in net["order"][p].get(l["alight"], ())):
      same.append(key)
      if not any(nodes[i:j + 1] == l["nodes"] for j in net["order"][p][l["alight"]]):
       other.add(key[1])
    same.sort(key=lambda key: (len(key[1]), key[1]))
    l["also"] = [key[1] for key in same]
    l["alsoOther"] = [name for name in l["also"] if name in other]
    l["keys"] += same
    # buses arrive independently, so with several to choose from the wait is shorter
    l["wait"] = max(60, 30 / sum(1 / headway(net["services"].get(key[1:]), column) for key in l["keys"]))
  for l in legs:
   l["duration"], l["wait"] = round(l["duration"]), round(l["wait"])
  rides = [l for l in legs if l["mode"] != "walk"]
  return {"duration": sum(l["duration"] + l["wait"] for l in legs), "walk": sum(l["distance"] for l in legs if l["mode"] == "walk"),
          "transfers": max(0, len(rides) - 1), "fare": None, "legs": legs}

 score = lambda j: j["duration"] + penalty * j["transfers"]
 ride_list = lambda j: tuple((l["mode"], l["route"]) for l in j["legs"] if l["mode"] != "walk")
 journeys, seen, banned = [], set(), set()
 for _ in range(3):
  found, rounds = raptor(banned)
  if not found:
   break
  for k, (total, n) in found.items():
   j = journey(k, n, rounds, banned)
   sign = tuple((l["mode"], frozenset([l["route"]] + l.get("also", []))) for l in j["legs"] if l["mode"] != "walk")
   if sign not in seen:
    seen.add(sign)
    journeys.append(j)
  if len({ride_list(j) for j in journeys}) >= 3:
   break
  # for more choice, search again without the best journey's longest ride (and the buses that could stand in for it)
  main = max((l for l in min(journeys, key=score)["legs"] if l["mode"] != "walk"), key=lambda l: l["duration"])
  if all(key in banned for key in main["keys"]):
   break
  banned.update(main["keys"])
 journeys.sort(key=score)
 # the same buses and trains in the same order, boarded at other stops, is not another choice: keep the better one
 kept, rides_seen = [], set()
 for j in journeys:
  if ride_list(j) not in rides_seen:
   rides_seen.add(ride_list(j))
   kept.append(j)
 journeys = kept
 if journeys:
  best = score(journeys[0])
  journeys = [j for j in journeys if score(j) <= best * 1.5 + 600][:3]
 # walking all the way is a journey too, when it is short
 direct = 1000 * km(a, b)
 if direct <= max(walk, 1000):
  seconds = round(walk_seconds(direct))
  # a ride that is no quicker than walking is not worth offering
  journeys = [j for j in journeys if j["duration"] < seconds]
  journeys.append({"duration": seconds, "walk": round(direct), "transfers": 0, "fare": None, "legs": [
   {"mode": "walk", "route": "", "from": start_place, "to": end_place, "wait": 0, "duration": seconds,
    "distance": round(direct), "stops": 0, "path": [list(a), list(b)]}]})
  journeys.sort(key=score)
 for j in journeys:
  for l in j["legs"]:
   for k in ("keys", "board", "alight", "nodes"):
    l.pop(k, None)
 return {"planner": "own", "journeys": journeys}


# Travel times from one place to many, for the school finder. One request for all of them, as a deployment allows 500 a day.
COMMUTES_MAX = 16
COMMUTES_AT_ONCE = 6         # OneMap requests at a time
COMMUTES_SECONDS = 20        # answer by then with what there is: the Lambda stops at 25


def commute(a, b, planner, walk, when):
 """The quickest journey, without its map paths, or None if there is none"""
 found = onemap_route(a, b, "both", walk, when) if planner == "onemap" else own_route(a, b, "both", walk, 5, when)
 if not found["journeys"]:
  return None
 best = min(found["journeys"], key=lambda j: j["duration"] + j.get("startsIn", 0))
 end = lambda p: {"name": p["name"], "code": p["code"]}
 return {"duration": best["duration"] + best.get("startsIn", 0), "walk": best["walk"], "transfers": best["transfers"],
         "legs": [{"mode": l["mode"], "route": l["route"], "also": l.get("also") or [], "from": end(l["from"]), "to": end(l["to"]),
                   "duration": l["duration"], "distance": l["distance"], "stops": l["stops"]} for l in best["legs"]]}


def commutes(a, places, planner, walk, when, by="transit"):
 """A commute for each place, in order. One that could not be asked for is {"failed": true}, and one with no journey null."""
 if planner == "onemap":
  onemap_token()              # log in once, before several requests need it
 pool = ThreadPoolExecutor(COMMUTES_AT_ONCE if planner == "onemap" else 1)
 jobs = [pool.submit(drive, a, b) if by == "drive" else pool.submit(commute, a, b, planner, walk, when) for b in places]
 end, out, problem = time.monotonic() + COMMUTES_SECONDS, [], None
 for job in jobs:
  try:
   out.append(job.result(timeout=max(0, end - time.monotonic())))
  except UPSTREAM + (TimeoutError, FutureTimeout) as e:
   problem = e
   out.append({"failed": True})
 pool.shutdown(wait=False, cancel_futures=True)
 if problem and all(c == {"failed": True} for c in out):
  raise OSError(f"no travel times: {problem!r}")
 return {"planner": planner, "by": by, "leave": when.strftime("%Y-%m-%dT%H:%M") if when else None, "commutes": out}


def drive(a, b):
 """OneMap's driving time (s) and distance (m), or None if there is no way. It takes no departure time."""
 found = onemap_get("public/routingsvc/route", {"start": f"{a[0]},{a[1]}", "end": f"{b[0]},{b[1]}", "routeType": "drive"}, timeout=12)
 total = found.get("route_summary") or {}
 if found.get("status") or not total.get("total_time"):
  return None
 return {"duration": round(total["total_time"]), "distance": round(total.get("total_distance") or 0), "legs": []}


SCHOOLS_FUNCTION = os.environ.get("SCHOOLS_FUNCTION", "")
asked_schools = {"at": 0}


def ask_schools():
 """Have the school list made again if it is old, without waiting for it. The function itself knows how old it is."""
 if not SCHOOLS_FUNCTION or time.time() - asked_schools["at"] < TTL:
  return
 asked_schools["at"] = time.time()
 try:
  aws("lambda").invoke(FunctionName=SCHOOLS_FUNCTION, InvocationType="Event", Payload=b"{}")
 except Exception as e:
  print("could not ask for a new school list", repr(e))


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
    r = float(p.get("radius", 0.5))
   except (KeyError, TypeError, ValueError):
    return resp(400, {"error": "lat and lon query parameters are required numbers, and radius a number"})
   r = 0.5 if r != r else max(0.1, min(r, 5.0))      # r != r: not a number
   res = []
   for s in stops():
    d = dist(lat, lon, float(s["Latitude"]), float(s["Longitude"]))
    if d <= r:
     res.append(view(s, Distance=round(d * 1000)))
   res.sort(key=lambda s: s["Distance"])
   return resp(200, {"stops": res})
  if path.endswith("/arrival"):
   if not STOP_CODE.fullmatch(p.get("busStopCode") or ""):
    return resp(400, {"error": "busStopCode query parameter is required: a five-digit bus stop code"})
   return resp(200, arrival(p["busStopCode"]))
  if path.endswith("/search"):
   q = (p.get("q") or "").strip()[:40]
   if len(q) < 2 and not q.isdecimal():       # one digit can be a bus service, but is no use for finding stops
    return resp(400, {"error": "q must be at least 2 characters, or a bus service number"})
   try:
    services = find_services(q)
   except UPSTREAM as e:                    # stops are still worth showing
    print("no bus services", repr(e))
    services = []
   return resp(200, {"services": services, "stops": search(q) if len(q) > 1 else []})
  if path.endswith("/service"):
   if not p.get("no"):
    return resp(400, {"error": "no query parameter is required: a bus service number"})
   found = service_route(p["no"][:10])
   return resp(200, found) if found else resp(404, {"error": "bus service not found"})
  if path.endswith("/buses"):
   if not p.get("no") or p.get("direction", "1") not in ("1", "2"):
    return resp(400, {"error": "no (a bus service number) is required, and direction must be 1 or 2"})
   found = live_buses(p["no"][:10], int(p.get("direction", "1")))
   return resp(200, found) if found else resp(404, {"error": "bus service or direction not found"})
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
  if path.endswith("/commutes"):
   by = p.get("by", "transit")
   try:
    a, to = point(p.get("from")), [point(t) for t in (p.get("to") or "").split(";")]
    walk = max(100, min(int(p.get("walk", 900)), 1500))
    when = None if by == "drive" else datetime.strptime(p.get("leave") or "", "%Y-%m-%dT%H:%M").replace(tzinfo=SG)
   except (TypeError, ValueError):
    return resp(400, {"error": "from must be lat,lon in Singapore, to a list of them split by ;, leave a time like 2027-01-06T06:45, and walk a number"})
   planner = p.get("planner", "onemap")
   if len(to) > COMMUTES_MAX or planner not in ("onemap", "own") or by not in ("transit", "drive"):
    return resp(400, {"error": f"at most {COMMUTES_MAX} places at a time, planner must be onemap or own, and by transit or drive"})
   if by == "drive" and planner == "own":
    return resp(400, {"error": "driving times come from onemap only"})
   if planner == "onemap" and not ONEMAP_PARAM:
    return resp(503, {"error": "OneMap journey planning is not configured"})
   ask_schools()
   return resp(200, commutes(a, to, planner, walk, when, by))
  if path.endswith("/crowd"):
   if p.get("line") not in CROWD_LINES:
    return resp(400, {"error": "line must be one of " + ", ".join(CROWD_LINES)})
   return resp(200, crowd(p["line"]))
  return resp(404, {"error": "not found"})
 except UPSTREAM as e:
  print("upstream error", path, repr(e))
  return resp(502, {"error": "upstream API error"})
 except Exception:
  print("error", path)
  traceback.print_exc()
  return resp(500, {"error": "internal server error"})
