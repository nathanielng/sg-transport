#!/usr/bin/env python3
"""
Put the public site together: the project page (docs/), with a copy of both apps under bus/ that needs no server.

    python3 public-site/data.py                      # the bus and school lists, into _site-data/ (see that file)
    python3 public-site/build.py                     # the site, into _site/
    python3 -m http.server -d _site 8080             # look at it: http://localhost:8080/bus/index.html

The apps' pages are the ones the AWS site uses. Nothing is edited by hand here: PATCHES below lists every line that differs,
and the build stops if one of them is no longer found. .github/workflows/pages.yml runs this on every push to main.
"""
import argparse
import base64
import hashlib
import json
import logging
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
LISTS = ("network.json", "firstlast.json")


# (what the page says, what the public copy says instead)
LEAFLET = ("https://unpkg.com/leaflet@1.9.4/dist/", "leaflet/")          # a copy in this repo, so no other site's script runs
ONEMAP_OFF = "OneMap login: choose Keys at the top"
PATCHES = {
    "index.html": [
        LEAFLET,
        ("async function arrivalsHtml(code) {\n", "async function arrivalsHtml(code) {\n      return publicSite.arrivals(code);\n"),
        ('"Could not get the bus positions"', '"No live bus positions on this public copy"'),
        ("if (seq === searchSeq && e.status !== 503 && !searchStops.length)",
         f'if (seq === searchSeq && e.status === 503 && !searchStops.length) $("search-status").textContent = "Nothing by that name. To search by address or postal code, you need your {ONEMAP_OFF}.";\n'
         "        else if (seq === searchSeq && !searchStops.length)"),
        ("OneMap planning is not set up on this server, so this is our planner.", f"OneMap's planner needs your {ONEMAP_OFF}. This is our planner."),
        ('"OneMap planning is not set up on this server"', f'"OneMap needs your {ONEMAP_OFF}"'),
    ],
    "school-finder.html": [
        LEAFLET,
        ("Address search needs a OneMap login: see Place search in the README.", f"Address search needs your {ONEMAP_OFF}. Or type an MRT station or bus stop."),
        ("Driving times need a OneMap login: see Place search in the README.", f"Driving times need your {ONEMAP_OFF}."),
        ("The school list isn't ready yet. After the first deployment it takes a few minutes, so reload the page then. Still missing? See School finder in the README.",
         "The school list isn't on this public copy at the moment. Try again another day."),
    ],
}
# Lines that only some versions of a page have
PDFJS = re.compile(r"https://unpkg\.com/pdfjs-dist@([\d.]+)/legacy/build/")        # what reads a PDF of cut-offs, on the school page
# The project page gets links to the apps, which only this site has
WELCOME = ('<a class="button primary" href="#run">Run it yourself</a>',
           '<a class="button primary" href="bus/index.html">Open the app</a>\n      <a class="button" href="bus/school-finder.html">School finder</a>\n      <a class="button" href="#run">Run it yourself</a>')


def patch(html, changes, name):
    for old, new in changes:
        if old not in html:
            sys.exit(f"{name} no longer has this text, so public-site/build.py needs a look: {old!r}")
        html = html.replace(old, new)
    return html


def policy(html):
    """The page's content security policy. Only the scripts here may run, and requests go to this site and OneMap alone."""
    own = [f"'sha256-{base64.b64encode(hashlib.sha256(code.encode()).digest()).decode()}'" for code in re.findall(r"<script>(.*?)</script>", html, re.S)]
    return "; ".join([
        "default-src 'none'", "script-src 'self' " + " ".join(own), "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data: https://tile.openstreetmap.org https://*.tile.openstreetmap.org",
        "connect-src 'self' https://www.onemap.gov.sg", "form-action 'none'", "base-uri 'none'"])


def app_page(html, name, made):
    html = PDFJS.sub("./pdfjs/", patch(html, PATCHES[name], name))
    charset = re.search(r'<meta charset="[^"]+"\s*/?>\n?', html, re.I)
    first = f'<meta http-equiv="Content-Security-Policy" content="{policy(html)}">\n<link rel="stylesheet" href="public.css">\n'
    if made:
        first += f'<meta name="bus-data" content="{made}">\n'
    first += '<script src="planner.js"></script>\n<script src="api.js"></script>\n'
    html = html[:charset.end()] + first + html[charset.end():]
    before, after = html.rsplit("</body>", 1)
    return f'{before}<script src="keys.js"></script>\n</body>{after}'


def build(out, data):
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(ROOT / "docs", out)
    page = out / "index.html"
    page.write_text(patch(page.read_text(encoding="utf-8"), [WELCOME], "docs/index.html"), encoding="utf-8")

    apps = out / "bus"
    shutil.copytree(HERE / "leaflet", apps / "leaflet")
    for name in ("planner.js", "api.js", "keys.js", "public.css"):
        shutil.copy(HERE / name, apps / name)
    shutil.copy(ROOT / "shared" / "apple-touch-icon.png", apps)
    (apps / "data").mkdir()
    made = None
    for name in LISTS:
        if (data / name).exists():
            shutil.copy(data / name, apps / "data" / name)
            made = json.loads((data / name).read_text(encoding="utf-8"))["made"]
        else:
            logging.warning("no %s: run data.py first, or bus stops and journeys won't work", name)
    if (data / "schools.json").exists():
        shutil.copy(data / "schools.json", apps)
    else:
        logging.warning("no schools.json: the school finder will say so")
    if (data / "pdfjs").exists():
        shutil.copytree(data / "pdfjs", apps / "pdfjs")
    sources = {"index.html": ROOT / "bus-index.html", "school-finder.html": ROOT / "school-finder" / "school-finder.html"}
    for name, source in sources.items():
        (apps / name).write_text(app_page(source.read_text(encoding="utf-8"), name, made), encoding="utf-8")
    (out / ".nojekyll").touch()


def main():
    parser = argparse.ArgumentParser(description="Build the public site")
    parser.add_argument("--data", type=Path, default=ROOT / "_site-data", help="where data.py put the lists")
    parser.add_argument("--out", type=Path, default=ROOT / "_site", help="emptied first")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if args.out.exists() and any(args.out.iterdir()) and not (args.out / ".nojekyll").exists():
        sys.exit(f"{args.out} has other files in it, so it was left alone")
    build(args.out, args.data)
    logging.info("built %s", args.out)


if __name__ == "__main__":
    main()
