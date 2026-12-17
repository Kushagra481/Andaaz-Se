"""Build the Lambda code bundle with Linux wheels, so it works when built on Windows or macOS.

    python infra/build_lambda.py        -> build/lambda/ (used by infra/template.yaml CodeUri)

boto3 is already in the Lambda runtime, so it is not bundled.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "build" / "lambda"
PYTHON_VERSION = "3.12"  # must match Runtime in template.yaml
REQUIREMENTS = ["strands-agents[openai]", "pydantic>=2", "imageio-ffmpeg"]


def main() -> int:
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    cmd = [
        sys.executable, "-m", "pip", "install", "--quiet",
        "--target", str(OUT),
        "--platform", "manylinux2014_x86_64",
        "--implementation", "cp",
        "--python-version", PYTHON_VERSION,
        "--only-binary=:all:",
        "--upgrade",
        *REQUIREMENTS,
    ]
    print("Installing Linux wheels:", " ".join(REQUIREMENTS))
    subprocess.run(cmd, check=True)
    shutil.copytree(ROOT / "andaaz", OUT / "andaaz", ignore=shutil.ignore_patterns("__pycache__"))
    for junk in OUT.rglob("__pycache__"):
        shutil.rmtree(junk, ignore_errors=True)
    size = sum(f.stat().st_size for f in OUT.rglob("*") if f.is_file()) / 1e6
    print(f"Built {OUT} ({size:.0f} MB unzipped; Lambda limit is 250 MB)")
    return 0 if size < 250 else 1


if __name__ == "__main__":
    raise SystemExit(main())
