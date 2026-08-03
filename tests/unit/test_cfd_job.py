import sys
from pathlib import Path

import pytest

from studio.integration import CfdCommand, CfdJob, CfdJobState


def _case(tmp_path: Path) -> Path:
    path = tmp_path / "case.yaml"
    path.write_text("format: test\n", encoding="utf-8")
    return path


def _script(tmp_path: Path, source: str) -> Path:
    path = tmp_path / "fake_forward.py"
    path.write_text(source, encoding="utf-8")
    return path


def test_job_streams_json_progress_and_diagnostics(qtbot, tmp_path: Path) -> None:
    script = _script(
        tmp_path,
        "import json, sys\n"
        "print(json.dumps({'type': 'stage', 'message': 'solving', "
        "'arguments': sys.argv[1:]}), flush=True)\n"
        "print('linear solver ready', file=sys.stderr, flush=True)\n",
    )
    job = CfdJob(CfdCommand(sys.executable, (str(script),)))
    progress = []
    messages = []
    states = []
    job.progress_received.connect(progress.append)
    job.message_received.connect(messages.append)
    job.state_changed.connect(states.append)

    with qtbot.waitSignal(job.completed, timeout=5000) as completed:
        job.start(_case(tmp_path), "output")

    assert job.state == CfdJobState.COMPLETED
    assert completed.args == [tmp_path / "output"]
    assert progress[0]["message"] == "solving"
    assert progress[0]["arguments"] == [
        str(tmp_path / "case.yaml"),
        "--output",
        str(tmp_path / "output"),
        "--progress",
        "json",
    ]
    assert messages == ["linear solver ready"]
    assert states == ["starting", "running", "completed"]


def test_job_reports_failure_to_start(qtbot, tmp_path: Path) -> None:
    job = CfdJob(CfdCommand(str(tmp_path / "missing-femx-cfd")))

    with qtbot.waitSignal(job.failed, timeout=5000) as failed:
        job.start(_case(tmp_path))

    assert job.state == CfdJobState.FAILED
    assert failed.args[0]


def test_job_reports_structured_femx_cfd_error(qtbot, tmp_path: Path) -> None:
    script = _script(
        tmp_path,
        "import json, sys\n"
        "print(json.dumps({'type': 'error', 'message': 'invalid case'}), "
        "flush=True)\n"
        "sys.exit(1)\n",
    )
    job = CfdJob(CfdCommand(sys.executable, (str(script),)))

    with qtbot.waitSignal(job.failed, timeout=5000) as failed:
        job.start(_case(tmp_path))

    assert job.state == CfdJobState.FAILED
    assert failed.args == ["invalid case"]


def test_job_can_cancel_running_process(qtbot, tmp_path: Path) -> None:
    script = _script(
        tmp_path,
        "import json, time\n"
        "print(json.dumps({'type': 'stage', 'message': 'waiting'}), flush=True)\n"
        "time.sleep(30)\n",
    )
    job = CfdJob(CfdCommand(sys.executable, (str(script),)))
    job.start(_case(tmp_path))
    qtbot.waitUntil(lambda: job.state == CfdJobState.RUNNING, timeout=5000)

    with qtbot.waitSignal(job.canceled, timeout=5000):
        job.cancel(kill_after_ms=100)

    assert job.state == CfdJobState.CANCELED


def test_job_rejects_parallel_start(tmp_path: Path) -> None:
    script = _script(tmp_path, "import time\ntime.sleep(30)\n")
    job = CfdJob(CfdCommand(sys.executable, (str(script),)))
    job.start(_case(tmp_path))

    try:
        with pytest.raises(RuntimeError, match="already active"):
            job.start(tmp_path / "case.yaml")
    finally:
        job.process.kill()
        job.process.waitForFinished(5000)
