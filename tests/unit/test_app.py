"""Application bootstrap behavior tests."""

import os

from femx_studio.app import _configure_qt_platform, _request_shutdown


class _FakeApplication:
    def __init__(self) -> None:
        self.closed = False
        self.quit_requested = False

    def closeAllWindows(self) -> None:  # noqa: N802
        self.closed = True

    def quit(self) -> None:
        self.quit_requested = True


def test_sigint_requests_window_close_and_application_quit() -> None:
    application = _FakeApplication()

    _request_shutdown(application, 2, None)

    assert application.closed
    assert application.quit_requested


def test_wayland_session_prefers_xcb_for_x11_vtk(monkeypatch) -> None:
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("QT_QPA_PLATFORM", raising=False)

    _configure_qt_platform()

    assert os.environ["QT_QPA_PLATFORM"] == "xcb"


def test_explicit_qt_platform_is_preserved(monkeypatch) -> None:
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setenv("QT_QPA_PLATFORM", "wayland")

    _configure_qt_platform()

    assert os.environ["QT_QPA_PLATFORM"] == "wayland"
