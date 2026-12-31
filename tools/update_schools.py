#!/usr/bin/env python3
# /// script
# requires-python = ">=3.13"
# dependencies = ["python-dotenv>=1.0.0"]
# ///
"""
Make schools.json, the school finder's list of schools, and then build the template again. Run it once a year: MOE
usually updates its lists in January.

    uv run tools/update_schools.py                      # download MOE's lists
    uv run tools/update_schools.py --folder downloads   # or use CSV files you downloaded from the pages below

From MOE, on data.gov.sg:
  General information of schools   https://data.gov.sg/datasets/d_688b934f82c1059ed0a6993d2a829089/view
  Co-curricular activities (CCAs)  https://data.gov.sg/datasets/d_9aba12b5527843afb0b2e8e4ed6ac6bd/view
  MOE Programmes                   https://data.gov.sg/datasets/d_b0697d22a7837a4eddf72efb66a36fc2/view
Map positions: OneMap, from each postal code. This needs ONEMAP_EMAIL and ONEMAP_PASSWORD in .env.
All are under the Singapore Open Data Licence. The five polytechnics are not in MOE's lists and are added here.
Principals' and vice-principals' names are left out.

It asks OneMap for about 340 places, four a second, so it takes a few minutes. Positions already in schools.json are
used again when the postal code is the same; --all asks for every one afresh.
"""
import argparse
import csv
import io
import json
import logging
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "schools.json"
DATASETS = "https://api-open.data.gov.sg/v1/public/api/datasets/"
# Each list, and a column that only it has, to tell the files of --folder apart
LISTS = {"general": ("d_688b934f82c1059ed0a6993d2a829089", "mainlevel_code"),
         "ccas": ("d_9aba12b5527843afb0b2e8e4ed6ac6bd", "cca_generic_name"),
         "programmes": ("d_b0697d22a7837a4eddf72efb66a36fc2", "moe_programme")}
PAUSE = 6                   # s between calls to data.gov.sg, which allows two in 10 s without a key
ONEMAP = "https://www.onemap.gov.sg/api/"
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
    sys.exit("data.gov.sg did not prepare a file. Download the CSV files from the pages above and use --folder.")


def read_csv(text):
    """Rows with names like school_name for the columns, however the file spells them, and "" for na"""
    key = lambda k: re.sub(r"\W+", "_", k.strip().lower())
    blank = lambda v: "" if (v or "").strip().lower() in ("", "na", "n.a.", "nil", "-") else v.strip()
    return [{key(k): blank(v) for k, v in row.items() if k} for row in csv.DictReader(io.StringIO(text))]


def get_lists(folder):
    if not folder:
        out = {}
        for name, (dataset, _) in LISTS.items():
            logging.info("downloading %s", name)
            out[name] = read_csv(download(dataset))
        return out
    files = [read_csv(path.read_text(encoding="utf-8-sig")) for path in sorted(folder.glob("*.csv"))]
    out = {name: next((rows for rows in files if rows and column in rows[0]), None) for name, (_, column) in LISTS.items()}
    missing = [name for name, rows in out.items() if rows is None]
    if missing:
        sys.exit(f"no CSV file in {folder} looks like MOE's list of: {', '.join(missing)}")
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
        sys.exit(f"only {len(rows)} schools in the list: it looks cut short, so nothing was changed")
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


def login():
    email, password = os.getenv("ONEMAP_EMAIL"), os.getenv("ONEMAP_PASSWORD")
    if not (email and password):
        sys.exit("Set ONEMAP_EMAIL and ONEMAP_PASSWORD in .env first (a free account: https://www.onemap.gov.sg/apidocs/register)")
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


def main():
    parser = argparse.ArgumentParser(description="Make schools.json for the school finder")
    parser.add_argument("--folder", type=Path, help="where MOE's three CSV files are, if you downloaded them by hand")
    parser.add_argument("--all", action="store_true", help="look up every position again")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    load_dotenv(ROOT / ".env")
    schools = read_schools(get_lists(args.folder))
    logging.info("%d schools, polytechnics included", len(schools))
    before = json.loads(OUT.read_text(encoding="utf-8"))["schools"] if OUT.exists() and not args.all else []
    known = {s["postal"]: (s["lat"], s["lon"]) for s in before}
    token = login() if any(s["postal"] not in known for s in schools) else None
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
        sys.exit("too many schools without a position, so nothing was changed")
    lines = ",\n".join("  " + json.dumps(s, ensure_ascii=False) for s in placed)
    OUT.write_text(f'{{\n "fetched": "{date.today().isoformat()}",\n "schools": [\n{lines}\n ]\n}}\n', encoding="utf-8")
    logging.info("wrote %s: %d schools", OUT.name, len(placed))
    subprocess.run([sys.executable, str(ROOT / "build" / "build.py")], check=True)
    logging.info("built bus-stop-finder.yaml. Commit both files.")


if __name__ == "__main__":
    main()
