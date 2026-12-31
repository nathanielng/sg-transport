"""build/build.py: the generated template must match the code, and the code inside it must run."""
import ast
import re
import shutil
import subprocess
import sys

import pytest
import yaml_lite

from conftest import ROOT


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """build.py run on a copy of the repo, so the real bus-stop-finder.yaml is never touched"""
    copy = tmp_path_factory.mktemp("repo")
    for name in ("build", "bus-index.html", "school-finder.html", "schools.json"):
        source = ROOT / name
        (shutil.copytree if source.is_dir() else shutil.copy)(source, copy / name)
    subprocess.run([sys.executable, str(copy / "build" / "build.py")], check=True, capture_output=True)
    return (copy / "bus-stop-finder.yaml").read_text()


def test_committed_template_is_up_to_date(built):
    committed = (ROOT / "bus-stop-finder.yaml").read_text()
    assert built == committed, "bus-stop-finder.yaml is out of date: run python3 build/build.py and commit it"


def test_inlined_lambda_code_parses_and_has_the_rail_data(built):
    blocks = yaml_lite.zipfile_blocks(built)
    assert len(blocks) >= 3, "the template inlines the API, key and page functions"
    api = next(code for code in blocks if "def lambda_handler" in code)
    tree = ast.parse(api)
    rail = next(node for node in tree.body if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "RAIL")
    assert not (isinstance(rail.value, ast.Constant) and rail.value.value is None), "build.py writes the MRT data into RAIL"
    for code in blocks:
        ast.parse(code)


def test_no_placeholders_left(built):
    assert not re.search(r"@@[A-Z]+@@", built)
