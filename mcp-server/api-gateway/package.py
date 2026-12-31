#!/usr/bin/env python3
"""
Puts together the Lambda package in .build/: this folder's src/, the shared tools, the web app's API code with the MRT and
LRT lines, and the libraries in requirements.txt, for Lambda's arm64 Python. Needs uv. Used by deploy.sh.
"""
import argparse
import logging
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "shared"))
sys.dont_write_bytecode = True

import lambda_code  # noqa: E402

SHARED = [ROOT / "transport_core.py", ROOT / "mcp-server" / "sg_mcp.py"]


def write_code(target):
    target.mkdir(parents=True, exist_ok=True)
    for source in [*sorted((HERE / "src").glob("*.py")), *SHARED]:
        shutil.copy(source, target)
    (target / "app.py").write_text(lambda_code.api_code(), encoding="utf-8")
    (target / "datafn.py").write_text(lambda_code.data_code(), encoding="utf-8")


def install_libraries(target):
    # --only-binary: built for Lambda, not for this computer
    subprocess.run(["uv", "pip", "install", "--quiet", "--target", str(target), "--python-platform", "aarch64-manylinux2014",
                    "--python-version", "3.13", "--only-binary", ":all:", "-r", str(HERE / "requirements.txt")], check=True)


def main():
    parser = argparse.ArgumentParser(description="Build the hosted MCP server's Lambda package")
    parser.add_argument("--output", type=Path, default=HERE / ".build", help="Folder to build in, emptied first (default: .build)")
    target = parser.parse_args().output
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if target.exists():
        if not (target / "handler.py").exists() and any(target.iterdir()):
            sys.exit(f"{target} holds something else: choose another folder")
        shutil.rmtree(target)
    install_libraries(target)
    write_code(target)
    size = sum(f.stat().st_size for f in target.rglob("*") if f.is_file())
    logging.info(f"Built {target} ({size / 1e6:.0f} MB)")


if __name__ == "__main__":
    main()
