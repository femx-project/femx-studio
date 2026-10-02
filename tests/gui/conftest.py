"""Shared cleanup for Qt/VTK GUI tests."""

import gc

import pytest
from PySide6.QtCore import QCoreApplication, QEvent


@pytest.fixture(autouse=True)
def flush_deferred_qt_deletes():
    """Destroy widgets queued by pytest-qt before the next GUI test."""

    yield

    if QCoreApplication.instance() is not None:
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    gc.collect()
