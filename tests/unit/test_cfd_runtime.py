from pathlib import Path

import pytest
from PySide6.QtCore import QSettings

from studio.integration import (
    CFD_RUNTIME_ENVIRONMENT_VARIABLE,
    CfdRuntimeError,
    CfdRuntimeLocator,
)


def _executable(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    path.chmod(0o755)
    return path


def _settings(tmp_path: Path) -> QSettings:
    return QSettings(
        str(tmp_path / "settings.ini"),
        QSettings.Format.IniFormat,
    )


def test_runtime_locator_prefers_explicit_environment_override(tmp_path: Path) -> None:
    configured = _executable(tmp_path / "configured" / "bin" / "femx-forward")
    overridden = _executable(tmp_path / "override" / "bin" / "femx-forward")
    settings = _settings(tmp_path)
    locator = CfdRuntimeLocator(
        settings,
        tmp_path / "application",
        {CFD_RUNTIME_ENVIRONMENT_VARIABLE: str(overridden.parent.parent)},
    )
    locator.set_configured_executable(configured)

    runtime = locator.resolve()

    assert runtime.forward_executable == overridden.resolve()
    assert runtime.source == CFD_RUNTIME_ENVIRONMENT_VARIABLE


def test_runtime_locator_saves_a_machine_wide_executable_override(
    tmp_path: Path,
) -> None:
    forward = _executable(tmp_path / "custom" / "bin" / "femx-forward")
    settings = _settings(tmp_path)
    locator = CfdRuntimeLocator(settings, tmp_path / "application", {})

    locator.set_configured_executable(forward)

    restored = CfdRuntimeLocator(settings, tmp_path / "application", {})
    runtime = restored.resolve()
    assert restored.configured_executable == str(forward.resolve())
    assert runtime.forward_executable == forward.resolve()
    assert runtime.source == "application settings"


def test_runtime_locator_finds_bundled_forward_and_mpi(tmp_path: Path) -> None:
    application = tmp_path / "application"
    runtime_bin = application / "cfd-runtime" / "bin"
    forward = _executable(runtime_bin / "femx-forward")
    mpi = _executable(runtime_bin / "mpiexec")
    locator = CfdRuntimeLocator(_settings(tmp_path), application, {})

    runtime = locator.resolve()

    assert runtime.forward_executable == forward.resolve()
    assert runtime.mpi_executable == mpi.resolve()
    assert runtime.command().program == str(forward.resolve())
    parallel = runtime.command(4)
    assert parallel.program == str(mpi.resolve())
    assert parallel.prefix_arguments == (
        "-n",
        "4",
        str(forward.resolve()),
    )


def test_runtime_locator_uses_path_after_bundled_runtime(
    tmp_path: Path, monkeypatch
) -> None:
    forward = _executable(tmp_path / "path" / "femx-forward")
    monkeypatch.setattr(
        "studio.integration.cfd_runtime.shutil.which",
        lambda name: str(forward) if name == "femx-forward" else None,
    )
    locator = CfdRuntimeLocator(
        _settings(tmp_path),
        tmp_path / "application",
        {},
    )

    runtime = locator.resolve()

    assert runtime.forward_executable == forward.resolve()
    assert runtime.source == "PATH"


def test_runtime_locator_finds_femx_cfd_in_a_neighboring_conda_environment(
    tmp_path: Path,
    monkeypatch,
) -> None:
    environment_root = tmp_path / "conda" / "envs"
    active = environment_root / "femx-studio"
    active.mkdir(parents=True)
    forward = _executable(environment_root / "femx-cfd-test" / "bin" / "femx-forward")
    monkeypatch.setattr(
        "studio.integration.cfd_runtime.shutil.which",
        lambda _name: None,
    )
    locator = CfdRuntimeLocator(
        _settings(tmp_path),
        tmp_path / "application",
        {"CONDA_PREFIX": str(active)},
    )

    runtime = locator.resolve()

    assert runtime.forward_executable == forward.resolve()
    assert runtime.source == "Conda environment 'femx-cfd-test'"


def test_runtime_locator_explains_missing_forward_and_mpi(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(
        "studio.integration.cfd_runtime.shutil.which",
        lambda _name: None,
    )
    locator = CfdRuntimeLocator(
        _settings(tmp_path),
        tmp_path / "application",
        {},
    )

    with pytest.raises(CfdRuntimeError, match="Settings > CFD Runtime"):
        locator.resolve()

    forward = _executable(tmp_path / "serial" / "femx-forward")
    runtime = locator.runtime_from(forward)
    with pytest.raises(CfdRuntimeError, match="requires mpiexec"):
        runtime.command(2)
