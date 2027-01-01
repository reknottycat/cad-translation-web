"""Run this skill's copy of the project CLI, independently of the current directory."""
from __future__ import annotations

import os
import sys
from pathlib import Path


def main() -> None:
    here = Path(__file__).resolve().parent
    runtime = here / "runtime"
    if not runtime.is_dir():
        runtime = here.parents[1]  # source checkout
    backend = runtime / "backend"
    harness = runtime / "agent-harness"
    if not (backend / "app/version.py").is_file() or not (harness / "cad_translate/cli.py").is_file():
        raise SystemExit("Incomplete CAD plugin. Rebuild or reinstall the complete package.")
    sys.path[:0] = [str(harness), str(backend)]
    os.environ["CAD_TRANSLATION_BACKEND_DIR"] = str(backend)
    # Plugin caches can be read-only or replaced on upgrades.
    os.environ.setdefault("BASE_DIR", str(Path.home() / ".cad-translation"))
    from cad_translate.cli import main as launch

    launch()


if __name__ == "__main__":
    main()
