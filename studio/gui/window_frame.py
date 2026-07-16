"""Client-side window frames with rounded corners and full-edge resizing."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, QTimer, Qt
from PySide6.QtGui import QCursor, QMouseEvent, QPainterPath, QRegion
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QWidget,
)


_CORNER_RADIUS = 12.0
_RESIZE_MARGIN = 7
_MAXIMIZED_PROPERTY = "framelessMaximized"


def _is_maximized(window: QWidget) -> bool:
    return window.isMaximized() or bool(window.property(_MAXIMIZED_PROPERTY))


class WindowTitleBar(QWidget):
    """Black client-side title bar for consistent cross-platform styling."""

    def __init__(self,
                 window: QWidget
        ) -> None:
        super().__init__(window)
        self.setObjectName("windowTitleBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setFixedHeight(34)
        self._window = window
        self._drag_offset: QPoint | None = None
        self._normal_geometry: QRect | None = None

        self.title_label = QLabel(window.windowTitle())
        self.title_label.setObjectName("windowTitleLabel")
        self.title_label.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents,
        )

        self.minimize_button = self._control_button(
            "windowMinimizeButton",
            "−",
            "Minimize",
        )
        self.maximize_button = self._control_button(
            "windowMaximizeButton",
            "□",
            "Maximize",
        )
        self.close_button = self._control_button(
            "windowCloseButton",
            "×",
            "Close",
        )
        self.minimize_button.clicked.connect(window.showMinimized)
        self.maximize_button.clicked.connect(self.toggle_maximized)
        self.close_button.clicked.connect(window.close)
        window.windowTitleChanged.connect(self.title_label.setText)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.title_label, 1)
        layout.addWidget(self.minimize_button)
        layout.addWidget(self.maximize_button)
        layout.addWidget(self.close_button)

    def _control_button(self,
                        object_name: str,
                        text: str,
                        tool_tip: str
        ) -> QPushButton:
        button = QPushButton(text)
        button.setObjectName(object_name)
        button.setToolTip(tool_tip)
        button.setFixedSize(44, 34)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        return button

    def update_maximize_button(self) -> None:
        maximized = _is_maximized(self._window)
        self.maximize_button.setText("❐" if maximized else "□")
        self.maximize_button.setToolTip("Restore" if maximized else "Maximize")

    def toggle_maximized(self) -> None:
        if self._window.isMaximized():
            self._window.showNormal()
        elif bool(self._window.property(_MAXIMIZED_PROPERTY)):
            self._window.setProperty(_MAXIMIZED_PROPERTY, False)
            if self._normal_geometry is not None:
                self._window.setGeometry(self._normal_geometry)
        else:
            self._normal_geometry = QRect(self._window.geometry())
            screen = self._window.screen()
            if screen is None:
                return
            self._window.setProperty(_MAXIMIZED_PROPERTY, True)
            self._window.clearMask()
            self._window.setGeometry(screen.availableGeometry())
        self.update_maximize_button()

    def mousePressEvent(self,
                        event: QMouseEvent
        ) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            handle = self._window.windowHandle()
            if handle is not None and handle.startSystemMove():
                event.accept()
                return
            self._drag_offset = event.globalPosition().toPoint() - self._window.pos()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self,
                       event: QMouseEvent
        ) -> None:  # noqa: N802
        if (
            self._drag_offset is not None
            and event.buttons() & Qt.MouseButton.LeftButton
            and not _is_maximized(self._window)
        ):
            self._window.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self,
                          event: QMouseEvent
        ) -> None:  # noqa: N802
        self._drag_offset = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self,
                              event: QMouseEvent
        ) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.toggle_maximized()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class OverlayWindowTitleBar(WindowTitleBar):
    """Title bar overlaid above an existing dialog layout."""

    def __init__(self,
                 window: QWidget
        ) -> None:
        super().__init__(window)
        self._window.installEventFilter(self)
        self._sync_geometry()
        self.show()
        self.raise_()

    def _sync_geometry(self) -> None:
        self.setGeometry(1, 1, max(self._window.width() - 2, 0), 34)

    def _raise_dialog(self) -> None:
        """Keep a newly shown modal file dialog above its parent window."""

        try:
            if self._window.isVisible():
                self._window.raise_()
                self._window.activateWindow()
                self.raise_()
        except RuntimeError:
            # The dialog may have been closed before its queued foreground
            # correction ran.
            return

    def eventFilter(self,
                    watched: QObject,
                    event: QEvent
        ) -> bool:  # noqa: N802
        if watched is self._window:
            if event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
                self._sync_geometry()
                self.raise_()
                if event.type() == QEvent.Type.Show:
                    # QFileDialog populates asynchronously on some window
                    # managers. Reassert its transient stacking once those
                    # initial events have completed, without keeping it on top.
                    QTimer.singleShot(0, self._raise_dialog)
                    QTimer.singleShot(150, self._raise_dialog)
            elif event.type() == QEvent.Type.WindowStateChange:
                self.update_maximize_button()
        return super().eventFilter(watched, event)


class FramelessWindowController(QObject):
    """Round a frameless window and resize it from every edge and corner."""

    def __init__(self,
                 window: QWidget
        ) -> None:
        super().__init__(window)
        self.window = window
        self._manual_resize_edges = Qt.Edges()
        self._resize_origin = QPoint()
        self._resize_geometry = QRect()
        self._cursor_widget: QWidget | None = None
        self._has_resize_cursor_override = False

        window.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        window.setMouseTracking(True)
        for child in window.findChildren(QWidget):
            child.setMouseTracking(True)

        application = QApplication.instance()
        if application is not None:
            application.installEventFilter(self)
        self.update_window_mask()

    def update_window_mask(self) -> None:
        if _is_maximized(self.window) or self.window.isFullScreen():
            self.window.clearMask()
            return
        bounds = QRectF(self.window.rect()).adjusted(0.0, 0.0, -1.0, -1.0)
        path = QPainterPath()
        path.addRoundedRect(bounds, _CORNER_RADIUS, _CORNER_RADIUS)
        self.window.setMask(QRegion(path.toFillPolygon().toPolygon()))

    def edges_at(self,
                 global_position: QPoint
        ) -> Qt.Edges:
        if _is_maximized(self.window) or self.window.isFullScreen():
            return Qt.Edges()
        position = self.window.mapFromGlobal(global_position)
        edges = Qt.Edges()
        if position.x() <= _RESIZE_MARGIN:
            edges |= Qt.Edge.LeftEdge
        elif position.x() >= self.window.width() - _RESIZE_MARGIN - 1:
            edges |= Qt.Edge.RightEdge
        if position.y() <= _RESIZE_MARGIN:
            edges |= Qt.Edge.TopEdge
        elif position.y() >= self.window.height() - _RESIZE_MARGIN - 1:
            edges |= Qt.Edge.BottomEdge
        return edges

    def _set_resize_cursor(self,
                           edges: Qt.Edges,
                           widget: QWidget
        ) -> None:
        if not edges:
            self._restore_cursor()
            return
        if edges in (
            Qt.Edge.TopEdge | Qt.Edge.LeftEdge,
            Qt.Edge.BottomEdge | Qt.Edge.RightEdge,
        ):
            shape = Qt.CursorShape.SizeFDiagCursor
        elif edges in (
            Qt.Edge.TopEdge | Qt.Edge.RightEdge,
            Qt.Edge.BottomEdge | Qt.Edge.LeftEdge,
        ):
            shape = Qt.CursorShape.SizeBDiagCursor
        elif edges & (Qt.Edge.LeftEdge | Qt.Edge.RightEdge):
            shape = Qt.CursorShape.SizeHorCursor
        else:
            shape = Qt.CursorShape.SizeVerCursor

        if self._cursor_widget is not None and self._cursor_widget is not widget:
            self._cursor_widget.unsetCursor()
        widget.setCursor(shape)
        self._cursor_widget = widget
        application = QApplication.instance()
        if application is None:
            return
        cursor = QCursor(shape)
        if self._has_resize_cursor_override:
            application.changeOverrideCursor(cursor)
        else:
            application.setOverrideCursor(cursor)
            self._has_resize_cursor_override = True

    def _restore_cursor(self) -> None:
        if self._cursor_widget is not None:
            try:
                self._cursor_widget.unsetCursor()
            except RuntimeError:
                pass
        self._cursor_widget = None
        if self._has_resize_cursor_override:
            application = QApplication.instance()
            if application is not None:
                application.restoreOverrideCursor()
            self._has_resize_cursor_override = False

    def _begin_resize(self,
                      edges: Qt.Edges,
                      global_position: QPoint
        ) -> bool:
        handle = self.window.windowHandle()
        if handle is not None and handle.startSystemResize(edges):
            return True
        self._manual_resize_edges = edges
        self._resize_origin = global_position
        self._resize_geometry = self.window.geometry()
        self.window.grabMouse()
        return True

    def _resize_manually(self,
                         global_position: QPoint
        ) -> None:
        delta = global_position - self._resize_origin
        original = self._resize_geometry
        x_coordinate = original.x()
        y_coordinate = original.y()
        width = original.width()
        height = original.height()
        minimum_width = max(self.window.minimumWidth(), 360)
        minimum_height = max(self.window.minimumHeight(), 280)

        if self._manual_resize_edges & Qt.Edge.LeftEdge:
            new_x = min(x_coordinate + delta.x(), x_coordinate + width - minimum_width)
            width -= new_x - x_coordinate
            x_coordinate = new_x
        elif self._manual_resize_edges & Qt.Edge.RightEdge:
            width = max(minimum_width, width + delta.x())
        if self._manual_resize_edges & Qt.Edge.TopEdge:
            new_y = min(y_coordinate + delta.y(), y_coordinate + height - minimum_height)
            height -= new_y - y_coordinate
            y_coordinate = new_y
        elif self._manual_resize_edges & Qt.Edge.BottomEdge:
            height = max(minimum_height, height + delta.y())
        self.window.setGeometry(x_coordinate, y_coordinate, width, height)

    def eventFilter(self,
                    watched: QObject,
                    event: QEvent
        ) -> bool:  # noqa: N802
        if watched is self.window and event.type() in (
            QEvent.Type.Resize,
            QEvent.Type.Show,
            QEvent.Type.WindowStateChange,
        ):
            self.update_window_mask()
        if watched is self.window and event.type() == QEvent.Type.WindowDeactivate:
            self._restore_cursor()

        if not isinstance(watched, QWidget) or watched.window() is not self.window:
            return False
        if event.type() == QEvent.Type.MouseMove and isinstance(event, QMouseEvent):
            if self._manual_resize_edges:
                self._resize_manually(event.globalPosition().toPoint())
                return True
            self._set_resize_cursor(
                self.edges_at(event.globalPosition().toPoint()),
                watched,
            )
        elif event.type() == QEvent.Type.MouseButtonPress and isinstance(
            event,
            QMouseEvent,
        ):
            if event.button() == Qt.MouseButton.LeftButton:
                edges = self.edges_at(event.globalPosition().toPoint())
                if edges:
                    return self._begin_resize(edges, event.globalPosition().toPoint())
        elif event.type() == QEvent.Type.MouseButtonRelease:
            if self._manual_resize_edges:
                self._manual_resize_edges = Qt.Edges()
                self.window.releaseMouse()
                self._restore_cursor()
                return True
        elif event.type() == QEvent.Type.Leave and watched is self.window:
            self._restore_cursor()
        return False

    def __del__(self) -> None:
        self._restore_cursor()


def install_dialog_window_frame(dialog: QWidget) -> tuple[OverlayWindowTitleBar, FramelessWindowController]:
    """Add black rounded chrome and full-edge resizing to a Qt dialog."""

    dialog.setContentsMargins(1, 35, 1, 1)
    controller = FramelessWindowController(dialog)
    title_bar = OverlayWindowTitleBar(dialog)
    title_bar.setMouseTracking(True)
    return title_bar, controller
