#!/usr/bin/env python3
# /// script
# requires-python = ">=3.13"
# dependencies = ["python-dotenv>=1.0.0"]
# ///
"""
Make schools.json, the school finder's list of schools, for local_server.py. On AWS you don't need this: the deployed
app makes its own list, with the same code (schoolsfn.py).

    uv run school-finder/update_schools.py                      # download MOE's lists
    uv run school-finder/update_schools.py --folder downloads   # or use CSV files you downloaded from the pages below

  General information of schools   https://data.gov.sg/datasets/d_688b934f82c1059ed0a6993d2a829089/view
  Co-curricular activities (CCAs)  https://data.gov.sg/datasets/d_9aba12b5527843afb0b2e8e4ed6ac6bd/view
  MOE Programmes                   https://data.gov.sg/datasets/d_b0697d22a7837a4eddf72efb66a36fc2/view
  Subjects Offered                 https://data.gov.sg/datasets/d_f1d144e423570c9d84dbc5102c2e664d/view
  School Distinctive Programmes    https://data.gov.sg/datasets/d_db1faeea02c646fa3abccfa5aba99214/view

Map positions come from OneMap, which needs ONEMAP_EMAIL and ONEMAP_PASSWORD in .env. The first run takes a few minutes.
Later ones ask only about new postal codes; --all asks for every one afresh.
"""
import argparse
import json
import logging
import os
import sys
from pathlib import Path

import schoolsfn
from dotenv import load_dotenv

HERE = Path(__file__).resolve().parent
OUT = HERE / "schools.json"


def from_folder(folder):
    files = [schoolsfn.read_csv(schoolsfn.as_text(path.read_bytes())) for path in sorted(folder.glob("*.csv"))]
    out = {name: next((rows for rows in files if rows and column in rows[0]), None) for name, (_, column, _) in schoolsfn.LISTS.items()}
    missing = [name for name, rows in out.items() if rows is None]
    if missing:
        raise ValueError(f"no CSV file in {folder} looks like MOE's list of: {', '.join(missing)}")
    return out


def sign_in():
    email, password = os.getenv("ONEMAP_EMAIL"), os.getenv("ONEMAP_PASSWORD")
    if not (email and password):
        raise ValueError("Set ONEMAP_EMAIL and ONEMAP_PASSWORD in .env first (a free account: https://www.onemap.gov.sg/apidocs/register)")
    return schoolsfn.login(email, password)


def main():
    parser = argparse.ArgumentParser(description="Make schools.json for the school finder")
    parser.add_argument("--folder", type=Path, help="where MOE's five CSV files are, if you downloaded them by hand")
    parser.add_argument("--all", action="store_true", help="look up every position again")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    load_dotenv(HERE.parent / ".env")
    before = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() and not args.all else None
    try:
        data = schoolsfn.make_list(from_folder(args.folder) if args.folder else schoolsfn.get_lists(), before, sign_in)
    except (OSError, ValueError) as e:
        sys.exit(f"{e}. If a download failed, get the CSV files from the pages named at the top of this script and use --folder.")
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    logging.info("wrote %s: %d schools", OUT.name, len(data["schools"]))


if __name__ == "__main__":
    main()
