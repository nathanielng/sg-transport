import json, os, re, time, urllib.request, urllib.parse
from concurrent.futures import ThreadPoolExecutor
from math import radians, cos, sin, sqrt, atan2

KEY = os.environ["LTA_API_KEY"]
BASE = "https://datamall2.mytransport.sg/ltaodataservice/"
CACHE = "/tmp/stops.json"
ROUTES_CACHE = "/tmp/first_last.json"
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


def stops():
 if os.path.exists(CACHE) and time.time() - os.path.getmtime(CACHE) < TTL:
  with open(CACHE) as f:
   return json.load(f)
 out = fetch_all("BusStops")
 with open(CACHE, "w") as f:
  json.dump(out, f)
 return out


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


def places(q):
 url = ONEMAP + "common/elastic/search?" + urllib.parse.urlencode(
  {"searchVal": q, "returnGeom": "Y", "getAddrDetails": "Y", "pageNum": 1})
 for renew in (False, True):
  try:
   req = urllib.request.Request(url, headers={"Authorization": onemap_token(renew)})
   with urllib.request.urlopen(req, timeout=6) as r:
    found = json.load(r).get("results", [])
   break
  except urllib.error.HTTPError as e:
   if renew or e.code not in (401, 403):
    raise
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


# LTA only serves the route table whole (about 27,000 rows), so fetch it once a day and keep it.
def first_last():
 if time.time() - routes["at"] < TTL:
  return routes["stops"]
 if os.path.exists(ROUTES_CACHE) and time.time() - os.path.getmtime(ROUTES_CACHE) < TTL:
  with open(ROUTES_CACHE) as f:
   routes.update(at=os.path.getmtime(ROUTES_CACHE), stops=json.load(f))
  return routes["stops"]
 routes.update(at=time.time(), stops=build_first_last(fetch_all("BusRoutes")))
 with open(ROUTES_CACHE, "w") as f:
  json.dump(routes["stops"], f)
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
