"""
Makes schools.json, the school finder's list of schools. On AWS this file is a Lambda function that writes the list to
the web bucket. On your own computer update_schools.py, beside it, uses the same code.

The five lists of MOE's School Directory on data.gov.sg, and map positions from OneMap for each postal code, all under the Singapore Open Data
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
# Each list, a column that only it has, to tell the files of --folder apart, and the fewest rows that make sense: fewer
# means that the download was cut short. (In 2026: 337 schools, 7,200 CCAs, 14,700 subjects.)
LISTS = {"general": ("d_688b934f82c1059ed0a6993d2a829089", "mainlevel_code", 300),
         "ccas": ("d_9aba12b5527843afb0b2e8e4ed6ac6bd", "cca_generic_name", 3000),
         "programmes": ("d_b0697d22a7837a4eddf72efb66a36fc2", "moe_programme", 20),
         "subjects": ("d_f1d144e423570c9d84dbc5102c2e664d", "subject_desc", 7000),
         "distinctive": ("d_db1faeea02c646fa3abccfa5aba99214", "alp_title", 100)}
PAUSE = 6                   # s between calls to data.gov.sg, which allows two in 10 s without a key
ONEMAP = "https://www.onemap.gov.sg/api/"
FORMAT = 2                  # raise it when the fields of a school change, so that the list is made again at once
POLYTECHNICS = [
    ("Singapore Polytechnic", "500 Dover Road", "139651", "https://www.sp.edu.sg"),
    ("Ngee Ann Polytechnic", "535 Clementi Road", "599489", "https://www.np.edu.sg"),
    ("Temasek Polytechnic", "21 Tampines Avenue 1", "529757", "https://www.tp.edu.sg"),
    ("Nanyang Polytechnic", "180 Ang Mo Kio Avenue 8", "569830", "https://www.nyp.edu.sg"),
    ("Republic Polytechnic", "9 Woodlands Avenue 9", "738964", "https://www.rp.edu.sg"),
]
# MOE's kinds of CCA, and what the page calls them
KINDS = {"PHYSICAL SPORTS": "Sports", "VISUAL AND PERFORMING ARTS": "Arts", "CLUBS AND SOCIETIES": "Clubs",
         "UNIFORMED GROUPS": "Uniformed groups", "OTHERS": "Others"}
# In the list of subjects, but only names in a timetable: form periods, e-learning days and lessons every school has
NOT_SUBJECTS = re.compile(r"ecdq|cce\b|ftgp|form class|character and citizenship education|physical education$", re.I)
CAPITALS = {"CHIJ", "NCC", "NPCC", "NCDCC", "SJAB", "STEM", "ICT", "AI", "NUS", "MOE", "II", "III"}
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
            return as_text(fetch(data["url"]))
    raise ValueError("data.gov.sg did not prepare a file")


def as_text(raw):
    """MOE's files are not all in UTF-8, and some have lost an apostrophe on the way (Beatty\ufffds)"""
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252", errors="replace")
    return re.sub(r"(?<=\w)\ufffd(?=\w)", "\u2019", text).replace("\ufffd", "")


def read_csv(text):
    """Rows with names like school_name for the columns, however the file spells them, and "" for na"""
    key = lambda k: re.sub(r"\W+", "_", k.strip().lower())
    blank = lambda v: "" if (v or "").strip().lower() in ("", "na", "n.a.", "nil", "-") else v.strip()
    return [{key(k): blank(v) for k, v in row.items() if k} for row in csv.DictReader(io.StringIO(text))]


def get_lists():
    """All five. The page can do without any but the general one, so a list that fails is left out: see make_list."""
    out = {}
    for name, (dataset, _, least) in LISTS.items():
        logging.info("downloading %s", name)
        try:
            rows = read_csv(download(dataset))
            if len(rows) < least:
                raise ValueError(f"only {len(rows)} rows in the list {name}: it looks cut short")
            out[name] = rows
        except (OSError, ValueError) as e:
            if name == "general":
                raise
            logging.warning("no list %s: %r", name, e)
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
    CENTRALISED INSTITUTE, MIXED LEVEL (S1-JC2), MIXED LEVEL (S1-S5, JC1-JC2) and so on"""
    code = code.upper()
    grades, found = ("P", "S", "JC"), set()
    for part in re.findall(r"\((.*?)\)", code):
        for span in part.split(","):
            ends = [grades.index(g) for g in re.findall(r"\b(P|S|JC)\s*\d", span)]
            if ends:
                found.update(range(min(ends), max(ends) + 1))
    found.update(i for i, words in enumerate((("PRIMARY",), ("SECONDARY",), ("JUNIOR", "INSTITUTE"))) if any(w in code for w in words))
    if not found:
        raise ValueError(f"unknown level in MOE's list: {code}")
    return [("primary", "secondary", "jc")[i] for i in sorted(found)]


def known_levels(rows):
    """The rows whose level is understood. A few new wordings cost a few schools, not the whole list."""
    out, strange = [], []
    for r in rows:
        try:
            levels(r["mainlevel_code"])
            out.append(r)
        except ValueError:
            strange.append(f'{r["school_name"]} ({r["mainlevel_code"]})')
    if strange:
        logging.warning("level not understood, so left out: %s", ", ".join(strange))
    if len(strange) > 10:
        raise ValueError("too many schools with a level that isn't understood, so nothing was changed")
    return out


def pick(row, *names):
    """The value of a column whose name ends with one of these"""
    return next((v for name in names for k, v in row.items() if k.endswith(name)), "")


def full(name):
    return " ".join(name.upper().split())


def short_key(name):
    """The same for "Admiralty Secondary" and "ADMIRALTY SECONDARY SCHOOL": MOE's lists differ in how they write names"""
    return re.sub(r"[^A-Z0-9]", "", re.sub(r"\bSCHOOL\b", "", full(name).replace("&", "AND")))


def finder(schools):
    """A function that gives (the school's full name, the one level meant or None) for a name in another list, or None"""
    exact, short = {full(name): name for name in schools}, {}
    for name in exact:
        short.setdefault(short_key(name), []).append(name)

    def find(name):
        if full(name) in exact:
            return full(name), None
        if len(short.get(short_key(name), [])) == 1:
            return short[short_key(name)][0], None
        # "Example High School (Primary)": one level of a school that is listed once
        part = re.fullmatch(r"(.*?)\W*\b(PRIMARY|SECONDARY)\b( SECTION| SCHOOL)?\W*", full(name))
        whole = short.get(short_key(part.group(1)), []) if part else []
        if len(whole) == 1 and part.group(2).lower() in schools[exact[whole[0]]]:
            return whole[0], part.group(2).lower()
        return None
    return find


def extras(rows, value, find):
    """{school's full name: [(value, level or None), ...]} from a list with a row for each, without repeats, in order.
    Schools that are not in the general list are reported."""
    out, strange = {}, set()
    for r in rows:
        found, v = find(pick(r, "school_name", "school")), value(r)
        if not found:
            strange.add(pick(r, "school_name", "school"))
        elif v and (v, found[1]) not in out.setdefault(found[0], []):
            out[found[0]].append((v, found[1]))
    if strange:
        logging.warning("not in the general list, so left out: %s", ", ".join(sorted(strange)))
    return out


def cca(row):
    """(its kind, the activity, the school's own name for it, the levels it is for). Two of MOE's columns have changed
    places: the one called grouping holds the activity, and the one called generic name its kind."""
    two = [full(pick(row, "grouping_desc")), full(pick(row, "generic_name"))]
    kind = next((v for v in two if v in KINDS), "OTHERS")
    name = next((tidy(v) for v in two if v and v not in KINDS), "")
    own = tidy(pick(row, "customized_name"))
    try:
        section = tuple(levels(pick(row, "school_section")))
    except ValueError:
        section = ()
    return (KINDS[kind], name, own if own != name else "", section) if name else None


def group_ccas(found, level=None):
    """{"Sports": ["Football", ...], "Clubs": ["Art and Crafts: Visual Arts"]}, for one level or all"""
    out = {}
    for (kind, name, own, section), _ in found:
        if level is None or not section or level in section:
            names = out.setdefault(kind, {}).setdefault(name, [])
            if own and own not in names:
                names.append(own)
    return {kind: [": ".join([name, ", ".join(sorted(own))]) if own else name for name, own in sorted(out[kind].items())]
            for kind in KINDS.values() if kind in out}


def subject(row):
    name = " ".join(pick(row, "subject_desc").replace("&", " and ").split())
    return "" if NOT_SUBJECTS.match(name) else name


def programme(kind):
    """A row's Applied Learning (alp) or Learning for Life (llp) Programme: (its area, its title)"""
    long = {"alp": "applied_learning_programme", "llp": "learning_for_life_programme"}[kind]
    return lambda r: (lambda area, title: (area, title) if title else None)(
        pick(r, f"{kind}_domain", f"{kind}_domain1", f"{long}_domain", f"{long}_domain_1"), pick(r, f"{kind}_title", f"{long}_title"))


def read_schools(lists):
    """(the schools, the names of all subjects). A school's subjects are places in that list, as names repeat a lot."""
    rows = lists["general"]
    if len(rows) < LISTS["general"][2]:
        raise ValueError(f"only {len(rows)} schools in the list: it looks cut short, so nothing was changed")
    rows = known_levels(rows)
    find = finder({r["school_name"]: levels(r["mainlevel_code"]) for r in rows})
    get = lambda name, value: extras(lists.get(name) or [], value, find)
    ccas, subjects, programmes = get("ccas", cca), get("subjects", subject), get("programmes", lambda r: pick(r, "moe_programme"))
    alp, llp = get("distinctive", programme("alp")), get("distinctive", programme("llp"))
    names = sorted({v for found in subjects.values() for v, _ in found})
    place = {name: i for i, name in enumerate(names)}
    out = []
    for r in rows:
        web = r["url_address"] if re.match(r"https?://", r["url_address"], re.I) else ""
        yes = lambda key: r.get(key, "").lower() in ("yes", "y")
        nature = {"BOYS": "Boys", "GIRLS": "Girls"}.get(re.sub(r"\W.*", "", r["nature_code"].upper()), "Co-ed")
        kind = {"GOVERNMENT-AIDED SCH": "Government-aided school"}.get(r["type_code"], r["type_code"].capitalize())
        name, teaches = full(r["school_name"]), levels(r["mainlevel_code"])
        mine = ccas.get(name, [])
        split = len(teaches) > 1 and any(section and set(section) < set(teaches) for (_, _, _, section), _ in mine)
        distinctive = lambda found: [[area, title, *([level] if level else [])] for (area, title), level in found.get(name, [])]
        out.append({
            "name": tidy(r["school_name"]), "levels": teaches, "address": tidy(r["address"]),
            "postal": r["postal_code"].zfill(6), "url": web, "phone": r["telephone_no"], "email": r["email_address"].lower(),
            "type": kind, "nature": nature, "session": r["session_code"].capitalize(),
            "tags": [tag for key, tag in (("ip_ind", "Integrated Programme"), ("sap_ind", "SAP"), ("autonomous_ind", "Autonomous"),
                                          ("gifted_ind", "Gifted Education Programme")) if yes(key)],
            "languages": [r[k].capitalize() for k in ("mothertongue1_code", "mothertongue2_code", "mothertongue3_code") if r.get(k)],
            "mrt": tidy(r["mrt_desc"]), "buses": " ".join(r["bus_desc"].split()),
            "programmes": sorted(v for v, _ in programmes.get(name, [])), "alp": distinctive(alp), "llp": distinctive(llp),
            "subjects": sorted(place[v] for v, _ in subjects.get(name, [])),
            # by level only where MOE's list tells a school's levels apart
            **({"ccasBy": {level: group_ccas(mine, level) for level in teaches}} if split else {"ccas": group_ccas(mine)})})
    out += [{"name": n, "levels": ["polytechnic"], "address": a, "postal": p, "url": u} for n, a, p, u in POLYTECHNICS]
    return [{k: v for k, v in school.items() if v} for school in out], names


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
    missing = [name for name in LISTS if not lists.get(name)]
    if missing and before and before.get("format") == FORMAT and not before.get("missing"):
        raise ValueError(f"no list {', '.join(missing)} this time, and the one from before is complete: kept")
    schools, subjects = read_schools(lists)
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
    return {"format": FORMAT, "fetched": today, **({"missing": missing} if missing else {}), "subjects": subjects, "schools": placed}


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
    if before and before.get("format") == FORMAT and age < (1 if before.get("missing") else FRESH):      # soon, if a list failed
        logging.info("the list is %d days old: kept", age)      # so a deployment does not download it again either
        return None
    ssm, prefix = boto3.client("ssm"), os.environ["ONEMAP_PARAM_PREFIX"]
    secret = lambda name: ssm.get_parameter(Name=prefix + name, WithDecryption=True)["Parameter"]["Value"]
    # If this fails, Lambda tries twice more, and the list there was stays
    data = make_list(get_lists(), before, lambda: login(secret("-email"), secret("-password")))
    s3.put_object(Bucket=bucket, Key=KEY, ContentType="application/json", CacheControl="max-age=3600",
                  Body=json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode())
    logging.info("stored %d schools", len(data["schools"]))
