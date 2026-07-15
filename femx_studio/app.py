"""Qt application bootstrap for femx-studio."""

from __future__ import annotations

import os
import signal
import sys
from collections.abc import Sequence
from types import FrameType


def _configure_qt_platform() -> None:
    """Use XCB when an X11-backed VTK is launched from a Wayland session."""

    if (
        sys.platform.startswith("linux")
        and os.environ.get("WAYLAND_DISPLAY")
        and os.environ.get("DISPLAY")
    ):
        os.environ.setdefault("QT_QPA_PLATFORM", "xcb")


_configure_qt_platform()

from PySide6.QtCore import QCoreApplication, QTimer
from PySide6.QtWidgets import QApplication

from femx_studio.gui import MainWindow
from femx_studio.gui.theme import apply_dark_theme


def _request_shutdown(application: QApplication,
                      _signum: int,
                      _frame: FrameType | None
    ) -> None:
    """Close the GUI in response to an interrupt from the terminal."""

    application.closeAllWindows()
    application.quit()


def _install_sigint_shutdown(application: QApplication) -> QTimer:
    """Let Python process Ctrl+C while Qt owns the main event loop."""

    signal.signal(
        signal.SIGINT,
        lambda signum, frame: _request_shutdown(application, signum, frame),
    )
    timer = QTimer(application)
    timer.setInterval(100)
    timer.timeout.connect(lambda: None)
    timer.start()
    return timer


def main(argv: Sequence[str] | None = None) -> int:
    """Create and run the femx-studio desktop application."""

    arguments = list(sys.argv if argv is None else argv)
    application = QApplication(arguments)
    apply_dark_theme(application)
    QCoreApplication.setOrganizationName("femx")
    QCoreApplication.setApplicationName("femx-studio")
    sigint_timer = _install_sigint_shutdown(application)

    window = MainWindow()
    window.show()
    # XWayland window managers can ignore a position requested before the
    # native window exists and leave it at their off-screen staging location.
    QTimer.singleShot(100, window.center_on_current_screen)
    exit_code = application.exec()
    sigint_timer.stop()
    return exit_code
