"""For pipelines set up before the shared folder: they run this file, then deploy bus-stop-finder.yaml from the root.
Once you have redeployed your pipeline stack from shared/pipeline.yaml, nothing uses this file."""
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
subprocess.run([sys.executable, str(ROOT / "shared" / "build.py")], check=True)
shutil.copy(ROOT / "shared" / "bus-stop-finder.yaml", ROOT / "bus-stop-finder.yaml")
