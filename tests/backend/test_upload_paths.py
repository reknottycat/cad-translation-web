"""PR #2: registration must preserve the upload even through path aliases."""
from __future__ import annotations

import hashlib
import io
import os
import time
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi import UploadFile

# Byte sentinel only. Parsing real fixture DXFs belongs to test_api_concurrency.
PAYLOAD = bytes(range(36))
NAME = "图纸 А.dxf"


def assert_intact(path: Path) -> None:
    data = path.read_bytes()
    assert len(data) == len(PAYLOAD)
    assert hashlib.sha256(data).digest() == hashlib.sha256(PAYLOAD).digest()
    assert data == PAYLOAD


@pytest.mark.parametrize("kind", [
    "identical", "parent", "symlink", "hardlink", "fallback", "existing", "missing", "stream",
])
def test_registration_bytes(tmp_path, monkeypatch, kind):
    from app.services.cad_pipeline_service import CADPipelineService

    service = CADPipelineService()
    monkeypatch.setattr(service.settings, "OUTPUT_DIR", str(tmp_path))
    task_id = service.reserve_upload(UploadFile(filename=NAME, file=io.BytesIO(PAYLOAD)))
    target = service._task_dir(task_id) / NAME
    assert_intact(target)
    source = target
    if kind in {"parent", "fallback"}:
        # Works even on Windows hosts without symlink privileges.
        child = target.parent / "child"
        child.mkdir()
        source = child / ".." / NAME
    elif kind in {"symlink", "hardlink"}:
        alias = tmp_path / "alias"
        try:
            if kind == "symlink":
                alias.symlink_to(target.parent, target_is_directory=True)
                source = alias / NAME
            else:
                alias.hardlink_to(target)
                source = alias
        except (OSError, NotImplementedError) as exc:
            pytest.skip(f"{kind} unavailable on this filesystem: {exc}")
    elif kind in {"existing", "missing", "stream"}:
        source = tmp_path / NAME
        source.write_bytes(PAYLOAD)
        if kind == "missing":
            target.unlink()
        else:
            target.write_bytes(b"stale" * 50)

    if kind in {"parent", "fallback", "symlink", "hardlink"}:
        assert str(source) != str(target) and os.path.samefile(source, target)
    if kind == "fallback":
        def unavailable(*args):
            raise OSError("filesystem identity unavailable")

        monkeypatch.setattr(os.path, "samefile", unavailable)

    def check_input(*, dxf_file_path, output_dir):
        assert_intact(Path(dxf_file_path))
        return {"texts": []}

    stream = io.BytesIO(PAYLOAD) if kind == "stream" else source.open("rb")
    with stream, service._task_lifecycle_lock(task_id), patch.object(
        service.processor, "extract_texts_to_excel", side_effect=check_input
    ) as extract:
        service._register_uploaded_task(
            task_id, UploadFile(filename=NAME, file=stream), ".dxf",
            "en", "dxf_only", NAME, time.perf_counter(),
        )
        extract.assert_called_once()
        if kind == "stream":
            assert stream.getvalue() == PAYLOAD
    assert_intact(target)
    assert_intact(source)
