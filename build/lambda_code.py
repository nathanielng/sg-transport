"""The code of the Lambda functions, put together from app.py, datafn.py and the page. Used by build.py for the web app,
and by mcp-server/api-gateway/package.py for the hosted MCP server, so both run the same code."""
import json
import os
from pathlib import Path

BUILD = Path(__file__).resolve().parent
MARK = "# ---- end of the part that build.py also puts in the data function\n"


def api_code():
    """app.py with the MRT and LRT lines and exits, which the journey planner needs and which live in the page."""
    os.environ.setdefault("LTA_API_KEY", "")
    from app import rail_from_page

    code = (BUILD / "app.py").read_text(encoding="utf-8")
    assert code.count("\nRAIL = None\n") == 1, "RAIL = None not found in app.py"
    rail = json.dumps(rail_from_page((BUILD.parent / "bus-index.html").read_text(encoding="utf-8")), separators=(",", ":"))
    return code.replace("\nRAIL = None\n", "\nRAIL = " + rail + "\n")


def data_code():
    """datafn.py with the first part of app.py, which fetches LTA's lists."""
    code = api_code()
    assert code.count(MARK) == 1, "end of the shared part not found in app.py"
    return (BUILD / "datafn.py").read_text(encoding="utf-8").replace("# @@SHARED@@\n", code[:code.index(MARK)])
