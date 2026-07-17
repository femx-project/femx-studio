import json
from pathlib import Path

import pytest

from studio.integration import load_cfd_result


def _write_json(path: Path,
                value: object
    ) -> None:
    path.write_text(json.dumps(value), encoding="utf-8")


def test_loads_completed_result_manifest(tmp_path: Path) -> None:
    for name in ("flow.xdmf", "flow.h5", "case.yaml"):
        (tmp_path / name).write_text("data", encoding="utf-8")
    _write_json(
        tmp_path / "status.json",
        {
            "format": "femx-cfd-forward-status",
            "version": 1,
            "state": "complete",
        },
    )
    _write_json(
        tmp_path / "result.json",
        {
            "format": "femx-cfd-forward-result",
            "version": 1,
            "flow": "flow.xdmf",
            "data": "flow.h5",
            "case": "case.yaml",
        },
    )

    result = load_cfd_result(tmp_path)

    assert result.flow_path == tmp_path / "flow.xdmf"
    assert result.data_path == tmp_path / "flow.h5"


def test_rejects_incomplete_result(tmp_path: Path) -> None:
    _write_json(
        tmp_path / "status.json",
        {
            "format": "femx-cfd-forward-status",
            "version": 1,
            "state": "running",
        },
    )

    with pytest.raises(ValueError, match="completed"):
        load_cfd_result(tmp_path)


def test_rejects_manifest_path_escape(tmp_path: Path) -> None:
    outside = tmp_path.parent / "outside.xdmf"
    outside.write_text("data", encoding="utf-8")
    for name in ("flow.h5", "case.yaml"):
        (tmp_path / name).write_text("data", encoding="utf-8")
    _write_json(
        tmp_path / "status.json",
        {
            "format": "femx-cfd-forward-status",
            "version": 1,
            "state": "complete",
        },
    )
    _write_json(
        tmp_path / "result.json",
        {
            "format": "femx-cfd-forward-result",
            "version": 1,
            "flow": "../outside.xdmf",
            "data": "flow.h5",
            "case": "case.yaml",
        },
    )

    with pytest.raises(ValueError, match="escapes"):
        load_cfd_result(tmp_path)
