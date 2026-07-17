"""Asynchronous femx-cfd job execution through Qt's process API."""

from __future__ import annotations

import json
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QTimer, Signal


class CfdJobState(StrEnum):
    """Observable lifecycle states for one CFD child process."""

    IDLE = "idle"
    STARTING = "starting"
    RUNNING = "running"
    STOPPING = "stopping"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELED = "canceled"


@dataclass(frozen=True, slots=True)
class CfdCommand:
    """Executable and prefix arguments used to launch femx-forward."""

    program: str = "femx-forward"
    prefix_arguments: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.program:
            raise ValueError("CFD command program must not be empty")

    @classmethod
    def conda(cls,
              environment: str,
              conda_program: str = "conda"
        ) -> CfdCommand:
        """Launch femx-forward from a named Conda environment."""

        if not environment:
            raise ValueError("Conda environment must not be empty")
        return cls(
            program=conda_program,
            prefix_arguments=(
                "run",
                "--no-capture-output",
                "-n",
                environment,
                "femx-forward",
            ),
        )


class CfdJob(QObject):
    """Start, monitor, and cancel one femx-forward child process."""

    state_changed = Signal(str)
    progress_received = Signal(object)
    message_received = Signal(str)
    completed = Signal(object)
    failed = Signal(str)
    canceled = Signal()

    def __init__(self,
                 command: CfdCommand | None = None,
                 parent: QObject | None = None
        ) -> None:
        super().__init__(parent)
        self.command = command or CfdCommand()
        self.process = QProcess(self)
        self.process.setProcessChannelMode(
            QProcess.ProcessChannelMode.SeparateChannels
        )
        self.process.started.connect(self._on_started)
        self.process.readyReadStandardOutput.connect(self._read_stdout)
        self.process.readyReadStandardError.connect(self._read_stderr)
        self.process.errorOccurred.connect(self._on_error)
        self.process.finished.connect(self._on_finished)

        self._state = CfdJobState.IDLE
        self._stdout_buffer = ""
        self._stderr_buffer = ""
        self._result_path: Path | None = None
        self._failure_message: str | None = None
        self._cancel_requested = False
        self._terminal_emitted = False

    @property
    def state(self) -> CfdJobState:
        return self._state

    @property
    def is_active(self) -> bool:
        return self._state in {
            CfdJobState.STARTING,
            CfdJobState.RUNNING,
            CfdJobState.STOPPING,
        }

    def _set_state(self,
                   state: CfdJobState
        ) -> None:
        if self._state == state:
            return
        self._state = state
        self.state_changed.emit(state.value)

    def start(self,
              case_path: str | Path,
              output_path: str | Path | None = None
        ) -> None:
        """Start femx-forward with JSON progress enabled."""

        if self.is_active:
            raise RuntimeError("a CFD job is already active")

        case = Path(case_path).expanduser().resolve()
        if not case.is_file():
            raise FileNotFoundError(f"CFD case does not exist: {case}")

        arguments = [*self.command.prefix_arguments, str(case)]
        if output_path is None:
            result = case.parent / "result"
        else:
            result = Path(output_path).expanduser()
            if not result.is_absolute():
                result = case.parent / result
            result = result.resolve()
            arguments.extend(("--output", str(result)))
        arguments.extend(("--progress", "json"))

        self._stdout_buffer = ""
        self._stderr_buffer = ""
        self._result_path = result
        self._failure_message = None
        self._cancel_requested = False
        self._terminal_emitted = False
        self.process.setWorkingDirectory(str(case.parent))
        self.process.setProgram(self.command.program)
        self.process.setArguments(arguments)
        self._set_state(CfdJobState.STARTING)
        self.process.start()

    def cancel(self,
               kill_after_ms: int = 3000
        ) -> None:
        """Request graceful termination, then kill a process that does not exit."""

        if not self.is_active or self._cancel_requested:
            return
        self._cancel_requested = True
        self._set_state(CfdJobState.STOPPING)
        self.process.terminate()
        QTimer.singleShot(kill_after_ms, self._kill_if_active)

    def stop_and_wait(self,
                      timeout_ms: int = 3000
        ) -> None:
        """Cancel an active job and synchronously reap it during shutdown."""

        if not self.is_active:
            return
        self.cancel(kill_after_ms=timeout_ms)
        if self.process.waitForFinished(timeout_ms):
            return
        self.process.kill()
        self.process.waitForFinished(timeout_ms)

    def _kill_if_active(self) -> None:
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()

    def _on_started(self) -> None:
        if not self._cancel_requested:
            self._set_state(CfdJobState.RUNNING)

    @staticmethod
    def _decode(data) -> str:
        return bytes(data).decode("utf-8", errors="replace")

    def _read_stdout(self) -> None:
        self._stdout_buffer += self._decode(self.process.readAllStandardOutput())
        self._stdout_buffer = self._consume_lines(
            self._stdout_buffer,
            self._handle_stdout_line,
        )

    def _read_stderr(self) -> None:
        self._stderr_buffer += self._decode(self.process.readAllStandardError())
        self._stderr_buffer = self._consume_lines(
            self._stderr_buffer,
            self.message_received.emit,
        )

    @staticmethod
    def _consume_lines(buffer: str,
                       consume
        ) -> str:
        lines = buffer.split("\n")
        for line in lines[:-1]:
            if line:
                consume(line.rstrip("\r"))
        return lines[-1]

    def _handle_stdout_line(self,
                            line: str
        ) -> None:
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            self.message_received.emit(line)
            return
        if not isinstance(event, dict) or not isinstance(event.get("type"), str):
            self.message_received.emit(line)
            return
        self.progress_received.emit(event)

    def _flush_buffers(self) -> None:
        self._read_stdout()
        self._read_stderr()
        if self._stdout_buffer:
            self._handle_stdout_line(self._stdout_buffer.rstrip("\r"))
            self._stdout_buffer = ""
        if self._stderr_buffer:
            self.message_received.emit(self._stderr_buffer.rstrip("\r"))
            self._stderr_buffer = ""

    def _on_error(self,
                  error: QProcess.ProcessError
        ) -> None:
        self._failure_message = self.process.errorString()
        if error == QProcess.ProcessError.FailedToStart:
            self._finish_failed(self._failure_message)

    def _on_finished(self,
                     exit_code: int,
                     exit_status: QProcess.ExitStatus
        ) -> None:
        self._flush_buffers()
        if self._terminal_emitted:
            return
        if self._cancel_requested:
            self._terminal_emitted = True
            self._set_state(CfdJobState.CANCELED)
            self.canceled.emit()
            return
        if exit_status != QProcess.ExitStatus.NormalExit or exit_code != 0:
            message = self._failure_message or f"femx-forward exited with {exit_code}"
            self._finish_failed(message)
            return

        self._terminal_emitted = True
        self._set_state(CfdJobState.COMPLETED)
        self.completed.emit(self._result_path)

    def _finish_failed(self,
                       message: str
        ) -> None:
        if self._terminal_emitted:
            return
        self._terminal_emitted = True
        self._set_state(CfdJobState.FAILED)
        self.failed.emit(message)
