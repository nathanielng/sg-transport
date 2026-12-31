#!/usr/bin/env python3
"""
Time the first route search a new Lambda answers, with and without the shared copy of the bus data in S3.

    uv pip install boto3 python-dotenv
    python3 tools/bench_cold_start.py                     # LTA answering in 0.3 s a call
    python3 tools/bench_cold_start.py --lta 1 --s3 0.1    # slower

A small server on this computer stands in for LTA, S3 and Lambda, waiting the given time before each answer. The bus
network is made up (tools/synthetic_network.py) and nothing here calls LTA or AWS. Everything else is real: shared/datafn.py
stores the copy, and each search runs shared/app.py in a new Python process with nothing in /tmp. Lambda's own start-up
time, API Gateway and the encryption of real connections come on top, the same with and without the copy.
"""
import argparse
import http.server
import json
import logging
import os
import re
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import synthetic_network  # noqa: E402

SEARCH = {"path": "/route", "queryStringParameters": {"from": "1.3521,103.8198", "to": "1.3100,103.8550"}}
# what a new process runs: one part to store the copy, one to search
STORE = """
import sys, types
sys.modules["cfnresponse"] = types.ModuleType("cfnresponse")
shared = open("shared/app.py").read().split("# ---- end of the part that build.py")[0]
code = {}
exec(open("shared/datafn.py").read().replace("# @@SHARED@@", shared), code)
code["BASE"] = sys.argv[1] + "/lta/"
code["handler"]({}, None)
"""
FIRST_SEARCH = """
import json, os, sys, time
start = time.perf_counter()
sys.path.insert(0, "shared")
import app
app.BASE = sys.argv[1] + "/lta/"
app.CACHE, app.ROUTES_CACHE, app.SERVICES_CACHE = (os.path.join(sys.argv[2], n) for n in ("stops", "routes", "services"))
out = app.lambda_handler(json.loads(sys.argv[3]), None)
print(json.dumps({"seconds": time.perf_counter() - start, "status": out["statusCode"], "body": out["body"]}))
"""


class StandIn(http.server.ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64

    def __init__(self, data, lta, s3):
        super().__init__(("127.0.0.1", 0), Handler)
        self.data, self.delays, self.objects, self.calls = data, {"lta": lta, "s3": s3}, {}, {"lta": 0, "s3": 0}
        self.lock = threading.Lock()


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def answer(self, status, body=b""):
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Last-Modified", self.date_time_string())
        self.end_headers()
        self.wfile.write(body)

    def wait(self, kind):
        with self.server.lock:
            self.server.calls[kind] += 1
        time.sleep(self.server.delays[kind])

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        if url.path.startswith("/lta/"):
            self.wait("lta")
            skip = int(re.search(r"skip=(\d+)", url.query).group(1))
            self.answer(200, json.dumps({"value": self.server.data[url.path[5:]][skip:skip + 500]}).encode())
        else:
            self.wait("s3")
            body = self.server.objects.get(url.path)
            self.answer(200 if body else 404, body or b"")

    def do_PUT(self):
        self.wait("s3")
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.server.objects[urllib.parse.urlsplit(self.path).path] = body
        self.answer(200)


def run(code, *args, **env):
    env = {**os.environ, "LTA_API_KEY": "made-up", "ONEMAP_PARAM_PREFIX": "", "BUS_DATA_BUCKET": "", "BUS_DATA_FUNCTION": "",
           "PYTHONDONTWRITEBYTECODE": "1", **env}
    done = subprocess.run([sys.executable, "-c", code, *args], cwd=ROOT, env=env, capture_output=True, text=True)
    if done.returncode:
        sys.exit(done.stderr)
    return done.stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0].strip())
    parser.add_argument("--lta", type=float, default=0.3, help="seconds LTA takes to answer a call")
    parser.add_argument("--s3", type=float, default=0.05, help="seconds S3 takes to answer a call")
    parser.add_argument("--repeat", type=int, default=3, help="new processes timed; the middle one counts")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")

    server = StandIn(synthetic_network.make(), args.lta, args.s3)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    here = f"http://127.0.0.1:{server.server_address[1]}"
    aws = {"BUS_DATA_BUCKET": "bus-data-test", "AWS_ENDPOINT_URL": here, "AWS_ACCESS_KEY_ID": "made-up",
           "AWS_SECRET_ACCESS_KEY": "made-up", "AWS_DEFAULT_REGION": "ap-southeast-1", "NO_PROXY": "127.0.0.1",
           "AWS_REQUEST_CHECKSUM_CALCULATION": "when_required"}
    start = time.perf_counter()
    run(STORE, here, **aws)
    logging.info("Copy stored in %.1f s: %s\n", time.perf_counter() - start,
                 ", ".join(f"{k.split('/')[-1]} {len(v) / 1024:.0f} KB" for k, v in server.objects.items()))

    print(f"{'First search':18} {'time':>7}  calls to LTA, S3")
    answers = []
    for label, env in (("without the copy", {"NO_PROXY": "127.0.0.1"}), ("with the copy", aws)):
        times = []
        for _ in range(args.repeat):
            server.calls.update(lta=0, s3=0)
            with tempfile.TemporaryDirectory() as folder:
                out = json.loads(run(FIRST_SEARCH, here, folder, json.dumps(SEARCH), **env).splitlines()[-1])
            if out["status"] != 200:
                sys.exit(f"the search failed: {out}")
            times.append(out["seconds"])
        answers.append(out["body"])
        print(f"{label:18} {statistics.median(times):5.1f} s  {server.calls['lta']}, {server.calls['s3']}")
    print("Both give the same journeys." if answers[0] == answers[1] else "THE JOURNEYS DIFFER.")


if __name__ == "__main__":
    main()
