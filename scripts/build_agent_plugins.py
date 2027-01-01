"""Build offline-capable CAD skills from tracked sources. No credentials or local state."""
from __future__ import annotations

import argparse
import hashlib
import json
import runpy
import subprocess
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
NAME = "cad-translation"
MARKET = "cad-tools"


def encode(value: dict) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()


def skill_files() -> dict[str, bytes]:
    # Only tracked Python sources. Never recurse into user configs, logs or drawings.
    patterns = ["backend/app/*.py", "agent-harness/cad_translate/*.py",
                "cad-translation-skill/rules/*.md"]
    paths = subprocess.check_output(
        ["git", "ls-files", "-z", "--", *patterns], cwd=ROOT
    ).decode().strip("\0").split("\0")
    paths.extend(["requirements.txt", "LICENSE", "cad-translation-skill/SKILL.md",
                  "cad-translation-skill/scripts/cad.py"])
    files = {}
    for path in paths:
        source = ROOT / path
        if source.resolve() != source or not source.is_file():
            raise ValueError(f"Expected regular source file: {path}")
        target = (path.removeprefix("cad-translation-skill/")
                  if path.startswith("cad-translation-skill/") else "scripts/runtime/" + path)
        files[target] = source.read_bytes().replace(b"\r\n", b"\n")
    if "scripts/runtime/backend/app/version.py" not in files or "scripts/runtime/agent-harness/cad_translate/cli.py" not in files:
        raise ValueError("Build from a complete Git checkout with the CLI and backend.")
    return files


def archive(path: Path, files: dict[str, bytes]) -> str:
    with ZipFile(path, "w") as bundle:
        for name, data in sorted(files.items()):
            info = ZipInfo(name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            bundle.writestr(info, data, compress_type=ZIP_DEFLATED)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    skill = skill_files()
    version = runpy.run_path(str(ROOT / "backend/app/version.py"))["__version__"]
    manifest = {
        "name": NAME, "version": version,
        "description": "Extract DXF text into Excel and apply reviewed translations locally.",
    }
    plugin = f"plugins/{NAME}"
    catalog = {
        "name": MARKET, "interface": {"displayName": "CAD Tools"},
        "plugins": [{
            "name": NAME, "source": {"source": "local", "path": f"./{plugin}"},
            "policy": {"installation": "AVAILABLE", "authentication": "ON_USE"},
            "category": "Productivity",
        }],
    }
    market = {
        ".agents/plugins/marketplace.json": encode(catalog),
        f"{plugin}/plugin.json": encode({
            "$schema": "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json", **manifest,
        }),
        f"{plugin}/.codex-plugin/plugin.json": encode({**manifest, "skills": "./skills/"}),
        f"{plugin}/.claude-plugin/plugin.json": encode(manifest),
        f"{plugin}/LICENSE": skill["scripts/runtime/LICENSE"],
        f"{plugin}/README.md": (ROOT / "docs/modern/AGENT_PLUGINS.md").read_text(encoding="utf-8").encode(),
        **{f"{plugin}/skills/{NAME}/{k}": v for k, v in skill.items()},
    }
    # WorkBuddy requires bilingual listing fields. Keep the Codex skill portable.
    standalone = {f"{NAME}/{k}": v for k, v in skill.items()}
    fields = (
        "display_name: CAD 图纸翻译\n"
        "display_name_en: CAD Drawing Translation\n"
        "description_zh: 提取 DXF 图纸文字到 Excel，并把审定译文回填为新 DXF。\n"
        "description_en: Extract DXF text into Excel and apply reviewed translations.\n"
        f"version: {version}\n"
        "author: CAD Translation System Contributors\n"
    )
    standalone[f"{NAME}/SKILL.md"] = skill["SKILL.md"].replace(
        b"---\n", ("---\n" + fields).encode(), 1
    )
    packages = {
        "CAD-Codex-MiniMax.zip": market,
        "CAD-DeepSeek-WorkBuddy.zip": standalone,
    }
    for filename, files in packages.items():
        print(f"{archive(out / filename, files)}  {filename}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "dist/agent-plugins")
    build(parser.parse_args().out)
