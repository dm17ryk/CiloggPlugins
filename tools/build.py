"""Rebuild plugins.json and packages/ from sources.json with the pinned build_catalog.py.

    python tools/build.py

tools/build_catalog.py is dm17ryk/klogg scripts/plugins/build_catalog.py at the revision in
tools/KLOGG_REVISION, byte for byte (CI checks it). A published package never changes: if a pack
changed and its version did not, the build stops and asks for a higher version.
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Where CILogg downloads the packages from: this repository's main branch.
BASE_URL = "https://raw.githubusercontent.com/dm17ryk/CiloggPlugins/main"


def build_command(catalog: Path, root: Path = ROOT) -> list:
    return [sys.executable, str(ROOT / "tools" / "build_catalog.py"),
            "--sources", str(root / "sources.json"), "--catalog", str(catalog),
            "--base-url", BASE_URL]


def main() -> int:
    return subprocess.call(build_command(ROOT))


if __name__ == "__main__":
    sys.exit(main())
