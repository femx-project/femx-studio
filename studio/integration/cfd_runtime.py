"""Locate a femx-cfd runtime without exposing its package manager."""

from __future__ import annotations

import os
import shutil
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QSettings

from .cfd_job import CfdCommand


CFD_RUNTIME_ENVIRONMENT_VARIABLE = "FEMX_CFD_RUNTIME"
CFD_RUNTIME_SETTING_KEY = "cfd/runtimeExecutable"


class CfdRuntimeError(RuntimeError):
    """Explain why femx-cfd cannot be launched."""


def _validate_process_count(mpi_processes: int) -> None:
    if (
        isinstance(mpi_processes, bool)
        or not isinstance(mpi_processes, int)
        or mpi_processes < 1
    ):
        raise ValueError("mpi_processes must be a positive integer")


@dataclass(frozen=True, slots=True)
class CfdRuntime:
    """Resolved forward solver and optional MPI launcher."""

    cfd_executable: Path
    mpi_executable: Path | None
    source: str

    def command(self, mpi_processes: int = 1) -> CfdCommand:
        """Build a direct command for this runtime."""

        _validate_process_count(mpi_processes)
        if mpi_processes == 1:
            return CfdCommand(
                program=str(self.cfd_executable),
                prefix_arguments=("run",),
            )
        if self.mpi_executable is None:
            raise CfdRuntimeError(
                "Parallel CFD requires mpiexec in the selected CFD runtime"
            )
        return CfdCommand(
            program=str(self.mpi_executable),
            prefix_arguments=(
                "-n",
                str(mpi_processes),
                str(self.cfd_executable),
                "run",
            ),
        )


class CfdRuntimeLocator:
    """Resolve explicit, bundled, PATH-based, and Conda CFD runtimes."""

    def __init__(
        self,
        settings: QSettings | None = None,
        application_directory: str | Path | None = None,
        environment: Mapping[str, str] | None = None,
    ) -> None:
        self.settings = settings if settings is not None else QSettings()
        if application_directory is None:
            application_directory = QCoreApplication.applicationDirPath()
        self.application_directory = Path(application_directory).resolve()
        self.environment = os.environ if environment is None else environment

    @property
    def configured_executable(self) -> str:
        value = self.settings.value(CFD_RUNTIME_SETTING_KEY, "")
        return str(value).strip() if value is not None else ""

    def set_configured_executable(self, executable: str | Path | None) -> None:
        value = "" if executable is None else str(executable).strip()
        if value:
            runtime = self.runtime_from(value, "application settings")
            self.settings.setValue(
                CFD_RUNTIME_SETTING_KEY,
                str(runtime.cfd_executable),
            )
        else:
            self.settings.remove(CFD_RUNTIME_SETTING_KEY)
        self.settings.sync()

    def resolve(self) -> CfdRuntime:
        """Return the selected runtime or explain how to configure one."""

        environment_runtime = self.resolve_environment_override()
        if environment_runtime is not None:
            return environment_runtime

        configured = self.configured_executable
        if configured:
            return self.runtime_from(configured, "application settings")

        return self.resolve_automatic()

    def resolve_environment_override(self) -> CfdRuntime | None:
        """Resolve FEMX_CFD_RUNTIME when the developer supplied it."""

        environment_path = self.environment.get(
            CFD_RUNTIME_ENVIRONMENT_VARIABLE,
            "",
        ).strip()
        if environment_path:
            return self.runtime_from(
                environment_path,
                CFD_RUNTIME_ENVIRONMENT_VARIABLE,
            )
        return None

    def resolve_automatic(self) -> CfdRuntime:
        """Find a bundled, PATH-based, or neighboring Conda runtime."""

        bundled = self.application_directory / "cfd-runtime"
        runtime = self._runtime_from_optional(bundled, "bundled runtime")
        if runtime is not None:
            return runtime

        discovered = shutil.which("femx-cfd")
        if discovered:
            return self.runtime_from(discovered, "PATH")

        conda_runtime = self._resolve_conda_runtime()
        if conda_runtime is not None:
            return conda_runtime

        raise CfdRuntimeError(
            "CFD solver was not found automatically. Install or bundle "
            "femx-cfd, or select its executable in Settings > CFD Runtime."
        )

    def _resolve_conda_runtime(self) -> CfdRuntime | None:
        prefix_value = self.environment.get("CONDA_PREFIX", "").strip()
        if not prefix_value:
            return None
        active = Path(prefix_value).expanduser()
        candidates = [active]
        environment_root = active.parent if active.parent.name == "envs" else None
        if environment_root is not None and environment_root.is_dir():
            preferred_names = {"femx-cfd": 0, "femx-cfd-test": 1}
            siblings = sorted(
                (
                    path
                    for path in environment_root.iterdir()
                    if path.is_dir() and path != active
                ),
                key=lambda path: (preferred_names.get(path.name, 2), path.name),
            )
            candidates.extend(siblings)

        for candidate in candidates:
            runtime = self._runtime_from_optional(
                candidate,
                f"Conda environment '{candidate.name}'",
            )
            if runtime is not None:
                return runtime
        return None

    def runtime_from(
        self, candidate: str | Path, source: str = "custom runtime"
    ) -> CfdRuntime:
        """Validate a runtime directory or femx-cfd executable."""

        path = Path(candidate).expanduser()
        if path.is_dir():
            executable = self._cfd_in_directory(path)
            if executable is None:
                raise CfdRuntimeError(f"femx-cfd was not found in CFD runtime: {path}")
        else:
            executable = path

        try:
            executable = executable.resolve(strict=True)
        except OSError as error:
            raise CfdRuntimeError(
                f"CFD solver executable does not exist: {executable}"
            ) from error
        if not executable.is_file():
            raise CfdRuntimeError(f"CFD solver executable is not a file: {executable}")
        if not sys.platform.startswith("win") and not os.access(executable, os.X_OK):
            raise CfdRuntimeError(
                f"CFD solver executable is not executable: {executable}"
            )

        return CfdRuntime(
            cfd_executable=executable,
            mpi_executable=self._find_mpi_executable(executable),
            source=source,
        )

    def _runtime_from_optional(self, candidate: Path, source: str) -> CfdRuntime | None:
        try:
            return self.runtime_from(candidate, source)
        except CfdRuntimeError:
            return None

    @staticmethod
    def _cfd_in_directory(directory: Path) -> Path | None:
        names = (
            directory / "bin" / "femx-cfd",
            directory / "Scripts" / "femx-cfd.exe",
            directory / "femx-cfd.exe",
            directory / "femx-cfd",
        )
        return next((path for path in names if path.is_file()), None)

    @staticmethod
    def _find_mpi_executable(forward: Path) -> Path | None:
        parent = forward.parent
        runtime_root = parent.parent if parent.name in ("bin", "Scripts") else parent
        names = (
            parent / "mpiexec",
            parent / "mpiexec.exe",
            runtime_root / "bin" / "mpiexec",
            runtime_root / "Scripts" / "mpiexec.exe",
            runtime_root / "Library" / "bin" / "mpiexec.exe",
        )
        for path in names:
            if path.is_file() and (
                sys.platform.startswith("win") or os.access(path, os.X_OK)
            ):
                return path.resolve()
        return None
