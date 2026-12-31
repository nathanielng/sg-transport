#!/usr/bin/env python3
"""
Run the web app on your own computer, without AWS.

Serves bus-index.html and the school finder, and answers /api/* with the same code the Lambda runs (shared/app.py).
Needs only Python 3. Keys come from the environment or from .env:

    LTA_API_KEY       required
    ONEMAP_EMAIL      optional, with ONEMAP_PASSWORD: postal code and address search, OneMap journey planning

Usage:  python3 local_server.py [--port 8000]
"""
import argparse
import http.server
import os
import sys
import tempfile
import threading
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# The only files served. Anything else, including .env, is not reachable.
FILES = {
    "/bus/index.html": (ROOT / "bus-index.html", "text/html; charset=utf-8"),
    "/bus/apple-touch-icon.png": (ROOT / "shared" / "apple-touch-icon.png", "image/png"),
    "/bus/school-finder.html": (ROOT / "school-finder" / "school-finder.html", "text/html; charset=utf-8"),
    "/bus/schools.json": (ROOT / "school-finder" / "schools.json", "application/json"),
}


def load_env(path):
    """Read KEY=value lines. Variables already set in the environment win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.replace("export ", "").strip(), value.strip().strip("\"'"))


def load_app():
    load_env(ROOT / ".env")
    if not os.environ.get("LTA_API_KEY"):
        sys.exit("LTA_API_KEY is not set. Copy .env.example to .env and fill it in.")
    has_onemap = bool(os.environ.get("ONEMAP_EMAIL") and os.environ.get("ONEMAP_PASSWORD"))
    os.environ["BUS_DATA_BUCKET"] = ""       # the shared copy in S3 is for AWS; here the lists are kept in the temp folder
    os.environ["ONEMAP_PARAM_PREFIX"] = "local" if has_onemap else ""
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(ROOT / "shared"))
    import app

    temp = Path(tempfile.gettempdir())
    app.CACHE = str(temp / "bus-stop-finder-stops.json")
    app.ROUTES_CACHE = str(temp / "bus-stop-finder-routes.json")
    app.SERVICES_CACHE = str(temp / "bus-stop-finder-services.json")
    # On AWS the OneMap login comes from Parameter Store; here it comes from the environment.
    app.onemap_login = lambda: {"email": os.environ["ONEMAP_EMAIL"], "password": os.environ["ONEMAP_PASSWORD"]}
    return app, has_onemap


def make_handler(app):
    class Handler(http.server.BaseHTTPRequestHandler):
        def send(self, status, content_type, body):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            url = urllib.parse.urlsplit(self.path)
            if url.path == "/":
                self.send_response(302)
                self.send_header("Location", "/bus/index.html")
                self.end_headers()
            elif url.path in FILES:
                path, content_type = FILES[url.path]
                if path.exists():
                    self.send(200, content_type, path.read_bytes())
                else:            # schools.json, until school-finder/update_schools.py has made it
                    self.send(404, "text/plain", b"not found")
            elif url.path.startswith("/api/"):
                event = {"path": url.path[4:], "queryStringParameters": dict(urllib.parse.parse_qsl(url.query))}
                result = app.lambda_handler(event, None)
                self.send(result["statusCode"], "application/json", result["body"].encode())
            else:
                self.send(404, "text/plain", b"Not found")

    return Handler


def warm_up(app):
    """Get the planner's bus data ready, so the first search does not wait for all of it. A search that comes sooner
    waits for the same download rather than starting another."""
    try:
        app.network()
    except Exception as e:
        print(f"Could not get the bus data from LTA yet ({e!r}). It is tried again when you search.")


def main():
    parser = argparse.ArgumentParser(description="Run Singapore Bus & Train locally")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    app, has_onemap = load_app()
    # Listen on this computer only
    server = http.server.ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(app))
    print(f"Singapore Bus & Train: http://localhost:{args.port}  (Ctrl+C to stop)")
    print(f"School finder:         http://localhost:{args.port}/bus/school-finder.html")
    if not has_onemap:
        print("Postal code and address search and OneMap journey planning are off. Set ONEMAP_EMAIL and ONEMAP_PASSWORD to turn them on.")
    threading.Thread(target=warm_up, args=(app,), daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()


if __name__ == "__main__":
    main()
