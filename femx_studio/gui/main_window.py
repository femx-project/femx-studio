"""Main application window for the surface preprocessing workflow."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QPointF, QSize, Qt
from PySide6.QtGui import (
    QAction,
    QColor,
    QCursor,
    QGuiApplication,
    QIcon,
    QKeySequence,
    QPainter,
    QPen,
    QPixmap,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QLabel,
    QMainWindow,
    QMenuBar,
    QMessageBox,
    QScrollArea,
    QSplitter,
    QStackedWidget,
    QToolBar,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from femx_studio.gui.panels import (
    BoundaryPanel,
    CutPanel,
    ImportPanel,
    MeshingPanel,
    OpeningsPanel,
    RemeshPanel,
    ValidationPanel,
)
from femx_studio.gui.session import StudioSession
from femx_studio.gui.vtk_view import VtkSurfaceView
from femx_studio.gui.window_frame import (
    FramelessWindowController,
    WindowTitleBar,
    install_dialog_window_frame,
)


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
    dialog.window_title_bar, dialog.window_frame_controller = (
        install_dialog_window_frame(dialog)
    )


class MainWindow(QMainWindow):
    """Compose workflow panels and the central VTK surface view."""

    def __init__(self, session: StudioSession | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("mainWindow")
        self.setWindowTitle("femx-studio — Surface Preprocessing")
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self._set_initial_window_geometry()
        self._build_window_chrome()

        self.session = session or StudioSession(self)
        self.import_panel = ImportPanel()
        self.validation_panel = ValidationPanel()
        self.cut_panel = CutPanel()
        self.openings_panel = OpeningsPanel()
        self.boundary_panel = BoundaryPanel()
        self.remesh_panel = RemeshPanel()
        self.meshing_panel = MeshingPanel()
        self.vtk_view = VtkSurfaceView()
        for panel in (
            self.import_panel,
            self.validation_panel,
            self.cut_panel,
            self.openings_panel,
            self.boundary_panel,
            self.remesh_panel,
            self.meshing_panel,
        ):
            panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)

        self._build_central_widget()
        self._build_actions()
        self._connect_session()
        self.statusBar().showMessage("Ready")
        self.statusBar().setSizeGripEnabled(True)
        self.window_frame_controller = FramelessWindowController(self)

    def _build_window_chrome(self) -> None:
        """Create the black title bar and retain a standard application menu."""

        chrome = QWidget()
        chrome.setObjectName("windowChrome")
        chrome.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        layout = QVBoxLayout(chrome)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.window_title_bar = WindowTitleBar(self)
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
        self.project_pane = QWidget()
        self.project_pane.setObjectName("projectPane")
        self.project_pane.setMinimumWidth(170)
        self.project_pane.setMaximumWidth(250)
        project_layout = QVBoxLayout(self.project_pane)
        project_layout.setContentsMargins(10, 12, 10, 10)
        project_layout.setSpacing(8)

        project_title = QLabel("PROJECT")
        project_title.setObjectName("projectPaneTitle")
        self.project_tree = QTreeWidget()
        self.project_tree.setObjectName("projectTree")
        self.project_tree.setHeaderHidden(True)
        self.project_tree.setRootIsDecorated(False)
        self.project_tree.setIndentation(0)
        self.project_tree.setUniformRowHeights(True)
        project_layout.addWidget(project_title)
        project_layout.addWidget(self.project_tree, 1)

        self.properties_pane = QWidget()
        self.properties_pane.setObjectName("propertiesPane")
        self.properties_pane.setMinimumWidth(300)
        self.properties_pane.setMaximumWidth(480)
        properties_layout = QVBoxLayout(self.properties_pane)
        properties_layout.setContentsMargins(0, 0, 0, 0)
        properties_layout.setSpacing(0)

        properties_heading = QWidget()
        properties_heading.setObjectName("propertiesHeading")
        heading_layout = QVBoxLayout(properties_heading)
        heading_layout.setContentsMargins(12, 8, 12, 8)
        heading_layout.setSpacing(1)
        heading_label = QLabel("PROPERTIES")
        heading_label.setObjectName("propertiesPaneTitle")
        self.properties_page_title = QLabel()
        self.properties_page_title.setObjectName("propertiesPageTitle")
        heading_layout.addWidget(heading_label)
        heading_layout.addWidget(self.properties_page_title)

        self.properties_stack = QStackedWidget()
        self.properties_stack.setObjectName("propertiesStack")
        properties_layout.addWidget(properties_heading)
        properties_layout.addWidget(self.properties_stack, 1)

        page_definitions = (
            ("Geometry", (self.import_panel, self.cut_panel, self.openings_panel)),
            ("Surface Mesh", (self.validation_panel, self.remesh_panel)),
            ("Boundaries", (self.boundary_panel,)),
            ("Volume Mesh", (self.meshing_panel,)),
        )
        for page_index, (title, panels) in enumerate(page_definitions):
            self.properties_stack.addWidget(self._property_page(panels))
            item = QTreeWidgetItem((title,))
            item.setData(0, Qt.ItemDataRole.UserRole, page_index)
            self.project_tree.addTopLevelItem(item)

        self.project_tree.currentItemChanged.connect(self._show_property_page)
        self.project_tree.setCurrentItem(self.project_tree.topLevelItem(0))

        self.main_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.main_splitter.setObjectName("mainSplitter")
        self.main_splitter.setHandleWidth(3)
        self.main_splitter.setOpaqueResize(True)
        self.main_splitter.addWidget(self.project_pane)
        self.main_splitter.addWidget(self.vtk_view)
        self.main_splitter.addWidget(self.properties_pane)
        self.main_splitter.setStretchFactor(0, 0)
        self.main_splitter.setStretchFactor(1, 1)
        self.main_splitter.setStretchFactor(2, 0)
        for index in range(3):
            self.main_splitter.setCollapsible(index, False)
        self.main_splitter.setSizes((210, 650, 340))
        self.setCentralWidget(self.main_splitter)

    def _property_page(self, panels: tuple[QWidget, ...]) -> QScrollArea:
        """Wrap one group of existing controls in a scrollable property page."""

        page = QWidget()
        page.setObjectName("propertyPage")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(10)
        for panel in panels:
            layout.addWidget(panel)
        layout.addStretch(1)

        scroll_area = QScrollArea()
        scroll_area.setObjectName("propertiesScrollArea")
        scroll_area.setWidgetResizable(True)
        scroll_area.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll_area.setWidget(page)
        return scroll_area

    def _show_property_page(
        self,
        current: QTreeWidgetItem | None,
        _previous: QTreeWidgetItem | None,
    ) -> None:
        """Show the property page represented by the selected project item."""

        if current is None:
            return
        page_index = current.data(0, Qt.ItemDataRole.UserRole)
        if not isinstance(page_index, int):
            return
        self.properties_stack.setCurrentIndex(page_index)
        self.properties_page_title.setText(current.text(0))

    def _build_actions(self) -> None:
        self.open_action = QAction("Open Surface…", self)
        self.open_action.setObjectName("openSurfaceAction")
        self.open_action.setShortcut(QKeySequence.StandardKey.Open)
        self.open_action.triggered.connect(self._choose_surface)

        self.fit_action = QAction("Fit to View", self)
        self.fit_action.setObjectName("fitViewAction")
        self.fit_action.setEnabled(False)
        self.fit_action.triggered.connect(self.vtk_view.fit_to_view)

        self.mesh_edges_action = QAction("Mesh Edges", self)
        self.mesh_edges_action.setObjectName("meshEdgesAction")
        self.mesh_edges_action.setCheckable(True)
        self.mesh_edges_action.setToolTip(
            "Overlay the surface triangle edges in the 3D view"
        )
        self.mesh_edges_action.toggled.connect(self._set_mesh_edges_visible)

        self.mesh_edge_width_label = QLabel("Edge width")
        self.mesh_edge_width_label.setObjectName("meshEdgeWidthLabel")
        self.mesh_edge_width_label.setEnabled(False)
        self.mesh_edge_width_spin = QDoubleSpinBox()
        self.mesh_edge_width_spin.setObjectName("meshEdgeWidthSpin")
        self.mesh_edge_width_spin.setDecimals(1)
        self.mesh_edge_width_spin.setRange(0.1, 5.0)
        self.mesh_edge_width_spin.setSingleStep(0.1)
        self.mesh_edge_width_spin.setValue(1.0)
        self.mesh_edge_width_spin.setSuffix(" px")
        self.mesh_edge_width_spin.setToolTip(
            "Use a thinner line when dense mesh edges overlap"
        )
        self.mesh_edge_width_spin.setFixedWidth(88)
        self.mesh_edge_width_spin.setEnabled(False)
        self.mesh_edge_width_spin.valueChanged.connect(
            self.vtk_view.set_mesh_edge_width
        )

        exit_action = QAction("Exit", self)
        exit_action.setShortcut(QKeySequence.StandardKey.Quit)
        exit_action.triggered.connect(self.close)

        file_menu = self.app_menu_bar.addMenu("File")
        file_menu.addAction(self.open_action)
        file_menu.addSeparator()
        file_menu.addAction(exit_action)

        view_menu = self.app_menu_bar.addMenu("View")
        view_menu.addAction(self.fit_action)
        view_menu.addAction(self.mesh_edges_action)

        toolbar = QToolBar("Main", self)
        toolbar.setObjectName("mainToolBar")
        toolbar.setMovable(False)
        toolbar.addAction(self.open_action)
        toolbar.addAction(self.fit_action)
        toolbar.addSeparator()
        toolbar.addAction(self.mesh_edges_action)
        toolbar.addWidget(self.mesh_edge_width_label)
        toolbar.addWidget(self.mesh_edge_width_spin)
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
        self.remesh_panel.remesh_requested.connect(self.remesh_surface)
        self.remesh_panel.undo_requested.connect(self.undo_surface_remesh)
        self.meshing_panel.browse_requested.connect(self._choose_mesh_output)
        self.meshing_panel.generate_requested.connect(self.generate_volume_mesh)

    def _set_mesh_edges_visible(self, visible: bool) -> None:
        """Apply the mesh-edge overlay state to the view and width control."""

        self.vtk_view.set_mesh_edges_visible(visible)
        self.mesh_edge_width_label.setEnabled(visible)
        self.mesh_edge_width_spin.setEnabled(visible)

    def _connect_session(self) -> None:
        self.session.source_changed.connect(self.import_panel.set_source_path)
        self.session.source_changed.connect(self.meshing_panel.set_source_path)
        self.session.surface_changed.connect(self.vtk_view.set_surface)
        self.session.surface_changed.connect(lambda _surface: self.fit_action.setEnabled(True))
        self.session.surface_changed.connect(self.openings_panel.set_surface_available)
        self.session.surface_changed.connect(self.cut_panel.set_surface_available)
        self.session.surface_changed.connect(self.boundary_panel.set_surface)
        self.session.surface_changed.connect(self.remesh_panel.set_surface)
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
        self.session.remesh_undo_available_changed.connect(
            self.remesh_panel.set_undo_available
        )
        self.session.surface_remeshed.connect(self.remesh_panel.set_result)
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
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        selected_files = dialog.selectedFiles() if accepted else []
        dialog.deleteLater()
        if not accepted:
            return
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
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        selected_files = dialog.selectedFiles() if accepted else []
        dialog.deleteLater()
        if not accepted:
            return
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

    def remesh_surface(self, target_size: float | None = None) -> bool:
        """Remesh the complete surface and report recoverable GUI failures."""

        if self.vtk_view.cut_active:
            QMessageBox.warning(
                self,
                "Could not remesh surface",
                "Apply or cancel the active plane cut before remeshing.",
            )
            return False

        self.remesh_panel.set_busy(True)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        QApplication.processEvents()
        try:
            self.session.remesh_surface(target_size)
        except Exception as error:
            self.statusBar().showMessage("Surface remeshing failed")
            self.remesh_panel.set_error("Surface remeshing failed")
            QMessageBox.critical(self, "Could not remesh surface", str(error))
            return False
        finally:
            QApplication.restoreOverrideCursor()
            self.remesh_panel.set_busy(False)
        return True

    def undo_surface_remesh(self) -> bool:
        """Restore the surface from immediately before its last remesh."""

        try:
            self.session.undo_surface_remesh()
        except Exception as error:
            self.statusBar().showMessage("Could not undo surface remesh")
            QMessageBox.critical(self, "Could not undo remesh", str(error))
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
