"""Installable layouts and a network-free DXF round trip using only the packaged runtime."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

import openpyxl
import yaml

ROOT = Path(__file__).resolve().parents[1]
NAME = "cad-translation"


def test_agent_plugins(tmp_path: Path, fixtures_dir: Path) -> None:
    build = [sys.executable, str(ROOT / "scripts/build_agent_plugins.py"), "--out", str(tmp_path)]
    first = subprocess.check_output(build, cwd=tmp_path)
    assert first == subprocess.check_output(build, cwd=tmp_path)
    with ZipFile(tmp_path / "CAD-Codex-MiniMax.zip") as market, ZipFile(
        tmp_path / "CAD-DeepSeek-WorkBuddy.zip"
    ) as skill:
        catalog = json.loads(market.read(".agents/plugins/marketplace.json"))
        entry, = catalog["plugins"]
        plugin = entry["source"]["path"].removeprefix("./")
        assert plugin == f"plugins/{NAME}"
        for path in ("plugin.json", ".codex-plugin/plugin.json", ".claude-plugin/plugin.json"):
            manifest = json.loads(market.read(f"{plugin}/{path}"))
            assert manifest["name"] == entry["name"] == NAME
        assert manifest["version"]
        metadata = yaml.safe_load(skill.read(f"{NAME}/SKILL.md").decode().split("---", 2)[1])
        assert metadata["name"] == NAME and metadata["description"]
        assert metadata["version"] == manifest["version"]
        for field in ("display_name", "display_name_en", "description_zh", "description_en", "author"):
            assert metadata[field].strip()
        for path in skill.namelist():
            assert path.startswith(f"{NAME}/") and ".." not in Path(path).parts
            assert Path(path).suffix in {".md", ".py"} or Path(path).name in {"LICENSE", "requirements.txt"}
            portable = market.read(f"{plugin}/skills/{path}")
            if path == f"{NAME}/SKILL.md":
                assert portable.split(b"---", 2)[2] == skill.read(path).split(b"---", 2)[2]
            else:
                assert portable == skill.read(path)
        skill.extractall(tmp_path)

    env = dict(os.environ, BASE_DIR=str(tmp_path / "state"), OUTPUT_DIR=str(tmp_path / "outputs"),
               CAD_TRANSLATION_ENV_FILE=str(tmp_path / ".env"), PYTHONUTF8="1",
               CAD_TRANSLATION_RUNTIME_CONFIG_FILE=str(tmp_path / "config.json"))
    cmd = [sys.executable, "-I", "-X", "utf8", str(tmp_path / NAME / "scripts/cad.py")]

    def run(*args: str) -> str:
        return subprocess.check_output([*cmd, *args], env=env, cwd=tmp_path, timeout=60).decode()

    assert manifest["version"] in run("--version")
    original = tmp_path / "车间 А.dxf"
    payload = (fixtures_dir / "building_a.dxf").read_bytes()
    original.write_bytes(payload)
    extracted = json.loads(run("--json", "pipeline", "extract", "-i", str(original)))
    assert extracted["text_count"] == 3
    book = openpyxl.load_workbook(extracted["excel_file"])
    sheet = book.active
    assert sheet["B2"].value == "Main Entrance"
    sheet["C2"] = "Главный вход"
    reviewed = tmp_path / "reviewed.xlsx"
    book.save(reviewed)
    book.close()
    applied = json.loads(run("--json", "pipeline", "apply", "-i", str(original),
                             "-e", str(reviewed), "--translation-mode", "replace"))
    assert applied["translated_entities"] == 1
    assert not original.samefile(applied["output_file"])
    checked = json.loads(run("--json", "pipeline", "extract", "-i", applied["output_file"]))
    assert [row["原文"] for row in checked["texts"]] == [
        "Главный вход", "Fire Escape Stairwell", "HVAC Control Room",
    ]
    assert len({item["task_id"] for item in (extracted, applied, checked)}) == 3
    assert hashlib.sha256(original.read_bytes()).digest() == hashlib.sha256(payload).digest()
