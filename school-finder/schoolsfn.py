"""
Makes schools.json, the school finder's list of schools. On AWS this file is a Lambda function that writes the list to
the web bucket. On your own computer update_schools.py, beside it, uses the same code.

Three lists by MOE on data.gov.sg, and map positions from OneMap for each postal code, all under the Singapore Open Data
Licence. The five polytechnics are not in MOE's lists and are added here. Staff names are left out.
"""
import csv
import io
import json
import logging
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

DATASETS = "https://api-open.data.gov.sg/v1/public/api/datasets/"
# Each list, and a column that only it has, to tell the files of --folder apart
LISTS = {"general": ("d_688b934f82c1059ed0a6993d2a829089", "mainlevel_code"),
         "ccas": ("d_9aba12b5527843afb0b2e8e4ed6ac6bd", "cca_generic_name"),
         "programmes": ("d_b0697d22a7837a4eddf72efb66a36fc2", "moe_programme")}
PAUSE = 6                   # s between calls to data.gov.sg, which allows two in 10 s without a key
ONEMAP = "https://www.onemap.gov.sg/api/"
FORMAT = 1                  # raise it when the fields of a school change, so that the list is made again at once
LEAST = 300                 # MOE lists about 340: fewer means the download was cut short
POLYTECHNICS = [
    ("Singapore Polytechnic", "500 Dover Road", "139651", "https://www.sp.edu.sg"),
    ("Ngee Ann Polytechnic", "535 Clementi Road", "599489", "https://www.np.edu.sg"),
    ("Temasek Polytechnic", "21 Tampines Avenue 1", "529757", "https://www.tp.edu.sg"),
    ("Nanyang Polytechnic", "180 Ang Mo Kio Avenue 8", "569830", "https://www.nyp.edu.sg"),
    ("Republic Polytechnic", "9 Woodlands Avenue 9", "738964", "https://www.rp.edu.sg"),
]
CAPITALS = {"CHIJ", "NUS", "MOE", "II", "III"}
SMALL = {"of", "and", "the", "for", "in", "at"}


def fetch(url, data=None, headers=None):
    request = urllib.request.Request(url, data=data, headers={"User-Agent": "sg-transport", **(headers or {})})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


def download(dataset):
    """A list as CSV text. data.gov.sg prepares the file first, then says where it is."""
    fetch(f"{DATASETS}{dataset}/initiate-download")
    for _ in range(20):
        time.sleep(PAUSE)
        data = json.loads(fetch(f"{DATASETS}{dataset}/poll-download")).get("data") or {}
        if data.get("url"):
            time.sleep(PAUSE)
            return fetch(data["url"]).decode("utf-8-sig")
    raise ValueError("data.gov.sg did not prepare a file")


def read_csv(text):
    """Rows with names like school_name for the columns, however the file spells them, and "" for na"""
    key = lambda k: re.sub(r"\W+", "_", k.strip().lower())
    blank = lambda v: "" if (v or "").strip().lower() in ("", "na", "n.a.", "nil", "-") else v.strip()
    return [{key(k): blank(v) for k, v in row.items() if k} for row in csv.DictReader(io.StringIO(text))]


def get_lists():
    out = {}
    for name, (dataset, _) in LISTS.items():
        logging.info("downloading %s", name)
        out[name] = read_csv(download(dataset))
    return out


def tidy(text):
    """ADMIRALTY PRIMARY SCHOOL -> Admiralty Primary School"""
    def word(match):
        w = match.group(0)
        if w in CAPITALS:
            return w
        return w.lower() if w.lower() in SMALL and match.start() else w[0] + w[1:].lower()
    return re.sub(r"[A-Z][A-Z'’]*", word, " ".join(text.upper().split()))


def levels(code):
    """Which of our levels a school teaches, from MOE's main level: PRIMARY, SECONDARY (S1-S5), JUNIOR COLLEGE,
    CENTRALISED INSTITUTE, MIXED LEVEL (S1-JC2) and so on"""
    code = code.upper()
    span = re.search(r"\(\s*([A-Z]+)\s*\d?\s*-\s*([A-Z]+)\s*\d?\s*\)", code)
    first, last = span.groups() if span else ("", "")
    found = []
    if "PRIMARY" in code or first == "P":
        found.append("primary")
    if "SECONDARY" in code or first == "S" or (first == "P" and last in ("S", "JC")):
        found.append("secondary")
    if "JUNIOR" in code or "INSTITUTE" in code or last == "JC" or first == "JC":
        found.append("jc")
    if not found:
        raise ValueError(f"unknown level in MOE's list: {code}")
    return found


def extras(rows, value, among):
    """{school name: sorted values} from a list with a row for each. Names that are not in `among` are reported."""
    out = {}
    for r in rows:
        school = " ".join((r.get("school_name") or r.get("school") or "").upper().split())
        if value(r):
            out.setdefault(school, set()).add(value(r))
    strange = sorted(set(out) - among)
    if strange:
        logging.warning("not in the main list, so left out: %s", ", ".join(strange))
    return {k: sorted(v) for k, v in out.items()}


def cca_name(row):
    """The activity, like Basketball. MOE's two columns are its kind (Physical Sports) and the activity itself."""
    kinds = ("PHYSICAL SPORTS", "VISUAL AND PERFORMING ARTS", "CLUBS AND SOCIETIES", "UNIFORMED GROUPS", "OTHERS")
    names = [v for k, v in row.items() if k.endswith(("grouping_desc", "generic_name")) and v and v.upper() not in kinds]
    return tidy(names[0]) if names else ""


def read_schools(lists):
    rows = lists["general"]
    if len(rows) < LEAST:
        raise ValueError(f"only {len(rows)} schools in the list: it looks cut short, so nothing was changed")
    full = lambda r: " ".join(r["school_name"].upper().split())
    among = {full(r) for r in rows}
    ccas = extras(lists["ccas"], cca_name, among)
    programmes = extras(lists["programmes"], lambda r: r["moe_programme"], among)
    out = []
    for r in rows:
        web = r["url_address"] if re.match(r"https?://", r["url_address"], re.I) else ""
        yes = lambda key: r.get(key, "").lower() in ("yes", "y")
        nature = {"BOYS": "Boys", "GIRLS": "Girls"}.get(re.sub(r"\W.*", "", r["nature_code"].upper()), "Co-ed")
        kind = {"GOVERNMENT-AIDED SCH": "Government-aided school"}.get(r["type_code"], r["type_code"].capitalize())
        out.append({
            "name": tidy(r["school_name"]), "levels": levels(r["mainlevel_code"]), "address": tidy(r["address"]),
            "postal": r["postal_code"].zfill(6), "url": web, "phone": r["telephone_no"], "email": r["email_address"].lower(),
            "type": kind, "nature": nature, "session": r["session_code"].capitalize(),
            "tags": [tag for key, tag in (("ip_ind", "Integrated Programme"), ("sap_ind", "SAP"), ("autonomous_ind", "Autonomous"),
                                          ("gifted_ind", "Gifted Education Programme")) if yes(key)],
            "languages": [r[k].capitalize() for k in ("mothertongue1_code", "mothertongue2_code", "mothertongue3_code") if r.get(k)],
            "mrt": tidy(r["mrt_desc"]), "buses": " ".join(r["bus_desc"].split()),
            "programmes": programmes.get(full(r), []), "ccas": ccas.get(full(r), [])})
    out += [{"name": n, "levels": ["polytechnic"], "address": a, "postal": p, "url": u} for n, a, p, u in POLYTECHNICS]
    return [{k: v for k, v in school.items() if v} for school in out]


def login(email, password):
    body = json.dumps({"email": email, "password": password}).encode()
    return json.loads(fetch(ONEMAP + "auth/post/getToken", body, {"Content-Type": "application/json"}))["access_token"]


def position(postal, token):
    """(lat, lon) of a postal code, or None if OneMap does not know it"""
    query = urllib.parse.urlencode({"searchVal": postal, "returnGeom": "Y", "getAddrDetails": "Y", "pageNum": 1})
    for wait in (2, 10, 30, None):
        try:
            found = json.loads(fetch(ONEMAP + "common/elastic/search?" + query, headers={"Authorization": token})).get("results") or []
            break
        except (OSError, ValueError) as e:
            if wait is None or getattr(e, "code", 0) in (401, 403):
                raise
            logging.info("OneMap: %r, trying again in %d s", e, wait)
            time.sleep(wait)
    for place in found:
        if place.get("POSTAL") == postal:
            lat, lon = round(float(place["LATITUDE"]), 5), round(float(place["LONGITUDE"]), 5)
            if 1.1 < lat < 1.5 and 103.5 < lon < 104.2:
                return lat, lon
    return None


def make_list(lists, before, sign_in):
    """What goes in schools.json. Positions in `before`, an older list, are used again when the postal code is the same.
    About 340 places are asked for the first time, four a second, so that takes a few minutes."""
    schools = read_schools(lists)
    logging.info("%d schools, polytechnics included", len(schools))
    known = {s["postal"]: (s["lat"], s["lon"]) for s in (before or {}).get("schools", [])}
    token = sign_in() if any(s["postal"] not in known for s in schools) else None
    placed, lost = [], []
    for i, school in enumerate(schools, 1):
        at = known.get(school["postal"])
        if not at:
            at = known[school["postal"]] = position(school["postal"], token)
            time.sleep(0.25)
        if at:
            placed.append({**school, "lat": at[0], "lon": at[1]})
        else:
            lost.append(school)
        if i % 50 == 0:
            logging.info("%d of %d placed", i, len(schools))
    for school in lost:
        logging.warning("OneMap has no position for %s (%s): left out", school["name"], school["postal"])
    if len(lost) > 10:
        raise ValueError("too many schools without a position, so nothing was changed")
    today = datetime.now(timezone(timedelta(hours=8))).date().isoformat()
    return {"format": FORMAT, "fetched": today, "schools": placed}


# ---- on AWS
KEY = "bus/schools.json"
FRESH = 30                  # days a list is used before it is made again. MOE updates its lists about once a year.


def stored_list(s3, bucket):
    """(the list there is, its age in days), or (None, 0)"""
    try:
        found = s3.get_object(Bucket=bucket, Key=KEY)
        return json.loads(found["Body"].read()), (datetime.now(timezone.utc) - found["LastModified"]).days
    except Exception as e:      # none yet, or damaged
        logging.info("no list to start from: %r", e)
        return None, 0


def handler(event, context):
    """Called by CloudFormation, with a RequestType, and by the API function, with nothing"""
    import boto3
    logging.getLogger().setLevel(logging.INFO)
    s3, bucket, kind = boto3.client("s3"), os.environ["WEB_BUCKET"], event.get("RequestType")
    if kind:
        import cfnresponse
        if kind == "Delete":
            try:
                s3.delete_object(Bucket=bucket, Key=KEY)
            except Exception as e:
                logging.exception("could not delete the list")
                return cfnresponse.send(event, context, "FAILED", {}, event["PhysicalResourceId"], reason=str(e))
            return cfnresponse.send(event, context, "SUCCESS", {}, event["PhysicalResourceId"])
        # Answer first: a deployment should not wait minutes for the list, or fail when data.gov.sg or OneMap does
        cfnresponse.send(event, context, "SUCCESS", {}, f"{bucket}/{KEY}")
    before, age = stored_list(s3, bucket)
    if before and before.get("format") == FORMAT and age < FRESH:
        logging.info("the list is %d days old: kept", age)      # so a deployment does not download it again either
        return None
    ssm, prefix = boto3.client("ssm"), os.environ["ONEMAP_PARAM_PREFIX"]
    secret = lambda name: ssm.get_parameter(Name=prefix + name, WithDecryption=True)["Parameter"]["Value"]
    # If this fails, Lambda tries twice more, and the list there was stays
    data = make_list(get_lists(), before, lambda: login(secret("-email"), secret("-password")))
    s3.put_object(Bucket=bucket, Key=KEY, ContentType="application/json", CacheControl="max-age=3600",
                  Body=json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode())
    logging.info("stored %d schools", len(data["schools"]))
