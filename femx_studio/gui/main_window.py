"""Main application window for the surface preprocessing workflow."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QPointF, QSize, Qt
from PySide6.QtGui import (
    QAction,
    QColor,
    QCursor,
    QGuiApplication,
    QIcon,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPen,
    QPixmap,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenuBar,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from femx_studio.gui.panels import (
    BoundaryPanel,
    CutPanel,
    ImportPanel,
    MeshingPanel,
    OpeningsPanel,
    ValidationPanel,
)
from femx_studio.gui.session import StudioSession
from femx_studio.gui.vtk_view import VtkSurfaceView


def _navigation_icon(direction: str) -> QIcon:
    """Draw a bright navigation chevron that remains visible on dark dialogs."""

    vertices = {
        "back": ((15.0, 4.0), (7.0, 11.0), (15.0, 18.0)),
        "forward": ((7.0, 4.0), (15.0, 11.0), (7.0, 18.0)),
        "parent": ((4.0, 15.0), (11.0, 7.0), (18.0, 15.0)),
    }
    points = QPolygonF([QPointF(x, y) for x, y in vertices[direction]])
    pixmap = QPixmap(22, 22)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    for color, width in (
        (QColor(65, 195, 255, 105), 5.0),
        (QColor("#e8faff"), 2.2),
    ):
        pen = QPen(color, width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawPolyline(points)
    painter.end()
    return QIcon(pixmap)


def _configure_file_dialog(dialog: QFileDialog) -> None:
    """Use the styled Qt dialog and high-contrast navigation controls."""

    dialog.setOption(QFileDialog.Option.DontUseNativeDialog, True)
    icons = {
        "backButton": _navigation_icon("back"),
        "forwardButton": _navigation_icon("forward"),
        "toParentButton": _navigation_icon("parent"),
    }
    for object_name, icon in icons.items():
        button = dialog.findChild(QToolButton, object_name)
        if button is not None:
            button.setIcon(icon)
            button.setIconSize(QSize(22, 22))


class _WindowTitleBar(QWidget):
    """Black client-side title bar for consistent cross-platform styling."""

    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self.setObjectName("windowTitleBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setFixedHeight(34)
        self._window = window
        self._drag_offset: QPoint | None = None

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

    def _control_button(
        self,
        object_name: str,
        text: str,
        tool_tip: str,
    ) -> QPushButton:
        button = QPushButton(text)
        button.setObjectName(object_name)
        button.setToolTip(tool_tip)
        button.setFixedSize(44, 34)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        return button

    def update_maximize_button(self) -> None:
        maximized = self._window.isMaximized()
        self.maximize_button.setText("❐" if maximized else "□")
        self.maximize_button.setToolTip("Restore" if maximized else "Maximize")

    def toggle_maximized(self) -> None:
        if self._window.isMaximized():
            self._window.setWindowState(
                self._window.windowState() & ~Qt.WindowState.WindowMaximized
            )
        else:
            self._window.setWindowState(
                self._window.windowState() | Qt.WindowState.WindowMaximized
            )
        self.update_maximize_button()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            handle = self._window.windowHandle()
            if handle is not None and handle.startSystemMove():
                event.accept()
                return
            self._drag_offset = event.globalPosition().toPoint() - self._window.pos()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if (
            self._drag_offset is not None
            and event.buttons() & Qt.MouseButton.LeftButton
            and not self._window.isMaximized()
        ):
            self._window.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        self._drag_offset = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.toggle_maximized()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class MainWindow(QMainWindow):
    """Compose workflow panels and the central VTK surface view."""

    def __init__(self, session: StudioSession | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("mainWindow")
        self.setWindowTitle("femx-studio — Surface Preprocessing")
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self._set_initial_window_geometry()
        self._build_window_chrome()

        self.session = session or StudioSession(self)
        self.import_panel = ImportPanel()
        self.validation_panel = ValidationPanel()
        self.cut_panel = CutPanel()
        self.openings_panel = OpeningsPanel()
        self.boundary_panel = BoundaryPanel()
        self.meshing_panel = MeshingPanel()
        self.vtk_view = VtkSurfaceView()
        for panel in (
            self.import_panel,
            self.validation_panel,
            self.cut_panel,
            self.openings_panel,
            self.boundary_panel,
            self.meshing_panel,
        ):
            panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)

        self._build_central_widget()
        self._build_actions()
        self._connect_session()
        self.statusBar().showMessage("Ready")
        self.statusBar().setSizeGripEnabled(True)

    def _build_window_chrome(self) -> None:
        """Create the black title bar and retain a standard application menu."""

        chrome = QWidget()
        chrome.setObjectName("windowChrome")
        chrome.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        layout = QVBoxLayout(chrome)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.window_title_bar = _WindowTitleBar(self)
        self.app_menu_bar = QMenuBar(chrome)
        layout.addWidget(self.window_title_bar)
        layout.addWidget(self.app_menu_bar)
        self.setMenuWidget(chrome)

    def _set_initial_window_geometry(self) -> None:
        """Keep the decorated window inside the current screen."""

        screen = QGuiApplication.screenAt(QCursor.pos()) or self.screen()
        available = screen.availableGeometry()
        width = min(1200, max(720, available.width() - 120))
        height = min(760, max(520, available.height() - 150))
        self.resize(width, height)
        self.center_on_current_screen()

    def center_on_current_screen(self) -> None:
        """Place the native window after the window manager has created it."""

        screen = QGuiApplication.screenAt(QCursor.pos()) or self.screen()
        available = screen.availableGeometry()
        self.move(available.center() - self.rect().center())

    def _build_central_widget(self) -> None:
        tools = QWidget()
        tools.setObjectName("workflowTools")
        tools.setMinimumWidth(300)
        tools.setMaximumWidth(440)
        tools_layout = QVBoxLayout(tools)
        tools_layout.addWidget(self.import_panel)
        tools_layout.addWidget(self.validation_panel)
        tools_layout.addWidget(self.cut_panel)
        tools_layout.addWidget(self.openings_panel)
        tools_layout.addWidget(self.boundary_panel)
        tools_layout.addWidget(self.meshing_panel)
        tools_layout.addStretch(1)

        scroll_area = QScrollArea()
        scroll_area.setObjectName("workflowScrollArea")
        scroll_area.setWidgetResizable(True)
        scroll_area.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll_area.setWidget(tools)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setObjectName("mainSplitter")
        splitter.addWidget(scroll_area)
        splitter.addWidget(self.vtk_view)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes((340, 860))
        self.setCentralWidget(splitter)

    def _build_actions(self) -> None:
        self.open_action = QAction("Open Surface…", self)
        self.open_action.setObjectName("openSurfaceAction")
        self.open_action.setShortcut(QKeySequence.StandardKey.Open)
        self.open_action.triggered.connect(self._choose_surface)

        self.fit_action = QAction("Fit to View", self)
        self.fit_action.setObjectName("fitViewAction")
        self.fit_action.setEnabled(False)
        self.fit_action.triggered.connect(self.vtk_view.fit_to_view)

        exit_action = QAction("Exit", self)
        exit_action.setShortcut(QKeySequence.StandardKey.Quit)
        exit_action.triggered.connect(self.close)

        file_menu = self.app_menu_bar.addMenu("File")
        file_menu.addAction(self.open_action)
        file_menu.addSeparator()
        file_menu.addAction(exit_action)

        view_menu = self.app_menu_bar.addMenu("View")
        view_menu.addAction(self.fit_action)

        toolbar = QToolBar("Main", self)
        toolbar.setObjectName("mainToolBar")
        toolbar.setMovable(False)
        toolbar.addAction(self.open_action)
        toolbar.addAction(self.fit_action)
        self.addToolBar(toolbar)

        self.import_panel.browse_requested.connect(self._choose_surface)
        self.import_panel.import_requested.connect(self.load_surface)
        self.openings_panel.detect_requested.connect(self.detect_openings)
        self.openings_panel.cap_all_requested.connect(self.cap_openings)
        self.cut_panel.start_requested.connect(self.start_plane_cut)
        self.cut_panel.flip_requested.connect(self.flip_plane_cut_side)
        self.cut_panel.apply_requested.connect(self.apply_plane_cut)
        self.cut_panel.cancel_requested.connect(self.cancel_plane_cut)
        self.cut_panel.undo_requested.connect(self.undo_plane_cut)
        self.meshing_panel.browse_requested.connect(self._choose_mesh_output)
        self.meshing_panel.generate_requested.connect(self.generate_volume_mesh)

    def _connect_session(self) -> None:
        self.session.source_changed.connect(self.import_panel.set_source_path)
        self.session.source_changed.connect(self.meshing_panel.set_source_path)
        self.session.surface_changed.connect(self.vtk_view.set_surface)
        self.session.surface_changed.connect(lambda _surface: self.fit_action.setEnabled(True))
        self.session.surface_changed.connect(self.openings_panel.set_surface_available)
        self.session.surface_changed.connect(self.cut_panel.set_surface_available)
        self.session.surface_changed.connect(self.boundary_panel.set_surface)
        self.session.surface_changed.connect(self.meshing_panel.set_surface)
        self.session.summary_changed.connect(self.import_panel.set_summary)
        self.session.validation_changed.connect(self.validation_panel.set_report)
        self.session.validation_changed.connect(self.meshing_panel.set_validation)
        self.session.openings_changed.connect(self.openings_panel.set_openings)
        self.session.openings_changed.connect(self.vtk_view.set_openings)
        self.session.boundaries_changed.connect(self.boundary_panel.set_surface)
        self.session.boundaries_changed.connect(self.vtk_view.update_boundary_metadata)
        self.session.cut_undo_available_changed.connect(
            self.cut_panel.set_undo_available
        )
        self.session.mesh_generated.connect(self.meshing_panel.set_generated_summary)
        self.boundary_panel.selection_changed.connect(
            self.vtk_view.set_selected_boundary
        )
        self.boundary_panel.update_requested.connect(self.update_boundary)
        self.session.status_message.connect(self.statusBar().showMessage)

    def _choose_surface(self) -> None:
        dialog = QFileDialog(
            self,
            "Open vessel surface",
            "",
            "Surface files (*.stl *.ply);;STL files (*.stl);;"
            "PLY files (*.ply);;All files (*)",
        )
        dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptOpen)
        _configure_file_dialog(dialog)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        selected_files = dialog.selectedFiles()
        path = selected_files[0] if selected_files else ""
        if path:
            self.import_panel.set_source_path(path)
            self.load_surface(path, self.import_panel.length_unit)

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802
        super().changeEvent(event)
        if (
            event.type() == QEvent.Type.WindowStateChange
            and hasattr(self, "window_title_bar")
        ):
            self.window_title_bar.update_maximize_button()

    def _choose_mesh_output(self) -> None:
        dialog = QFileDialog(
            self,
            "Save volume mesh",
            self.meshing_panel.output_path,
            "Gmsh mesh (*.msh);;All files (*)",
        )
        dialog.setFileMode(QFileDialog.FileMode.AnyFile)
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        _configure_file_dialog(dialog)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        selected_files = dialog.selectedFiles()
        path = selected_files[0] if selected_files else ""
        if path:
            output = Path(path)
            if not output.suffix:
                output = output.with_suffix(".msh")
            self.meshing_panel.set_output_path(str(output))

    def load_surface(self, path: str, length_unit: str = "mm") -> bool:
        """Load a surface and report errors without terminating the GUI."""

        try:
            self.session.load_surface(path, length_unit)
        except Exception as error:  # GUI boundary: preserve the previous valid session
            self.statusBar().showMessage("Surface import failed")
            QMessageBox.critical(self, "Could not open surface", str(error))
            return False
        return True

    def load_stl(self, path: str, length_unit: str = "mm") -> bool:
        """Backward-compatible alias for :meth:`load_surface`."""

        return self.load_surface(path, length_unit)

    def detect_openings(self) -> bool:
        """Detect opening loops and report processing errors in the GUI."""

        try:
            self.session.detect_openings()
        except Exception as error:
            self.statusBar().showMessage("Opening detection failed")
            QMessageBox.critical(self, "Could not detect openings", str(error))
            return False
        return True

    def start_plane_cut(self) -> bool:
        """Start an interactive, non-destructive plane-cut preview."""

        try:
            self.vtk_view.start_plane_cut()
        except Exception as error:
            self.statusBar().showMessage("Could not start plane cut")
            QMessageBox.critical(self, "Could not start plane cut", str(error))
            return False
        self.cut_panel.set_active(True)
        self.statusBar().showMessage("Drag or rotate the plane, then apply the cut")
        return True

    def flip_plane_cut_side(self) -> bool:
        """Switch which side of the preview plane will be retained."""

        try:
            self.vtk_view.flip_plane_cut_side()
        except Exception as error:
            QMessageBox.critical(self, "Could not flip plane cut", str(error))
            return False
        return True

    def apply_plane_cut(self) -> bool:
        """Commit the plane currently displayed in the 3D view."""

        try:
            origin, normal, keep_positive = self.vtk_view.plane_cut_parameters()
            self.session.apply_plane_cut(
                origin,
                normal,
                keep_positive=keep_positive,
            )
        except Exception as error:
            self.statusBar().showMessage("Plane cut failed")
            QMessageBox.critical(self, "Could not apply plane cut", str(error))
            return False
        self.cut_panel.set_active(False)
        return True

    def cancel_plane_cut(self) -> None:
        """Discard the current plane-cut preview."""

        self.vtk_view.cancel_plane_cut()
        self.cut_panel.set_active(False)
        self.statusBar().showMessage("Plane cut canceled")

    def undo_plane_cut(self) -> bool:
        """Restore the surface from immediately before the last cut."""

        try:
            self.session.undo_plane_cut()
        except Exception as error:
            self.statusBar().showMessage("Could not undo plane cut")
            QMessageBox.critical(self, "Could not undo plane cut", str(error))
            return False
        self.cut_panel.set_active(False)
        return True

    def cap_openings(self) -> bool:
        """Create labeled caps for all detected openings."""

        try:
            self.session.cap_detected_openings()
        except Exception as error:
            self.statusBar().showMessage("Cap creation failed")
            QMessageBox.critical(self, "Could not create caps", str(error))
            return False
        return True

    def update_boundary(self, boundary_id: int, name: str, kind: str) -> bool:
        """Apply boundary edits while keeping GUI errors recoverable."""

        try:
            self.session.update_boundary(boundary_id, name, kind)
        except Exception as error:
            self.statusBar().showMessage("Boundary update failed")
            QMessageBox.critical(self, "Could not update boundary", str(error))
            return False
        return True

    def generate_volume_mesh(
        self,
        output_path: str,
        target_size: float | None = None,
    ) -> bool:
        """Generate a Gmsh mesh and report recoverable failures in the GUI."""

        output = Path(output_path).expanduser()
        if output.exists():
            choice = QMessageBox.question(
                self,
                "Replace existing mesh?",
                f"{output} already exists. Replace it?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if choice != QMessageBox.StandardButton.Yes:
                return False

        self.meshing_panel.set_busy(True)
        try:
            self.session.generate_volume_mesh(output, target_size)
        except Exception as error:
            self.statusBar().showMessage("Volume mesh generation failed")
            self.meshing_panel.set_error("Volume mesh generation failed")
            QMessageBox.critical(self, "Could not generate volume mesh", str(error))
            return False
        finally:
            self.meshing_panel.set_busy(False)
        return True
