"""Following a journey: journeys from our planner, ridden from start to end in tests/page/follow-planned.mjs.
The trips made by hand, with missed stops, loops and lost signals, are in tests/page/follow-logic.test.mjs."""
import json
import random
import shutil
import subprocess

import pytest

from conftest import ROOT

NODE = shutil.which("node")


@pytest.fixture
def journeys(planner, tmp_path):
    rnd, found = random.Random(5), []
    while len(found) < 40:
        a, b = ((1.28 + rnd.random() * 0.14, 103.7 + rnd.random() * 0.25) for _ in range(2))
        found += planner.own_route(a, b, "both", 900, 5)["journeys"]
    path = tmp_path / "journeys.json"
    path.write_text(json.dumps(found))
    return path


@pytest.mark.skipif(not NODE, reason="Node.js is not installed")
@pytest.mark.parametrize("options", [{}, {"every": 10}, {"acc": 60, "every": 5}, {"bend": 0.2}, {"tunnels": True}], ids=str)
def test_planned_journeys_are_followed_to_the_end(journeys, options):
    run = subprocess.run([NODE, str(ROOT / "tests" / "page" / "follow-planned.mjs"), str(journeys), json.dumps(options)],
                         capture_output=True, text=True, timeout=120, check=True)
    for i, trip in enumerate(json.loads(run.stdout)):
        assert trip["phase"] == "done", (i, trip)
        assert trip["false"] == [], "no false alarm about a missed stop or a wrong road"
        assert trip["warned"], "told to get off every bus and train"
        assert trip["wrong"] == 0, "the stops left are never out by more than one"
