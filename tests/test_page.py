"""The web page's saved route searches: runs tests/page/*.test.mjs with Node, on the real page in jsdom."""
import os
import shutil
import subprocess

import pytest

from conftest import ROOT

NODE = shutil.which("node")
TESTS = sorted((ROOT / "tests" / "page").glob("*.test.mjs"))


@pytest.mark.parametrize("path", TESTS, ids=lambda p: p.name)
def test_page(path):
    if not NODE:
        pytest.skip("Node.js is not installed: page tests are skipped")
    base = os.environ.get("JSDOM_FROM") or str(path)
    found = subprocess.run([NODE, "-e", "require('module').createRequire(process.argv[1])('jsdom')", base], capture_output=True)
    if found.returncode:
        pytest.skip("jsdom is not installed (npm install --no-save jsdom): page tests are skipped")
    result = subprocess.run([NODE, "--test", str(path)], capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stdout + result.stderr
