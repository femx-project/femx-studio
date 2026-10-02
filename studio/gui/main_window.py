"""Main application window for the surface preprocessing workflow."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import (
    QEvent,
    QFileInfo,
    QObject,
    QPoint,
    QPointF,
    QProcess,
    QSettings,
    QSize,
    QTimer,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QColor,
    QCloseEvent,
    QCursor,
    QGuiApplication,
    QIcon,
    QKeySequence,
    QPalette,
    QPainter,
    QPen,
    QPixmap,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFileIconProvider,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QMainWindow,
    QMenu,
    QMenuBar,
    QMessageBox,
    QPlainTextEdit,
    QProxyStyle,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QStyle,
    QStyleOption,
    QTabBar,
    QToolButton,
    QTreeView,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from studio.gui.panels import (
    BoundaryPanel,
    CfdPanel,
    CfdPanelPage,
    CutPanel,
    ImportPanel,
    MeshDisplayPanel,
    MeshingPanel,
    OpeningsPanel,
    RemeshPanel,
    ValidationPanel,
)
from studio.integration import (
    CfdFlowSeries,
    CfdJob,
    CfdJobFiles,
    CfdRuntime,
    CfdRuntimeError,
    CfdRuntimeLocator,
    is_cfd_job_directory,
    load_cfd_result,
    write_cfd_job,
)
from studio.gui.property_section import PropertySection
from studio.gui.session import StudioSession
from studio.gui.theme import (
    DEFAULT_THEME,
    THEME_DESCRIPTIONS,
    THEME_LABELS,
    StudioTheme,
    apply_theme,
    coerce_theme,
    viewer_colors_for,
)
from studio.gui.vtk_view import VtkSurfaceView
from studio.gui.window_frame import (
    FramelessWindowController,
    WindowTitleBar,
    install_dialog_window_frame,
)
from studio.meshing import GmshMeshSummary
from studio.model import CfdSetup, GeometryRevision, SurfaceModel
from studio.processing import summarize_surface
from studio.project import (
    PROJECT_EXTENSION,
    CfdResultReference,
    CfdResultViewState,
)


_PAGE_ROLE = int(Qt.ItemDataRole.UserRole)
_WORKSPACE_ROLE = _PAGE_ROLE + 1
_BOUNDARY_ID_ROLE = _PAGE_ROLE + 2
_CFD_SECTION_ROLE = _BOUNDARY_ID_ROLE + 1
_GEOMETRY_REVISION_ROLE = _CFD_SECTION_ROLE + 1
_CFD_RESULT_VISIBILITY_ROLE = _GEOMETRY_REVISION_ROLE + 1

_GEOMETRY_PAGE = 0
_SURFACE_MESH_PAGE = 1
_BOUNDARIES_PAGE = 2
_VOLUME_MESH_PAGE = 3
_CFD_PAGE = 4
_CUT_PLANE_PAGE = 5

_MODEL_WORKSPACE = 0
_MESH_WORKSPACE = 1
_CFD_WORKSPACE = 2


@dataclass(slots=True)
class _WorkspaceState:
    """Tree and transient display state owned by one editing session."""

    workspace_id: str
    session: StudioSession
    root_item: QTreeWidgetItem
    geometry_item: QTreeWidgetItem
    no_geometry_item: QTreeWidgetItem | None
    boundaries_item: QTreeWidgetItem
    no_boundaries_item: QTreeWidgetItem | None
    boundary_tree_items: dict[int, QTreeWidgetItem]
    mesh_item: QTreeWidgetItem
    surface_mesh_item: QTreeWidgetItem
    volume_mesh_item: QTreeWidgetItem
    volume_mesh_output_item: QTreeWidgetItem | None
    cfd_item: QTreeWidgetItem
    cfd_page_items: dict[CfdPanelPage, QTreeWidgetItem]
    cfd_result_item: QTreeWidgetItem | None = None
    geometry_tree_items: dict[str, QTreeWidgetItem] = field(default_factory=dict)
    visible_geometry_revision_ids: set[str] = field(default_factory=set)
    active_geometry_revision_id: str | None = None
    selected_geometry_revision_id: str | None = None
    cfd_flow_series: CfdFlowSeries | None = None
    standalone_cfd_result: CfdResultReference | None = None
    cfd_result_visible: bool = True
    surface_opacity: float = 1.0


class _ConnectedProjectTreeStyle(QProxyStyle):
    """Draw compact vertical hierarchy guides around branch indicators."""

    def drawPrimitive(
        self,
        element: QStyle.PrimitiveElement,
        option: QStyleOption,
        painter: QPainter,
        widget: QWidget | None = None,
    ) -> None:
        if element == QStyle.PrimitiveElement.PE_IndicatorBranch:
            state = option.state
            item = bool(state & QStyle.StateFlag.State_Item)
            sibling = bool(state & QStyle.StateFlag.State_Sibling)
            children = bool(state & QStyle.StateFlag.State_Children)
            if item or sibling:
                color = option.palette.color(QPalette.ColorRole.Text)
                color.setAlpha(72)
                pen = QPen(color, 1.0)
                pen.setCosmetic(True)
                center = option.rect.center()
                guide_x = center.x()
                indicator_gap = 7
                painter.save()
                painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
                painter.setPen(pen)
                if children:
                    painter.drawLine(
                        guide_x,
                        option.rect.top(),
                        guide_x,
                        center.y() - indicator_gap,
                    )
                    if sibling:
                        painter.drawLine(
                            guide_x,
                            center.y() + indicator_gap,
                            guide_x,
                            option.rect.bottom(),
                        )
                elif sibling:
                    painter.drawLine(
                        guide_x,
                        option.rect.top(),
                        guide_x,
                        option.rect.bottom(),
                    )
                elif item:
                    painter.drawLine(
                        guide_x,
                        option.rect.top(),
                        guide_x,
                        center.y(),
                    )
                painter.restore()
            indicator_option = QStyleOption(option)
            indicator_option.state &= ~(
                QStyle.StateFlag.State_Item | QStyle.StateFlag.State_Sibling
            )
            super().drawPrimitive(element, indicator_option, painter, widget)
            return
        super().drawPrimitive(element, option, painter, widget)


def _project_icon(kind: str) -> QIcon:
    """Load a project-data category icon from the bundled SVG assets."""

    filenames = {
        "geometry": "geometry.svg",
        "boundaries": "boundary.svg",
        "mesh": "mesh.svg",
        "simulation": "simulation.svg",
    }
    if kind not in filenames:
        raise ValueError(f"unknown project icon kind: {kind}")
    icon_path = (
        Path(__file__).resolve().parents[1] / "assets" / "icons" / filenames[kind]
    )
    return QIcon(str(icon_path))


def _file_dialog_icon(kind: str, color: QColor) -> QIcon:
    """Draw one compact file-dialog icon in the active theme color."""

    chevrons = {
        "back": ((15.0, 4.0), (7.0, 11.0), (15.0, 18.0)),
        "forward": ((7.0, 4.0), (15.0, 11.0), (7.0, 18.0)),
        "parent": ((4.0, 15.0), (11.0, 7.0), (18.0, 15.0)),
    }
    pixmap = QPixmap(22, 22)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(color, 1.7)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    if kind in chevrons:
        points = QPolygonF([QPointF(x, y) for x, y in chevrons[kind]])
        painter.drawPolyline(points)
    elif kind in ("folder", "new_folder"):
        outline = QPolygonF(
            [
                QPointF(3, 6),
                QPointF(8, 6),
                QPointF(9.5, 8),
                QPointF(19, 8),
                QPointF(19, 18),
                QPointF(3, 18),
                QPointF(3, 6),
            ]
        )
        painter.drawPolyline(outline)
        if kind == "new_folder":
            painter.drawLine(QPointF(13, 13), QPointF(18, 13))
            painter.drawLine(QPointF(15.5, 10.5), QPointF(15.5, 15.5))
    elif kind == "file":
        outline = QPolygonF(
            [
                QPointF(5, 3),
                QPointF(14, 3),
                QPointF(18, 7),
                QPointF(18, 19),
                QPointF(5, 19),
                QPointF(5, 3),
            ]
        )
        painter.drawPolyline(outline)
        painter.drawLine(QPointF(14, 3), QPointF(14, 7))
        painter.drawLine(QPointF(14, 7), QPointF(18, 7))
    elif kind == "computer":
        display = QPolygonF(
            [
                QPointF(3, 4),
                QPointF(19, 4),
                QPointF(19, 15),
                QPointF(3, 15),
                QPointF(3, 4),
            ]
        )
        painter.drawPolyline(display)
        painter.drawLine(QPointF(11, 15), QPointF(11, 18))
        painter.drawLine(QPointF(7, 19), QPointF(15, 19))
    elif kind == "list":
        painter.setBrush(color)
        for y_coordinate in (6.0, 11.0, 16.0):
            painter.drawEllipse(QPointF(4.5, y_coordinate), 0.8, 0.8)
            painter.drawLine(
                QPointF(8, y_coordinate),
                QPointF(18, y_coordinate),
            )
    elif kind == "detail":
        outline = QPolygonF(
            [
                QPointF(3, 4),
                QPointF(19, 4),
                QPointF(19, 18),
                QPointF(3, 18),
                QPointF(3, 4),
            ]
        )
        painter.drawPolyline(outline)
        painter.drawLine(QPointF(8, 4), QPointF(8, 18))
        painter.drawLine(QPointF(3, 9), QPointF(19, 9))
        painter.drawLine(QPointF(3, 14), QPointF(19, 14))
    else:
        painter.end()
        raise ValueError(f"unknown file-dialog icon kind: {kind}")
    painter.end()
    return QIcon(pixmap)


class _MonochromeFileIconProvider(QFileIconProvider):
    """Supply theme-aware icons for file-dialog locations and entries."""

    def __init__(self, color: QColor) -> None:
        super().__init__()
        self._color = QColor(color)

    def icon(self, icon_type_or_info) -> QIcon:
        if isinstance(icon_type_or_info, QFileInfo):
            kind = "folder" if icon_type_or_info.isDir() else "file"
        elif icon_type_or_info in (
            QFileIconProvider.IconType.Computer,
            QFileIconProvider.IconType.Desktop,
            QFileIconProvider.IconType.Network,
            QFileIconProvider.IconType.Drive,
        ):
            kind = "computer"
        elif icon_type_or_info == QFileIconProvider.IconType.Folder:
            kind = "folder"
        else:
            kind = "file"
        return _file_dialog_icon(kind, self._color)


def _configure_file_dialog(dialog: QFileDialog) -> None:
    """Use the styled Qt dialog and compact monochrome controls."""

    dialog.setOption(QFileDialog.Option.DontUseNativeDialog, True)
    dialog.setWindowModality(Qt.WindowModality.WindowModal)
    dialog.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
    icon_color = dialog.palette().color(QPalette.ColorRole.ButtonText)
    dialog._monochrome_icon_provider = _MonochromeFileIconProvider(icon_color)
    dialog.setIconProvider(dialog._monochrome_icon_provider)
    for button in dialog.findChildren(QToolButton):
        button.setIconSize(QSize(10, 10))
    for view in (
        *dialog.findChildren(QListView),
        *dialog.findChildren(QTreeView),
    ):
        view.setIconSize(QSize(14, 14))
    icons = {
        "backButton": _file_dialog_icon("back", icon_color),
        "forwardButton": _file_dialog_icon("forward", icon_color),
        "toParentButton": _file_dialog_icon("parent", icon_color),
        "newFolderButton": _file_dialog_icon("new_folder", icon_color),
        "listModeButton": _file_dialog_icon("list", icon_color),
        "detailModeButton": _file_dialog_icon("detail", icon_color),
    }
    for object_name, icon in icons.items():
        button = dialog.findChild(QToolButton, object_name)
        if button is not None:
            button.setIcon(icon)
    dialog.window_title_bar, dialog.window_frame_controller = (
        install_dialog_window_frame(dialog)
    )


class _CfdRuntimeDialog(QDialog):
    """Configure one application-wide femx-cfd override."""

    def __init__(
        self, locator: CfdRuntimeLocator, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.locator = locator
        self._test_process: QProcess | None = None
        self._runtime_under_test: CfdRuntime | None = None
        self._test_timer = QTimer(self)
        self._test_timer.setSingleShot(True)
        self._test_timer.timeout.connect(self._test_timed_out)
        self.setObjectName("cfdRuntimeDialog")
        self.setWindowTitle("CFD Runtime")
        self.setMinimumWidth(540)

        introduction = QLabel(
            "Studio detects a bundled, PATH-based, or neighboring Conda "
            "femx-cfd automatically. Select an executable only when "
            "automatic detection is unavailable or you want to override it."
        )
        introduction.setWordWrap(True)

        self.executable_edit = QLineEdit(locator.configured_executable)
        self.executable_edit.setObjectName("cfdRuntimeExecutableEdit")
        self.executable_edit.setPlaceholderText("Automatic detection")
        self.browse_button = QPushButton("Browse…")
        self.browse_button.setObjectName("browseCfdRuntimeButton")
        self.browse_button.clicked.connect(self._browse)
        executable_layout = QHBoxLayout()
        executable_layout.setContentsMargins(0, 0, 0, 0)
        executable_layout.addWidget(self.executable_edit, 1)
        executable_layout.addWidget(self.browse_button)

        self.status_value = QLabel()
        self.status_value.setObjectName("cfdRuntimeStatus")
        self.status_value.setWordWrap(True)

        self.test_button = QPushButton("Test")
        self.test_button.setObjectName("testCfdRuntimeButton")
        self.test_button.clicked.connect(self._test_runtime)
        self.automatic_button = QPushButton("Use automatic detection")
        self.automatic_button.setObjectName("automaticCfdRuntimeButton")
        self.automatic_button.clicked.connect(self._use_automatic)
        tools_layout = QHBoxLayout()
        tools_layout.addWidget(self.test_button)
        tools_layout.addWidget(self.automatic_button)
        tools_layout.addStretch(1)

        self.executable_label = QLabel("Executable")
        self.executable_label.setObjectName("cfdRuntimeFieldLabel")
        self.status_label = QLabel("Status")
        self.status_label.setObjectName("cfdRuntimeFieldLabel")

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(introduction)
        layout.addWidget(self.executable_label)
        layout.addLayout(executable_layout)
        layout.addWidget(self.status_label)
        layout.addWidget(self.status_value)
        layout.addLayout(tools_layout)
        layout.addWidget(self.buttons)
        self.executable_edit.textChanged.connect(self._refresh_status)
        self._refresh_status()
        self.window_title_bar, self.window_frame_controller = (
            install_dialog_window_frame(self)
        )

    def _candidate_runtime(self) -> CfdRuntime:
        executable = self.executable_edit.text().strip()
        if executable:
            return self.locator.runtime_from(executable, "application settings")
        environment_runtime = self.locator.resolve_environment_override()
        if environment_runtime is not None:
            return environment_runtime
        return self.locator.resolve_automatic()

    def _refresh_status(self, *_args: object) -> None:
        try:
            runtime = self._candidate_runtime()
        except CfdRuntimeError as error:
            self.status_value.setText(str(error))
            return
        self.status_value.setText(
            f"Detected {runtime.cfd_executable} ({runtime.source})"
        )

    def _browse(self) -> None:
        current = Path(self.executable_edit.text().strip()).expanduser()
        initial = current.parent if current.name else Path.home()
        dialog = QFileDialog(
            self,
            "Select femx-cfd",
            str(initial),
            "femx-cfd executable (femx-cfd femx-cfd.exe);;All files (*)",
        )
        dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptOpen)
        _configure_file_dialog(dialog)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        selected_files = dialog.selectedFiles() if accepted else []
        dialog.deleteLater()
        if selected_files:
            self.executable_edit.setText(selected_files[0])

    def _use_automatic(self) -> None:
        self.executable_edit.clear()
        try:
            runtime = self._candidate_runtime()
        except CfdRuntimeError as error:
            self.status_value.setText(f"Automatic detection failed: {error}")
            return
        self.status_value.setText(
            f"Automatic detection found {runtime.cfd_executable} "
            f"({runtime.source}). Click OK to use it."
        )

    def _test_runtime(self) -> None:
        if self._test_process is not None:
            return
        try:
            runtime = self._candidate_runtime()
        except CfdRuntimeError as error:
            self.status_value.setText(f"Test unavailable: {error}")
            return
        process = QProcess(self)
        self._test_process = process
        self._runtime_under_test = runtime
        process.errorOccurred.connect(self._test_process_error)
        process.finished.connect(self._test_finished)
        self.test_button.setEnabled(False)
        self.automatic_button.setEnabled(False)
        self.status_value.setText(f"Testing {runtime.cfd_executable}…")
        self._test_timer.start(5000)
        process.start(str(runtime.cfd_executable), ["--help"])

    def _complete_runtime_test(self, message: str) -> None:
        process = self._test_process
        self._test_process = None
        self._runtime_under_test = None
        self._test_timer.stop()
        self.test_button.setEnabled(True)
        self.automatic_button.setEnabled(True)
        self.status_value.setText(message)
        if process is not None:
            process.deleteLater()

    def _test_process_error(self, error: QProcess.ProcessError) -> None:
        if self._test_process is None:
            return
        if error is QProcess.ProcessError.FailedToStart:
            message = "Could not start femx-cfd"
        elif error is QProcess.ProcessError.Crashed:
            message = "femx-cfd terminated unexpectedly"
        else:
            message = f"femx-cfd test failed: {error.name}"
        self._complete_runtime_test(message)

    def _test_finished(
        self,
        exit_code: int,
        exit_status: QProcess.ExitStatus,
    ) -> None:
        if self._test_process is None:
            return
        runtime = self._runtime_under_test
        if exit_status is not QProcess.ExitStatus.NormalExit:
            self._complete_runtime_test("femx-cfd terminated unexpectedly")
        elif exit_code != 0:
            self._complete_runtime_test(
                f"femx-cfd test failed with exit code {exit_code}"
            )
        elif runtime is None:
            self._complete_runtime_test("femx-cfd test completed")
        else:
            self._complete_runtime_test(
                f"femx-cfd is available at {runtime.cfd_executable}"
            )

    def _test_timed_out(self) -> None:
        process = self._test_process
        if process is None:
            return
        process.blockSignals(True)
        process.kill()
        self._complete_runtime_test("femx-cfd test timed out")

    def accept(self) -> None:
        try:
            self.locator.set_configured_executable(
                self.executable_edit.text().strip() or None
            )
        except CfdRuntimeError as error:
            self.status_value.setText(str(error))
            return
        super().accept()


class MainWindow(QMainWindow):
    """Compose workflow panels and the central VTK surface view."""

    theme_changed = Signal(str)

    def __init__(
        self,
        session: StudioSession | None = None,
        parent: QWidget | None = None,
        theme: StudioTheme | str = DEFAULT_THEME,
        settings: QSettings | None = None,
        cfd_runtime_locator: CfdRuntimeLocator | None = None,
    ) -> None:
        super().__init__(parent)
        self.current_theme = coerce_theme(theme)
        self.setObjectName("mainWindow")
        self.setWindowTitle("femx-studio")
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self._set_initial_window_geometry()
        self._build_window_chrome()

        self.settings = (
            settings if settings is not None else QSettings("femx", "femx-studio")
        )
        self.cfd_runtime_locator = (
            cfd_runtime_locator
            if cfd_runtime_locator is not None
            else CfdRuntimeLocator(self.settings)
        )
        self.session = session or StudioSession(self)
        self._workspaces: list[_WorkspaceState] = []
        self._active_workspace: _WorkspaceState | None = None
        self._next_workspace_id = 0
        self._session_connection_handles: dict[int, list[object]] = {}
        self.import_panel = ImportPanel()
        self.validation_panel = ValidationPanel()
        self.cut_panel = CutPanel()
        self.openings_panel = OpeningsPanel()
        self.boundary_panel = BoundaryPanel()
        self.mesh_display_panel = MeshDisplayPanel()
        self.remesh_panel = RemeshPanel()
        self.meshing_panel = MeshingPanel()
        self.cfd_panel = CfdPanel()
        self.cfd_job = CfdJob(parent=self)
        self.cfd_job_files: CfdJobFiles | None = None
        self.cfd_flow_series: CfdFlowSeries | None = None
        self.vtk_view = VtkSurfaceView()
        self._cut_undo_available = False
        self._updating_surface_layers = False
        self._geometry_tree_items: dict[str, QTreeWidgetItem] = {}
        self._visible_geometry_revision_ids: set[str] = set()
        self._active_geometry_revision_id: str | None = None
        self._selected_geometry_revision_id: str | None = None
        for panel in (
            self.import_panel,
            self.validation_panel,
            self.cut_panel,
            self.openings_panel,
            self.boundary_panel,
            self.mesh_display_panel,
            self.remesh_panel,
            self.meshing_panel,
            self.cfd_panel,
        ):
            panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
            panel_layout = panel.layout()
            if panel_layout is not None:
                panel_layout.setContentsMargins(8, 7, 8, 7)
                panel_layout.setSpacing(6)

        self._build_central_widget()
        self._build_actions()
        self._refresh_cfd_runtime_status()
        self.set_theme(self.current_theme, emit_change=False)
        self._connect_session()
        self._connect_cfd_job()
        if self.session.surface is not None:
            self._restore_active_workspace_ui(rebuild_tree=True)
        self._update_document_title()
        self._show_status_message("Ready")
        self.statusBar().setSizeGripEnabled(False)
        self.statusBar().setVisible(False)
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
        self.workspace_bar = QWidget()
        self.workspace_bar.setObjectName("workspaceBar")
        workspace_layout = QHBoxLayout(self.workspace_bar)
        workspace_layout.setContentsMargins(9, 0, 9, 0)
        workspace_layout.setSpacing(9)
        workspace_label = QLabel("WORKSPACE")
        workspace_label.setObjectName("workspaceLabel")
        self.workspace_tabs = QTabBar()
        self.workspace_tabs.setObjectName("workspaceTabs")
        self.workspace_tabs.setDrawBase(False)
        self.workspace_tabs.setExpanding(False)
        self.workspace_tabs.addTab("Model")
        self.workspace_tabs.addTab("Mesh")
        self.workspace_tabs.addTab("CFD")
        workspace_layout.addWidget(workspace_label)
        workspace_layout.addWidget(
            self.workspace_tabs,
            0,
            Qt.AlignmentFlag.AlignBottom,
        )
        workspace_layout.addStretch(1)

        self.project_pane = QWidget()
        self.project_pane.setObjectName("projectPane")
        self.project_pane.setMinimumWidth(160)
        self.project_pane.setMaximumWidth(230)
        project_layout = QVBoxLayout(self.project_pane)
        project_layout.setContentsMargins(4, 5, 4, 4)
        project_layout.setSpacing(3)

        project_title = QLabel("WORKSPACES")
        project_title.setObjectName("projectPaneTitle")
        self.project_tree = QTreeWidget()
        self.project_tree.setObjectName("projectTree")
        self.project_tree.setHeaderHidden(True)
        self.project_tree.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection
        )
        self.project_tree.setToolTip(
            "Use geometry checkboxes to show shapes together; Ctrl/Shift-click "
            "items to edit their opacity together"
        )
        self.project_tree.setRootIsDecorated(True)
        self.project_tree.setIndentation(12)
        self.project_tree.setIconSize(QSize(13, 13))
        self.project_tree.setUniformRowHeights(True)
        self.project_tree_style = _ConnectedProjectTreeStyle()
        self.project_tree_style.setParent(self.project_tree)
        self.project_tree.setStyle(self.project_tree_style)
        project_layout.addWidget(project_title)
        project_layout.addWidget(self.project_tree, 1)

        self.properties_pane = QWidget()
        self.properties_pane.setObjectName("propertiesPane")
        self.properties_pane.setMinimumWidth(190)
        self.properties_pane.setMaximumWidth(420)
        properties_layout = QVBoxLayout(self.properties_pane)
        properties_layout.setContentsMargins(0, 0, 0, 0)
        properties_layout.setSpacing(0)

        properties_heading = QWidget()
        properties_heading.setObjectName("propertiesHeading")
        heading_layout = QVBoxLayout(properties_heading)
        heading_layout.setContentsMargins(9, 5, 9, 5)
        heading_layout.setSpacing(1)
        heading_label = QLabel("PROPERTIES")
        heading_label.setObjectName("propertiesPaneTitle")
        self.properties_page_title = QLabel()
        self.properties_page_title.setObjectName("propertiesPageTitle")
        heading_layout.addWidget(heading_label)
        heading_layout.addWidget(self.properties_page_title)

        self.properties_empty_state = QLabel(
            "Select an item in the project tree\nto edit its properties."
        )
        self.properties_empty_state.setObjectName("propertiesEmptyState")
        self.properties_empty_state.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.properties_stack = QStackedWidget()
        self.properties_stack.setObjectName("propertiesStack")
        properties_layout.addWidget(properties_heading)
        properties_layout.addWidget(self.properties_empty_state, 1)
        properties_layout.addWidget(self.properties_stack, 1)

        page_definitions = (
            (
                ("Import Surface", self.import_panel),
                ("Geometry Tools", self.cut_panel),
                ("Existing Openings", self.openings_panel),
            ),
            (
                ("Display", self.mesh_display_panel),
                ("Validation", self.validation_panel),
                ("Surface Remesh", self.remesh_panel),
            ),
            (("Boundaries", self.boundary_panel),),
            (("Volume Mesh", self.meshing_panel),),
        )
        self.property_sections: dict[int, tuple[PropertySection, ...]] = {}
        for page_index, definitions in enumerate(page_definitions):
            page, sections = self._property_page(definitions)
            self.property_sections[page_index] = sections
            self.properties_stack.addWidget(page)
        self.cfd_scroll_area = QScrollArea()
        self.cfd_scroll_area.setObjectName("propertiesScrollArea")
        self.cfd_scroll_area.setWidgetResizable(True)
        self.cfd_scroll_area.setFrameShape(QScrollArea.Shape.NoFrame)
        self.cfd_scroll_area.setWidget(self.cfd_panel)
        self.property_sections[_CFD_PAGE] = ()
        self.properties_stack.addWidget(self.cfd_scroll_area)
        cut_page, cut_sections = self._property_page(
            (("Plane Cut", self.cut_panel.editor_widget),)
        )
        self.property_sections[_CUT_PLANE_PAGE] = cut_sections
        self.properties_stack.addWidget(cut_page)

        initial_workspace = self._create_workspace_tree(self.session)
        self._workspaces.append(initial_workspace)
        self._use_workspace_tree(initial_workspace)

        self.project_root_item.setExpanded(True)
        self.geometry_item.setExpanded(False)
        self.boundaries_item.setExpanded(False)
        self.mesh_item.setExpanded(False)
        self.cfd_item.setExpanded(False)

        self.project_tree.currentItemChanged.connect(self._show_property_page)
        self.project_tree.itemSelectionChanged.connect(self._sync_workspace_overlays)
        self.project_tree.itemChanged.connect(self._set_surface_layer_visibility)
        self.project_tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.project_tree.customContextMenuRequested.connect(
            self._show_project_tree_context_menu
        )
        self.workspace_tabs.currentChanged.connect(self._switch_workspace)
        self.project_tree.clearSelection()
        self.project_tree.setCurrentItem(None)
        self.properties_page_title.clear()
        self.properties_stack.setVisible(False)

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
        self.main_splitter.setSizes((180, 710, 310))

        self.activity_panel = QWidget()
        self.activity_panel.setObjectName("activityPanel")
        activity_layout = QVBoxLayout(self.activity_panel)
        activity_layout.setContentsMargins(0, 0, 0, 0)
        activity_layout.setSpacing(0)
        activity_heading = QWidget()
        activity_heading.setObjectName("activityHeading")
        activity_heading_layout = QHBoxLayout(activity_heading)
        activity_heading_layout.setContentsMargins(6, 0, 9, 0)
        activity_heading_layout.setSpacing(6)
        self.activity_toggle = QToolButton()
        self.activity_toggle.setObjectName("activityToggle")
        self.activity_toggle.setText("MESSAGES")
        self.activity_toggle.setCheckable(True)
        self.activity_toggle.setArrowType(Qt.ArrowType.RightArrow)
        self.activity_toggle.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        )
        self.activity_summary = QLabel("Ready")
        self.activity_summary.setObjectName("activitySummary")
        self.activity_summary.setSizePolicy(
            QSizePolicy.Policy.Ignored,
            QSizePolicy.Policy.Preferred,
        )
        activity_heading_layout.addWidget(self.activity_toggle)
        activity_heading_layout.addWidget(self.activity_summary, 1)

        self.activity_log = QPlainTextEdit()
        self.activity_log.setObjectName("activityLog")
        self.activity_log.setReadOnly(True)
        self.activity_log.setMaximumBlockCount(300)
        self.activity_log.setVisible(False)
        self.activity_log.setFixedHeight(96)
        activity_layout.addWidget(activity_heading)
        activity_layout.addWidget(self.activity_log)
        self.activity_toggle.toggled.connect(self._set_activity_expanded)

        workspace = QWidget()
        workspace.setObjectName("workspace")
        layout = QVBoxLayout(workspace)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.workspace_bar)
        layout.addWidget(self.main_splitter, 1)
        layout.addWidget(self.activity_panel)
        self.setCentralWidget(workspace)

    @staticmethod
    def _configure_project_item(
        item: QTreeWidgetItem, page_index: int, workspace_index: int
    ) -> None:
        """Associate one project object with its contextual property page."""

        item.setData(0, _PAGE_ROLE, page_index)
        item.setData(0, _WORKSPACE_ROLE, workspace_index)

    def _create_workspace_tree(self, session: StudioSession) -> _WorkspaceState:
        """Create one complete project-tree branch for an editing session."""

        workspace_id = f"workspace-{self._next_workspace_id:04d}"
        self._next_workspace_id += 1
        root_item = QTreeWidgetItem(("Untitled",))
        root_font = root_item.font(0)
        root_font.setBold(True)
        root_item.setFont(0, root_font)
        self._configure_project_item(root_item, _GEOMETRY_PAGE, _MODEL_WORKSPACE)
        self.project_tree.addTopLevelItem(root_item)

        geometry_item = QTreeWidgetItem(("Geometry",))
        geometry_item.setIcon(0, _project_icon("geometry"))
        self._configure_project_item(
            geometry_item,
            _GEOMETRY_PAGE,
            _MODEL_WORKSPACE,
        )
        root_item.addChild(geometry_item)
        no_geometry_item = QTreeWidgetItem(("No geometry loaded",))
        self._configure_project_item(
            no_geometry_item,
            _GEOMETRY_PAGE,
            _MODEL_WORKSPACE,
        )
        no_geometry_item.setFlags(
            no_geometry_item.flags() & ~Qt.ItemFlag.ItemIsUserCheckable
        )
        geometry_item.addChild(no_geometry_item)

        boundaries_item = QTreeWidgetItem(("Boundaries",))
        boundaries_item.setIcon(0, _project_icon("boundaries"))
        self._configure_project_item(
            boundaries_item,
            _BOUNDARIES_PAGE,
            _MODEL_WORKSPACE,
        )
        root_item.addChild(boundaries_item)
        no_boundaries_item = QTreeWidgetItem(("No boundaries",))
        self._configure_project_item(
            no_boundaries_item,
            _BOUNDARIES_PAGE,
            _MODEL_WORKSPACE,
        )
        boundaries_item.addChild(no_boundaries_item)

        mesh_item = QTreeWidgetItem(("Mesh",))
        mesh_item.setIcon(0, _project_icon("mesh"))
        self._configure_project_item(
            mesh_item,
            _SURFACE_MESH_PAGE,
            _MESH_WORKSPACE,
        )
        root_item.addChild(mesh_item)
        surface_mesh_item = QTreeWidgetItem(("Surface Mesh",))
        self._configure_project_item(
            surface_mesh_item,
            _SURFACE_MESH_PAGE,
            _MESH_WORKSPACE,
        )
        mesh_item.addChild(surface_mesh_item)
        volume_mesh_item = QTreeWidgetItem(("Volume Mesh",))
        self._configure_project_item(
            volume_mesh_item,
            _VOLUME_MESH_PAGE,
            _MESH_WORKSPACE,
        )
        mesh_item.addChild(volume_mesh_item)

        cfd_item = QTreeWidgetItem(("CFD",))
        cfd_item.setIcon(0, _project_icon("simulation"))
        self._configure_project_item(cfd_item, _CFD_PAGE, _CFD_WORKSPACE)
        root_item.addChild(cfd_item)
        cfd_page_items: dict[CfdPanelPage, QTreeWidgetItem] = {}
        for page, title in (
            (CfdPanelPage.SETUP, "Physics"),
            (CfdPanelPage.BOUNDARIES, "Boundary Conditions"),
            (CfdPanelPage.SOLVER, "Solver"),
            (CfdPanelPage.RUN, "Run"),
            (CfdPanelPage.RESULTS, "Results"),
        ):
            item = QTreeWidgetItem((title,))
            self._configure_project_item(item, _CFD_PAGE, _CFD_WORKSPACE)
            item.setData(0, _CFD_SECTION_ROLE, page.value)
            cfd_item.addChild(item)
            cfd_page_items[page] = item

        root_item.setExpanded(True)
        return _WorkspaceState(
            workspace_id=workspace_id,
            session=session,
            root_item=root_item,
            geometry_item=geometry_item,
            no_geometry_item=no_geometry_item,
            boundaries_item=boundaries_item,
            no_boundaries_item=no_boundaries_item,
            boundary_tree_items={},
            mesh_item=mesh_item,
            surface_mesh_item=surface_mesh_item,
            volume_mesh_item=volume_mesh_item,
            volume_mesh_output_item=None,
            cfd_item=cfd_item,
            cfd_page_items=cfd_page_items,
        )

    def _use_workspace_tree(self, workspace: _WorkspaceState) -> None:
        """Point active-tree attributes at one workspace branch."""

        self._active_workspace = workspace
        self.project_root_item = workspace.root_item
        self.geometry_item = workspace.geometry_item
        self.no_geometry_item = workspace.no_geometry_item
        self.boundaries_item = workspace.boundaries_item
        self.no_boundaries_item = workspace.no_boundaries_item
        self._boundary_tree_items = workspace.boundary_tree_items
        self.mesh_item = workspace.mesh_item
        self.surface_mesh_item = workspace.surface_mesh_item
        self.volume_mesh_item = workspace.volume_mesh_item
        self.volume_mesh_output_item = workspace.volume_mesh_output_item
        self.cfd_item = workspace.cfd_item
        self.cfd_page_items = workspace.cfd_page_items
        self.cfd_setup_item = workspace.cfd_page_items[CfdPanelPage.SETUP]
        self.cfd_boundaries_item = workspace.cfd_page_items[CfdPanelPage.BOUNDARIES]
        self.cfd_solver_item = workspace.cfd_page_items[CfdPanelPage.SOLVER]
        self.cfd_run_item = workspace.cfd_page_items[CfdPanelPage.RUN]
        self.cfd_results_item = workspace.cfd_page_items[CfdPanelPage.RESULTS]
        self.cfd_result_item = workspace.cfd_result_item
        self._geometry_tree_items = workspace.geometry_tree_items
        self._visible_geometry_revision_ids = workspace.visible_geometry_revision_ids
        self._active_geometry_revision_id = workspace.active_geometry_revision_id
        self._selected_geometry_revision_id = workspace.selected_geometry_revision_id
        self.cfd_flow_series = workspace.cfd_flow_series

    def _sync_active_workspace_state(self) -> None:
        """Retain active aliases before another workspace becomes active."""

        workspace = self._active_workspace
        if workspace is None:
            return
        workspace.no_geometry_item = self.no_geometry_item
        workspace.no_boundaries_item = self.no_boundaries_item
        workspace.boundary_tree_items = self._boundary_tree_items
        workspace.volume_mesh_output_item = self.volume_mesh_output_item
        workspace.cfd_result_item = self.cfd_result_item
        workspace.geometry_tree_items = self._geometry_tree_items
        workspace.visible_geometry_revision_ids = self._visible_geometry_revision_ids
        workspace.active_geometry_revision_id = self._active_geometry_revision_id
        workspace.selected_geometry_revision_id = self._selected_geometry_revision_id
        workspace.cfd_flow_series = self.cfd_flow_series
        if (
            self.cfd_result_item is not None
            and self.cfd_result_item.data(0, _CFD_RESULT_VISIBILITY_ROLE) is True
        ):
            workspace.cfd_result_visible = (
                self.cfd_result_item.checkState(0) == Qt.CheckState.Checked
            )

    def _workspace_for_item(
        self, item: QTreeWidgetItem | None
    ) -> _WorkspaceState | None:
        if item is None:
            return None
        root = item
        while root.parent() is not None:
            root = root.parent()
        return next(
            (
                workspace
                for workspace in self._workspaces
                if workspace.root_item is root
            ),
            None,
        )

    def _selected_workspaces(self) -> tuple[_WorkspaceState, ...]:
        selected_ids = {
            workspace.workspace_id
            for item in self.project_tree.selectedItems()
            if (workspace := self._workspace_for_item(item)) is not None
        }
        return tuple(
            workspace
            for workspace in self._workspaces
            if workspace.workspace_id in selected_ids
        )

    def _sync_workspace_overlays(self) -> None:
        """Overlay checked geometry layers from every non-active workspace."""

        active = self._active_workspace
        overlays: dict[str, tuple[SurfaceModel, float]] = {}
        for workspace in self._workspaces:
            if workspace is active:
                continue
            for revision in workspace.session.geometry_history:
                if revision.revision_id not in workspace.visible_geometry_revision_ids:
                    continue
                layer_id = f"{workspace.workspace_id}:{revision.revision_id}"
                overlays[layer_id] = (
                    revision.surface,
                    workspace.surface_opacity,
                )
        self.vtk_view.set_workspace_overlays(overlays)
        if active is not None:
            self.mesh_display_panel.set_surface_opacity(active.surface_opacity)

    def _set_selected_workspace_opacity(self, opacity: float) -> None:
        """Apply one opacity to all selected workspace geometries."""

        selected = self._selected_workspaces()
        if not selected and self._active_workspace is not None:
            selected = (self._active_workspace,)
        for workspace in selected:
            workspace.surface_opacity = opacity
        if self._active_workspace in selected:
            self.vtk_view.set_surface_opacity(opacity)
        self._sync_workspace_overlays()

    def _reset_workspace_ui(self) -> None:
        """Clear shared inspectors and renderers without changing any tree."""

        self.vtk_view.clear()
        self.import_panel.clear()
        self.validation_panel.clear()
        self.boundary_panel.clear()
        self.openings_panel.clear()
        self.cut_panel.clear()
        self.remesh_panel.clear()
        self.meshing_panel.clear()
        self.cfd_panel.clear()
        self._cut_undo_available = False
        self.undo_cut_action.setEnabled(False)
        self.fit_action.setEnabled(False)
        self.save_project_action.setEnabled(False)
        self.save_project_as_action.setEnabled(False)

    def _restore_active_workspace_ui(self, *, rebuild_tree: bool = False) -> None:
        """Populate shared UI controls from the active independent session."""

        workspace = self._active_workspace
        if workspace is None:
            return
        self._reset_workspace_ui()
        # The VTK flow actors were cleared even when the workspace retains a
        # parsed series, so force the normal restore path to rebuild them.
        self.cfd_flow_series = None
        self.mesh_display_panel.set_surface_opacity(workspace.surface_opacity)
        self.vtk_view.set_surface_opacity(workspace.surface_opacity)
        surface = self.session.surface
        if surface is None:
            if workspace.standalone_cfd_result is not None:
                self._restore_project_cfd_result(
                    workspace.standalone_cfd_result,
                    visible=workspace.cfd_result_visible,
                )
            self._update_document_title()
            return

        display_path = self.session.source_path or self.session.project_path
        if display_path is not None:
            path_text = str(display_path)
            self.import_panel.set_source_path(path_text)
            self.meshing_panel.set_source_path(path_text)
            self.cfd_panel.set_source_path(path_text)
        if rebuild_tree:
            self._update_project_source(str(display_path or "Untitled"))
            if self.session.project_path is not None:
                self._update_project_path(self.session.project_path)
            self._update_geometry_history(
                self.session.geometry_history,
                self.session.active_geometry_revision_id or "",
            )
            self._update_project_surface(surface)
        else:
            visible = self._visible_geometry_revision_ids & {
                revision.revision_id for revision in self.session.geometry_history
            }
            active_id = self.session.active_geometry_revision_id or ""
            if not visible and active_id:
                visible = {active_id}
                self._visible_geometry_revision_ids = visible
            self.vtk_view.set_geometry_history(
                self.session.geometry_history,
                active_id,
                visible,
            )

        self.vtk_view.set_surface(surface)
        self.openings_panel.set_surface_available(surface)
        self.cut_panel.set_surface_available(surface)
        self.boundary_panel.set_surface(surface)
        self.remesh_panel.set_surface(surface)
        self.meshing_panel.set_surface(surface)
        self.cfd_panel.set_surface(surface)
        if self.session.summary is not None:
            self.import_panel.set_summary(self.session.summary)
        if self.session.validation is not None:
            self.validation_panel.set_report(self.session.validation)
            self.meshing_panel.set_validation(self.session.validation)
        self.openings_panel.set_openings(self.session.openings)
        self.vtk_view.set_openings(self.session.openings)
        self.cfd_panel.set_setup(self.session.cfd_setup)
        self._set_cut_undo_available(self.session.can_undo_plane_cut)
        self.remesh_panel.set_undo_available(self.session.can_undo_surface_remesh)
        self.fit_action.setEnabled(True)
        self.save_project_action.setEnabled(True)
        self.save_project_as_action.setEnabled(True)
        if self.session.volume_mesh_summary is not None:
            summary = self.session.volume_mesh_summary
            reference = self.session.volume_mesh_reference
            target_size = reference.target_size if reference is not None else None
            self.meshing_panel.restore_generated_summary(summary, target_size)
            self.cfd_panel.set_mesh_summary(summary)
            if rebuild_tree:
                self._update_project_mesh(summary)
        if self.session.cfd_result is not None:
            self._restore_project_cfd_result(
                self.session.cfd_result,
                visible=workspace.cfd_result_visible,
            )
        self._sync_active_workspace_state()
        self._update_document_title()

    def _activate_workspace(self, workspace: _WorkspaceState) -> bool:
        """Switch all shared editing controls to another tree workspace."""

        if workspace is self._active_workspace:
            return True
        if self.cfd_job.is_active:
            self._show_status_message(
                "Finish or cancel the active CFD run before switching workspaces"
            )
            return False
        if self.vtk_view.cut_active:
            self.vtk_view.cancel_plane_cut()
            self._set_cut_task_active(False)
        selected_item = self.project_tree.currentItem()
        self._sync_active_workspace_state()
        self._disconnect_session(self.session)
        self.session = workspace.session
        self._use_workspace_tree(workspace)
        self._connect_session()
        self._restore_active_workspace_ui()
        if (
            selected_item is None
            or self._workspace_for_item(selected_item) is not workspace
        ):
            self.project_tree.blockSignals(True)
            self.project_tree.setCurrentItem(workspace.root_item)
            self.project_tree.blockSignals(False)
        self._sync_workspace_overlays()
        return True

    def _workspace_for_new_document(
        self,
    ) -> tuple[_WorkspaceState, _WorkspaceState | None]:
        """Reuse the initial empty branch or activate a new workspace."""

        if self.cfd_job.is_active:
            raise RuntimeError(
                "finish or cancel the active CFD run before adding a workspace"
            )
        active = self._active_workspace
        if (
            active is not None
            and self.session.surface is None
            and active.standalone_cfd_result is None
        ):
            return active, None
        previous = active
        workspace = self._create_workspace_tree(StudioSession(self))
        self._workspaces.append(workspace)
        if not self._activate_workspace(workspace):
            index = self.project_tree.indexOfTopLevelItem(workspace.root_item)
            if index >= 0:
                self.project_tree.takeTopLevelItem(index)
            self._workspaces.remove(workspace)
            raise RuntimeError("could not activate the new workspace")
        return workspace, previous

    def _remove_failed_workspace(
        self,
        workspace: _WorkspaceState,
        previous: _WorkspaceState | None,
    ) -> None:
        """Roll back a newly created branch after an import/open failure."""

        if previous is None or workspace not in self._workspaces:
            return
        self._disconnect_session(workspace.session)
        index = self.project_tree.indexOfTopLevelItem(workspace.root_item)
        if index >= 0:
            self.project_tree.takeTopLevelItem(index)
        self._workspaces.remove(workspace)
        self.session = previous.session
        self._use_workspace_tree(previous)
        self._connect_session()
        self._restore_active_workspace_ui()
        self.project_tree.setCurrentItem(previous.root_item)

    def _property_page(
        self, definitions: tuple[tuple[str, QWidget], ...]
    ) -> tuple[QScrollArea, tuple[PropertySection, ...]]:
        """Wrap one group of existing controls in a scrollable property page."""

        page = QWidget()
        page.setObjectName("propertyPage")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(5, 5, 5, 5)
        layout.setSpacing(4)
        sections = tuple(
            PropertySection(title, panel, expanded=index == 0)
            for index, (title, panel) in enumerate(definitions)
        )
        for section in sections:
            layout.addWidget(section)
        layout.addStretch(1)

        scroll_area = QScrollArea()
        scroll_area.setObjectName("propertiesScrollArea")
        scroll_area.setWidgetResizable(True)
        scroll_area.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll_area.setWidget(page)
        return scroll_area, sections

    def _show_property_page(
        self, current: QTreeWidgetItem | None, _previous: QTreeWidgetItem | None
    ) -> None:
        """Show the property page represented by the selected project item."""

        if current is None:
            self.properties_page_title.clear()
            self.properties_empty_state.setVisible(True)
            self.properties_stack.setVisible(False)
            if self.boundary_panel.selected_boundary_id is not None:
                self.boundary_panel.select_boundary(None)
            return
        workspace = self._workspace_for_item(current)
        if workspace is not None and workspace is not self._active_workspace:
            previous_workspace = self._active_workspace
            if not self._activate_workspace(workspace):
                if previous_workspace is not None:
                    self.project_tree.blockSignals(True)
                    self.project_tree.setCurrentItem(previous_workspace.root_item)
                    self.project_tree.blockSignals(False)
                return
        page_index = current.data(0, _PAGE_ROLE)
        if not isinstance(page_index, int):
            return
        self.properties_stack.setCurrentIndex(page_index)
        self.properties_empty_state.setVisible(False)
        self.properties_stack.setVisible(True)
        self.properties_page_title.setText(current.text(0))
        revision_id = current.data(0, _GEOMETRY_REVISION_ROLE)
        if isinstance(revision_id, str):
            self._selected_geometry_revision_id = revision_id
            revision = self.session.geometry_revision(revision_id)
            self.import_panel.set_summary(summarize_surface(revision.surface))
            self.import_panel.set_activation_available(
                revision_id != self.session.active_geometry_revision_id
            )
        else:
            self._selected_geometry_revision_id = None
            self.import_panel.set_activation_available(False)
        self._sync_active_workspace_state()
        if page_index == _CFD_PAGE:
            cfd_page = current.data(0, _CFD_SECTION_ROLE)
            if isinstance(cfd_page, str):
                self.cfd_panel.set_page(cfd_page)
            self._scroll_cfd_page_to_top()
            QTimer.singleShot(0, self._scroll_cfd_page_to_top)
        workspace_index = current.data(0, _WORKSPACE_ROLE)
        if (
            isinstance(workspace_index, int)
            and self.workspace_tabs.currentIndex() != workspace_index
        ):
            self.workspace_tabs.blockSignals(True)
            self.workspace_tabs.setCurrentIndex(workspace_index)
            self.workspace_tabs.blockSignals(False)

        boundary_id = current.data(0, _BOUNDARY_ID_ROLE)
        if isinstance(boundary_id, int):
            self.boundary_panel.select_boundary(boundary_id)
        elif self.boundary_panel.selected_boundary_id is not None:
            self.boundary_panel.select_boundary(None)

    def _scroll_cfd_page_to_top(self) -> None:
        """Reveal the beginning of a newly selected CFD property page."""

        self.cfd_scroll_area.verticalScrollBar().setValue(0)

    def _set_cut_task_active(self, active: bool) -> None:
        """Enter or leave the dedicated Cut Plane property page."""

        self.cut_panel.set_active(active)
        self.project_tree.setEnabled(not active)
        self.workspace_tabs.setEnabled(not active)
        if active:
            self.properties_stack.setCurrentIndex(_CUT_PLANE_PAGE)
            self.properties_page_title.setText("Geometry › Cut Plane")
            return
        self._show_property_page(self.project_tree.currentItem(), None)

    def _sync_project_boundary_selection(self, boundary_id: object) -> None:
        """Keep table selections represented by the corresponding tree object."""

        if isinstance(boundary_id, int):
            item = self._boundary_tree_items.get(boundary_id)
            if item is not None and self.project_tree.currentItem() is not item:
                self.project_tree.setCurrentItem(item)
            return
        current = self.project_tree.currentItem()
        if current is not None and isinstance(current.data(0, _BOUNDARY_ID_ROLE), int):
            self.project_tree.setCurrentItem(self.boundaries_item)

    def _switch_workspace(self, workspace_index: int) -> None:
        """Open the default project object for the selected workspace."""

        target = {
            _MODEL_WORKSPACE: self.geometry_item,
            _MESH_WORKSPACE: self.surface_mesh_item,
            _CFD_WORKSPACE: self.cfd_setup_item,
        }.get(workspace_index)
        if target is not None:
            if workspace_index == _CFD_WORKSPACE:
                self.cfd_item.setExpanded(True)
            self.project_tree.setCurrentItem(target)

    def _set_activity_expanded(self, expanded: bool) -> None:
        """Expand or collapse the persistent processing-message drawer."""

        self.activity_toggle.setArrowType(
            Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow
        )
        self.activity_log.setVisible(expanded)

    def _show_status_message(self, message: str) -> None:
        """Show the latest message and retain it in the activity history."""

        self.statusBar().showMessage(message)
        self.activity_summary.setText(message)
        self.activity_log.appendPlainText(message)

    def _update_project_source(self, source_path: str) -> None:
        """Represent the loaded source as a project object."""

        path = Path(source_path)
        self.project_root_item.setText(0, path.stem)
        self._active_geometry_revision_id = None
        self._selected_geometry_revision_id = None
        if self.volume_mesh_output_item is not None:
            self.volume_mesh_item.removeChild(self.volume_mesh_output_item)
            self.volume_mesh_output_item = None
        self._clear_project_cfd_result()
        self._sync_active_workspace_state()
        self._update_document_title()

    def _update_geometry_history(
        self,
        revisions: object,
        active_revision_id: str,
    ) -> None:
        """Rebuild the Geometry tree from the persistent linear history."""

        if not isinstance(revisions, tuple) or not all(
            isinstance(revision, GeometryRevision) for revision in revisions
        ):
            return
        if not revisions:
            self._updating_surface_layers = True
            try:
                self.geometry_item.takeChildren()
                self.no_geometry_item = QTreeWidgetItem(("No geometry loaded",))
                self._configure_project_item(
                    self.no_geometry_item,
                    _GEOMETRY_PAGE,
                    _MODEL_WORKSPACE,
                )
                self.no_geometry_item.setFlags(
                    self.no_geometry_item.flags() & ~Qt.ItemFlag.ItemIsUserCheckable
                )
                self.geometry_item.addChild(self.no_geometry_item)
            finally:
                self._updating_surface_layers = False
            self._geometry_tree_items = {}
            self._visible_geometry_revision_ids = set()
            self._active_geometry_revision_id = None
            self._selected_geometry_revision_id = None
            self.vtk_view.set_geometry_history((), "", set())
            self._sync_active_workspace_state()
            return
        revision_ids = {revision.revision_id for revision in revisions}
        previous_active_id = self._active_geometry_revision_id
        visible_ids = self._visible_geometry_revision_ids & revision_ids
        if previous_active_id != active_revision_id:
            if previous_active_id is not None:
                visible_ids.discard(previous_active_id)
            visible_ids.add(active_revision_id)
        elif not visible_ids:
            visible_ids.add(active_revision_id)

        current_item = self.project_tree.currentItem()
        current_revision_id = (
            current_item.data(0, _GEOMETRY_REVISION_ROLE)
            if current_item is not None
            else None
        )
        select_geometry_item = previous_active_id is None or isinstance(
            current_revision_id,
            str,
        )
        if previous_active_id != active_revision_id and select_geometry_item:
            preferred_selection = active_revision_id
        elif (
            isinstance(current_revision_id, str) and current_revision_id in revision_ids
        ):
            preferred_selection = current_revision_id
        else:
            preferred_selection = None

        self._updating_surface_layers = True
        try:
            self.geometry_item.takeChildren()
            self._geometry_tree_items = {}
            for revision in revisions:
                label = revision.label
                if revision.revision_id == active_revision_id:
                    label = f"{label} [Active]"
                item = QTreeWidgetItem((label,))
                self._configure_project_item(
                    item,
                    _GEOMETRY_PAGE,
                    _MODEL_WORKSPACE,
                )
                item.setData(
                    0,
                    _GEOMETRY_REVISION_ROLE,
                    revision.revision_id,
                )
                item.setCheckState(
                    0,
                    Qt.CheckState.Checked
                    if revision.revision_id in visible_ids
                    else Qt.CheckState.Unchecked,
                )
                detail = (
                    f"{revision.operation} · "
                    f"{revision.surface.num_triangles:,} triangles"
                )
                if revision.operation == "source" and self.session.source_path:
                    detail = f"{self.session.source_path}\n{detail}"
                item.setToolTip(0, detail)
                self.geometry_item.addChild(item)
                self._geometry_tree_items[revision.revision_id] = item
        finally:
            self._updating_surface_layers = False

        self._visible_geometry_revision_ids = visible_ids
        self._active_geometry_revision_id = active_revision_id
        self._selected_geometry_revision_id = preferred_selection
        self.vtk_view.set_geometry_history(
            revisions,
            active_revision_id,
            visible_ids,
        )
        self.geometry_item.setExpanded(True)
        selected_item = self._geometry_tree_items.get(preferred_selection or "")
        if select_geometry_item and selected_item is not None:
            self.project_tree.setCurrentItem(selected_item)
        self._sync_active_workspace_state()

    def _set_surface_layer_visibility(
        self,
        item: QTreeWidgetItem,
        _column: int,
    ) -> None:
        """Map Geometry and CFD-result checkboxes to viewer layers."""

        if self._updating_surface_layers:
            return
        workspace = self._workspace_for_item(item)
        if workspace is not None and workspace is not self._active_workspace:
            revision_id = item.data(0, _GEOMETRY_REVISION_ROLE)
            if isinstance(revision_id, str):
                if item.checkState(0) == Qt.CheckState.Checked:
                    workspace.visible_geometry_revision_ids.add(revision_id)
                else:
                    workspace.visible_geometry_revision_ids.discard(revision_id)
                self._sync_workspace_overlays()
            return
        if item.data(0, _CFD_RESULT_VISIBILITY_ROLE) is True:
            visible = item.checkState(0) == Qt.CheckState.Checked
            if self._active_workspace is not None:
                self._active_workspace.cfd_result_visible = visible
            if visible:
                self._set_active_geometry_layer_visible(False)
            self.vtk_view.set_flow_visible(visible)
            return
        revision_id = item.data(0, _GEOMETRY_REVISION_ROLE)
        if not isinstance(revision_id, str):
            return
        visible = item.checkState(0) == Qt.CheckState.Checked
        if visible:
            self._visible_geometry_revision_ids.add(revision_id)
        else:
            self._visible_geometry_revision_ids.discard(revision_id)
        self.vtk_view.set_geometry_revision_visible(revision_id, visible)

    def _set_active_geometry_layer_visible(self, visible: bool) -> None:
        active_item = self._geometry_tree_items.get(
            self.session.active_geometry_revision_id or ""
        )
        if active_item is not None:
            active_item.setCheckState(
                0,
                Qt.CheckState.Checked if visible else Qt.CheckState.Unchecked,
            )

    def _show_project_tree_context_menu(self, position: QPoint) -> None:
        """Offer workspace and dependency-aware project-tree actions."""

        item = self.project_tree.itemAt(position)
        if item is None:
            return
        workspace = self._workspace_for_item(item)
        if item.parent() is None and workspace is not None:
            self.project_tree.setCurrentItem(item)
            menu = QMenu(self.project_tree)
            close_action = menu.addAction("Close Workspace…")
            close_action.triggered.connect(lambda: self.close_workspace(workspace))
            menu.exec(self.project_tree.viewport().mapToGlobal(position))
            return
        revision_id = item.data(0, _GEOMETRY_REVISION_ROLE)
        if not isinstance(revision_id, str):
            return
        self.project_tree.setCurrentItem(item)
        menu = self._build_geometry_context_menu(revision_id)
        menu.exec(self.project_tree.viewport().mapToGlobal(position))

    def close_workspace(self, workspace: _WorkspaceState | None = None) -> bool:
        """Close one tree workspace after handling its unsaved project."""

        target = workspace or self._active_workspace
        if target is None or target not in self._workspaces:
            return False
        if target is not self._active_workspace and not self._activate_workspace(
            target
        ):
            return False
        if self.cfd_job.is_active:
            self._show_status_message(
                "Finish or cancel the active CFD run before closing its workspace"
            )
            return False
        if not self._confirm_discard_changes("closing this workspace"):
            return False

        target_index = self._workspaces.index(target)
        self._disconnect_session(target.session)
        tree_index = self.project_tree.indexOfTopLevelItem(target.root_item)
        if tree_index >= 0:
            self.project_tree.takeTopLevelItem(tree_index)
        self._workspaces.remove(target)

        if not self._workspaces:
            replacement = self._create_workspace_tree(StudioSession(self))
            self._workspaces.append(replacement)
        next_index = min(target_index, len(self._workspaces) - 1)
        replacement = self._workspaces[next_index]
        self.session = replacement.session
        self._use_workspace_tree(replacement)
        self._connect_session()
        self._restore_active_workspace_ui()
        self.project_tree.setCurrentItem(replacement.root_item)
        return True

    def _build_geometry_context_menu(self, revision_id: str) -> QMenu:
        """Build the context menu separately so its actions are testable."""

        self.session.geometry_revision(revision_id)
        menu = QMenu(self.project_tree)
        activate_action = menu.addAction("Set as Active")
        activate_action.setEnabled(
            revision_id != self.session.active_geometry_revision_id
        )
        delete_action = menu.addAction("Delete…")
        activate_action.triggered.connect(self._activate_selected_geometry_revision)
        delete_action.triggered.connect(
            lambda: self._delete_geometry_revision(revision_id)
        )
        return menu

    def _delete_geometry_revision(self, revision_id: str) -> bool:
        """Confirm and delete one Geometry entry and all dependent state."""

        try:
            revision = self.session.geometry_revision(revision_id)
            geometry_count, removes_mesh, removes_cfd = (
                self.session.geometry_revision_deletion_summary(revision_id)
            )
        except ValueError:
            return False

        items = [
            f"- {geometry_count} Geometry entr{'y' if geometry_count == 1 else 'ies'}"
        ]
        if removes_mesh:
            items.append("- Volume mesh")
        if removes_cfd:
            items.append("- CFD result")
        subject = "Source" if revision.operation == "source" else revision.label
        choice = QMessageBox.warning(
            self,
            "Delete Geometry and dependent data",
            f"Delete {subject} and all dependent data?\n\n"
            "This will remove:\n"
            + "\n".join(items)
            + "\n\nExternal mesh files and CFD run directories will not be deleted.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if choice != QMessageBox.StandardButton.Yes:
            return False
        try:
            self.session.delete_geometry_revision(revision_id)
        except Exception as error:
            self._show_status_message("Could not delete Geometry history")
            QMessageBox.critical(
                self,
                "Could not delete Geometry history",
                str(error),
            )
            return False
        return True

    def _clear_loaded_session(self) -> None:
        """Restore the initial UI after deleting Geometry Source."""

        self.project_root_item.setText(0, "Untitled")
        self.project_root_item.setToolTip(0, "")
        self.project_tree.clearSelection()
        self.project_tree.setCurrentItem(None)
        self._selected_geometry_revision_id = None
        self._visible_geometry_revision_ids = set()
        self._active_geometry_revision_id = None

        self.boundaries_item.takeChildren()
        self._boundary_tree_items = {}
        self.no_boundaries_item = QTreeWidgetItem(("No boundaries",))
        self._configure_project_item(
            self.no_boundaries_item,
            _BOUNDARIES_PAGE,
            _MODEL_WORKSPACE,
        )
        self.boundaries_item.addChild(self.no_boundaries_item)
        if self.volume_mesh_output_item is not None:
            self.volume_mesh_item.removeChild(self.volume_mesh_output_item)
            self.volume_mesh_output_item = None
        self.surface_mesh_item.setToolTip(0, "")
        self._clear_project_cfd_result()

        self.vtk_view.clear()
        self.import_panel.clear()
        self.validation_panel.clear()
        self.boundary_panel.clear()
        self.openings_panel.clear()
        self.cut_panel.clear()
        self.remesh_panel.clear()
        self.meshing_panel.clear()
        self.cfd_panel.clear()
        self._cut_undo_available = False
        self.undo_cut_action.setEnabled(False)
        self.fit_action.setEnabled(False)
        self.save_project_action.setEnabled(False)
        self.save_project_as_action.setEnabled(False)
        self._sync_active_workspace_state()
        self._sync_workspace_overlays()
        self._update_document_title()

    def _update_project_path(self, project_path: object) -> None:
        """Use the saved project name as the project hierarchy root."""

        if isinstance(project_path, Path):
            self.project_root_item.setText(0, project_path.stem)
            self.project_root_item.setToolTip(0, str(project_path))
        else:
            self.project_root_item.setToolTip(0, "")
        self._sync_active_workspace_state()
        self._update_document_title()

    def _update_document_title(self, *_args: object) -> None:
        """Show the active document and an asterisk for unsaved changes."""

        document_path = self.session.project_path or self.session.source_path
        if document_path is None:
            self.setWindowTitle("femx-studio")
            return
        marker = "*" if self.session.is_dirty else ""
        self.setWindowTitle(f"{document_path.name}{marker} — femx-studio")

    def _update_project_surface(self, surface: SurfaceModel) -> None:
        """Refresh surface and boundary objects after a processing operation."""

        if self.volume_mesh_output_item is not None:
            self.volume_mesh_item.removeChild(self.volume_mesh_output_item)
            self.volume_mesh_output_item = None
        self._clear_project_cfd_result()
        self.surface_mesh_item.setToolTip(
            0,
            f"{surface.num_triangles:,} surface triangles",
        )
        selected_boundary_id = self.boundary_panel.selected_boundary_id
        self.boundaries_item.takeChildren()
        self.no_boundaries_item = None
        self._boundary_tree_items = {}
        for boundary_id, boundary in sorted(surface.boundaries.items()):
            item = QTreeWidgetItem((boundary.name,))
            self._configure_project_item(
                item,
                _BOUNDARIES_PAGE,
                _MODEL_WORKSPACE,
            )
            item.setData(0, _BOUNDARY_ID_ROLE, boundary_id)
            item.setToolTip(
                0,
                f"Internal ID {boundary_id} · {boundary.source.value}",
            )
            self.boundaries_item.addChild(item)
            self._boundary_tree_items[boundary_id] = item
        if not self._boundary_tree_items:
            self.no_boundaries_item = QTreeWidgetItem(("No boundaries",))
            self._configure_project_item(
                self.no_boundaries_item,
                _BOUNDARIES_PAGE,
                _MODEL_WORKSPACE,
            )
            self.boundaries_item.addChild(self.no_boundaries_item)
        elif selected_boundary_id in self._boundary_tree_items:
            self.project_tree.setCurrentItem(
                self._boundary_tree_items[selected_boundary_id]
            )
        self.boundaries_item.setExpanded(True)
        self._sync_active_workspace_state()

    def _clear_project_cfd_result(self) -> None:
        self.cfd_flow_series = None
        self.cfd_panel.set_result_available(False)
        self.vtk_view.set_flow_visible(False)
        if self.cfd_result_item is not None:
            self.cfd_results_item.removeChild(self.cfd_result_item)
            self.cfd_result_item = None
        self._sync_active_workspace_state()

    def _update_project_mesh(self, summary: GmshMeshSummary) -> None:
        """Add the generated volume mesh to the project hierarchy."""

        if self.volume_mesh_output_item is not None:
            self.volume_mesh_item.removeChild(self.volume_mesh_output_item)
        path = summary.output_path
        self.volume_mesh_output_item = QTreeWidgetItem((path.name,))
        self._configure_project_item(
            self.volume_mesh_output_item,
            _VOLUME_MESH_PAGE,
            _MESH_WORKSPACE,
        )
        self.volume_mesh_output_item.setToolTip(0, str(path))
        self.volume_mesh_item.addChild(self.volume_mesh_output_item)
        self.volume_mesh_item.setExpanded(True)
        reference = self.session.volume_mesh_reference
        target_size = reference.target_size if reference is not None else None
        self.meshing_panel.restore_generated_summary(summary, target_size)
        self._sync_active_workspace_state()

    def _handle_project_resource_warning(self, message: str) -> None:
        """Keep a project usable while making an external-file failure visible."""

        reference = self.session.volume_mesh_reference
        if reference is not None and self.session.volume_mesh_summary is None:
            if self.volume_mesh_output_item is not None:
                self.volume_mesh_item.removeChild(self.volume_mesh_output_item)
            self.volume_mesh_output_item = QTreeWidgetItem(
                (f"{reference.path.name} (missing)",)
            )
            self._configure_project_item(
                self.volume_mesh_output_item,
                _VOLUME_MESH_PAGE,
                _MESH_WORKSPACE,
            )
            self.volume_mesh_output_item.setToolTip(0, message)
            self.volume_mesh_item.addChild(self.volume_mesh_output_item)
            self.volume_mesh_item.setExpanded(True)
            self.meshing_panel.set_error(message)
        self._show_status_message(message)
        self.activity_toggle.setChecked(True)

    def _build_actions(self) -> None:
        self.open_action = QAction("Open Mesh…", self)
        self.open_action.setObjectName("openSurfaceAction")
        self.open_action.setShortcut(QKeySequence.StandardKey.Open)
        self.open_action.triggered.connect(self._choose_surface)

        self.open_project_action = QAction("Open Project…", self)
        self.open_project_action.setObjectName("openProjectAction")
        self.open_project_action.setShortcut(QKeySequence("Ctrl+Shift+O"))
        self.open_project_action.triggered.connect(self._choose_project)

        self.open_cfd_result_action = QAction("Open CFD Result…", self)
        self.open_cfd_result_action.setObjectName("openCfdResultAction")
        self.open_cfd_result_action.triggered.connect(self._choose_cfd_flow_result)

        self.save_project_action = QAction("Save Project", self)
        self.save_project_action.setObjectName("saveProjectAction")
        self.save_project_action.setShortcut(QKeySequence.StandardKey.Save)
        self.save_project_action.setEnabled(False)
        self.save_project_action.triggered.connect(
            lambda _checked=False: self.save_project()
        )

        self.save_project_as_action = QAction("Save Project As…", self)
        self.save_project_as_action.setObjectName("saveProjectAsAction")
        self.save_project_as_action.setShortcut(QKeySequence.StandardKey.SaveAs)
        self.save_project_as_action.setEnabled(False)
        self.save_project_as_action.triggered.connect(
            lambda _checked=False: self.save_project_as()
        )

        self.fit_action = QAction("Fit", self)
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

        exit_action = QAction("Exit", self)
        exit_action.setShortcut(QKeySequence.StandardKey.Quit)
        exit_action.triggered.connect(self.close)

        self.undo_cut_action = QAction("Undo Cut", self)
        self.undo_cut_action.setObjectName("undoCutAction")
        self.undo_cut_action.setShortcut(QKeySequence.StandardKey.Undo)
        self.undo_cut_action.setEnabled(False)
        self.undo_cut_action.triggered.connect(self.undo_plane_cut)

        self.cfd_runtime_action = QAction("CFD Runtime…", self)
        self.cfd_runtime_action.setObjectName("cfdRuntimeAction")
        self.cfd_runtime_action.triggered.connect(self.configure_cfd_runtime)

        self.file_menu = self.app_menu_bar.addMenu("File")
        self.file_menu.addAction(self.open_action)
        self.file_menu.addAction(self.open_cfd_result_action)
        self.file_menu.addAction(self.open_project_action)
        self.file_menu.addSeparator()
        self.file_menu.addAction(self.save_project_action)
        self.file_menu.addAction(self.save_project_as_action)
        self.file_menu.addSeparator()
        self.file_menu.addAction(exit_action)

        edit_menu = self.app_menu_bar.addMenu("Edit")
        edit_menu.addAction(self.undo_cut_action)

        self.view_menu = self.app_menu_bar.addMenu("View")
        self.view_menu.addAction(self.fit_action)

        self.theme_menu = self.view_menu.addMenu("Theme")
        self.theme_action_group = QActionGroup(self)
        self.theme_action_group.setExclusive(True)
        self.theme_actions: dict[StudioTheme, QAction] = {}
        object_names = {
            StudioTheme.DARK: "darkThemeAction",
            StudioTheme.LIGHT: "lightThemeAction",
        }
        for theme in StudioTheme:
            action = QAction(THEME_LABELS[theme], self)
            action.setObjectName(object_names[theme])
            action.setCheckable(True)
            action.setStatusTip(THEME_DESCRIPTIONS[theme])
            action.setData(theme.value)
            action.setChecked(theme is self.current_theme)
            action.triggered.connect(
                lambda _checked=False, selected_theme=theme: self.set_theme(
                    selected_theme
                )
            )
            self.theme_action_group.addAction(action)
            self.theme_menu.addAction(action)
            self.theme_actions[theme] = action

        self.view_menu.addSeparator()
        self.view_menu.addAction(self.mesh_edges_action)

        settings_menu = self.app_menu_bar.addMenu("Settings")
        settings_menu.addAction(self.cfd_runtime_action)

        self.import_panel.browse_requested.connect(self._choose_surface)
        self.import_panel.import_requested.connect(self._apply_import_settings)
        self.import_panel.length_unit_changed.connect(self.change_length_unit)
        self.import_panel.activate_requested.connect(
            self._activate_selected_geometry_revision
        )
        self.openings_panel.detect_requested.connect(self.detect_openings)
        self.openings_panel.cap_all_requested.connect(self.cap_openings)
        self.cut_panel.start_requested.connect(self.start_plane_cut)
        self.cut_panel.flip_requested.connect(self.flip_plane_cut_side)
        self.cut_panel.apply_requested.connect(self.apply_plane_cut)
        self.cut_panel.cancel_requested.connect(self.cancel_plane_cut)
        self.cut_panel.select_all_requested.connect(
            self.vtk_view.select_all_cut_candidates
        )
        self.cut_panel.clear_selection_requested.connect(
            self.vtk_view.clear_cut_candidate_selection
        )
        self.vtk_view.cut_candidates_changed.connect(self.cut_panel.set_cut_candidates)
        self.remesh_panel.remesh_requested.connect(self.remesh_surface)
        self.remesh_panel.undo_requested.connect(self.undo_surface_remesh)
        self.meshing_panel.browse_requested.connect(self._choose_mesh_output)
        self.meshing_panel.generate_requested.connect(self.generate_volume_mesh)
        self.cfd_panel.browse_requested.connect(self._choose_cfd_job_directory)
        self.cfd_panel.runtime_settings_requested.connect(self.configure_cfd_runtime)
        self.cfd_panel.run_requested.connect(self.run_cfd)
        self.cfd_panel.cancel_requested.connect(self.cfd_job.cancel)
        self.cfd_panel.velocity_component_changed.connect(
            self._set_cfd_velocity_component
        )
        self.cfd_panel.color_range_changed.connect(self._set_cfd_color_range)
        self.cfd_panel.slice_changed.connect(self._set_cfd_slice)
        self.cfd_panel.slice_context_visibility_changed.connect(
            self._set_cfd_slice_context_visible
        )
        self.cfd_panel.slice_position_changed.connect(self._set_cfd_slice_position)
        self.cfd_panel.slice_smoothing_changed.connect(self._set_cfd_slice_smoothing)
        self.cfd_panel.slice_widget_visibility_changed.connect(
            self._set_cfd_slice_widget_visible
        )
        self.vtk_view.flow_slice_position_changed.connect(
            self._sync_cfd_slice_position_from_view
        )
        self.cfd_panel.time_step_changed.connect(self._set_cfd_result_time_step)
        self.cfd_panel.setup_changed.connect(self._set_cfd_setup)
        self.cfd_panel.boundary_selected.connect(self.vtk_view.set_selected_boundary)
        self.boundary_panel.selection_changed.connect(
            self.vtk_view.set_selected_boundary
        )
        self.boundary_panel.selection_changed.connect(
            self._sync_project_boundary_selection
        )
        self.boundary_panel.update_requested.connect(self.update_boundary)
        self.mesh_display_panel.edges_visible_changed.connect(
            self.mesh_edges_action.setChecked
        )
        self.mesh_display_panel.surface_opacity_changed.connect(
            self._set_selected_workspace_opacity
        )
        self.mesh_display_panel.edge_width_changed.connect(
            self.vtk_view.set_mesh_edge_width
        )
        self.mesh_display_panel.edge_opacity_changed.connect(
            self.vtk_view.set_mesh_edge_opacity
        )

    def set_theme(self, theme: StudioTheme | str, *, emit_change: bool = True) -> None:
        """Apply one named widget and viewer theme to the running window."""

        selected_theme = coerce_theme(theme)
        application = QApplication.instance()
        if isinstance(application, QApplication):
            apply_theme(application, selected_theme)
        self.vtk_view.set_theme_colors(viewer_colors_for(selected_theme))
        self.current_theme = selected_theme
        action = self.theme_actions.get(selected_theme)
        if action is not None:
            action.setChecked(True)
        if emit_change:
            self.theme_changed.emit(selected_theme.value)

    def _set_mesh_edges_visible(self, visible: bool) -> None:
        """Synchronize mesh-edge visibility across the menu and inspector."""

        self.vtk_view.set_mesh_edges_visible(visible)
        self.mesh_display_panel.set_edges_visible(visible)

    def _set_cfd_setup(self, setup: object) -> None:
        """Route shared CFD controls to the currently active session."""

        if isinstance(setup, CfdSetup):
            self.session.set_cfd_setup(setup)

    def _enable_surface_actions(self, _surface: object) -> None:
        self.fit_action.setEnabled(True)
        self.save_project_action.setEnabled(True)
        self.save_project_as_action.setEnabled(True)

    def _session_connections(self, session: StudioSession) -> tuple[tuple, ...]:
        """Return the shared UI bindings for one active session."""

        return (
            (session.source_changed, self.import_panel.set_source_path),
            (session.source_changed, self.meshing_panel.set_source_path),
            (session.source_changed, self.cfd_panel.set_source_path),
            (session.source_changed, self._update_project_source),
            (session.session_cleared, self._clear_loaded_session),
            (session.project_path_changed, self._update_project_path),
            (session.dirty_changed, self._update_document_title),
            (session.surface_changed, self.vtk_view.set_surface),
            (session.surface_changed, self._update_project_surface),
            (session.geometry_history_changed, self._update_geometry_history),
            (session.surface_changed, self._enable_surface_actions),
            (session.surface_changed, self.openings_panel.set_surface_available),
            (session.surface_changed, self.cut_panel.set_surface_available),
            (session.surface_changed, self.boundary_panel.set_surface),
            (session.surface_changed, self.remesh_panel.set_surface),
            (session.surface_changed, self.meshing_panel.set_surface),
            (session.surface_changed, self.cfd_panel.set_surface),
            (session.summary_changed, self.import_panel.set_summary),
            (session.validation_changed, self.validation_panel.set_report),
            (session.validation_changed, self.meshing_panel.set_validation),
            (session.openings_changed, self.openings_panel.set_openings),
            (session.openings_changed, self.vtk_view.set_openings),
            (session.boundaries_changed, self.boundary_panel.set_surface),
            (session.boundaries_changed, self.vtk_view.update_boundary_metadata),
            (session.boundaries_changed, self._update_project_surface),
            (session.boundaries_changed, self.cfd_panel.set_surface),
            (session.cfd_setup_changed, self.cfd_panel.set_setup),
            (session.cfd_result_changed, self._restore_project_cfd_result),
            (session.length_unit_changed, self._update_length_unit),
            (session.project_resource_warning, self._handle_project_resource_warning),
            (session.cut_undo_available_changed, self._set_cut_undo_available),
            (
                session.remesh_undo_available_changed,
                self.remesh_panel.set_undo_available,
            ),
            (session.surface_remeshed, self.remesh_panel.set_result),
            (session.mesh_generated, self.meshing_panel.set_generated_summary),
            (session.mesh_generated, self._update_project_mesh),
            (session.mesh_generated, self.cfd_panel.set_mesh_summary),
            (session.status_message, self._show_status_message),
        )

    def _connect_session(self) -> None:
        session_id = id(self.session)
        if session_id in self._session_connection_handles:
            return
        self._session_connection_handles[session_id] = [
            signal.connect(slot)
            for signal, slot in self._session_connections(self.session)
        ]

    def _disconnect_session(self, session: StudioSession) -> None:
        """Detach shared controls before activating another session."""

        for connection in self._session_connection_handles.pop(id(session), []):
            QObject.disconnect(connection)

    def _connect_cfd_job(self) -> None:
        self.cfd_job.progress_received.connect(self._handle_cfd_progress)
        self.cfd_job.message_received.connect(self._handle_cfd_message)
        self.cfd_job.completed.connect(self._handle_cfd_completed)
        self.cfd_job.failed.connect(self._handle_cfd_failed)
        self.cfd_job.canceled.connect(self._handle_cfd_canceled)

    def _set_cut_undo_available(self, available: bool) -> None:
        """Track cut history while disabling Undo during an active preview."""

        self._cut_undo_available = available
        self.undo_cut_action.setEnabled(available and not self.vtk_view.cut_active)

    def _apply_import_settings(self, path: str, length_unit: str) -> None:
        """Create a workspace for a new source or update the current unit."""

        source_path = Path(path).expanduser().resolve()
        if self.session.source_path == source_path and self.session.surface is not None:
            self.change_length_unit(length_unit)
            return
        self.load_surface(str(source_path), length_unit)

    def change_length_unit(self, length_unit: str) -> bool:
        """Change coordinate interpretation without reloading the model."""

        if self.session.surface is None:
            return False
        try:
            self.session.set_length_unit(length_unit)
        except Exception as error:
            self._show_status_message("Length-unit change failed")
            QMessageBox.critical(self, "Could not change length unit", str(error))
            return False
        return True

    def _activate_selected_geometry_revision(self) -> bool:
        """Use the selected stored Geometry state for subsequent operations."""

        revision_id = self._selected_geometry_revision_id
        if (
            revision_id is None
            or revision_id == self.session.active_geometry_revision_id
        ):
            return False
        try:
            self.session.activate_geometry_revision(revision_id)
        except Exception as error:
            self._show_status_message("Could not activate Geometry history entry")
            QMessageBox.critical(
                self,
                "Could not activate Geometry history entry",
                str(error),
            )
            return False
        return True

    def _confirm_truncate_geometry_history(self) -> bool:
        """Confirm branching by removing revisions after the active entry."""

        count = self.session.future_geometry_revision_count
        if count == 0:
            return True
        revision = self.session.active_geometry_revision
        label = revision.label if revision is not None else "the active entry"
        choice = QMessageBox.warning(
            self,
            "Replace later Geometry history",
            f"Continue processing from {label}?\n\n"
            f"This will remove {count} later Geometry history "
            f"entr{'y' if count == 1 else 'ies'} from the project. "
            "Mesh or CFD references attached to those entries will be forgotten. "
            "External files will not be deleted.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        return choice == QMessageBox.StandardButton.Yes

    def _update_length_unit(self, surface: SurfaceModel) -> None:
        """Refresh unit-dependent UI while retaining mesh and CFD settings."""

        self.vtk_view.update_boundary_metadata(surface)
        self.remesh_panel.set_surface(surface)
        self.meshing_panel.update_length_unit(surface)
        self.cfd_panel.update_length_unit(surface)
        self._clear_project_cfd_result()

    def _choose_surface(self) -> None:
        dialog = QFileDialog(
            self,
            "Open surfaces or volume meshes",
            "",
            "Geometry files (*.stl *.ply *.msh);;STL files (*.stl);;"
            "PLY files (*.ply);;Gmsh meshes (*.msh);;All files (*)",
        )
        dialog.setFileMode(QFileDialog.FileMode.ExistingFiles)
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptOpen)
        _configure_file_dialog(dialog)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        selected_files = dialog.selectedFiles() if accepted else []
        dialog.deleteLater()
        if not accepted:
            return
        if selected_files:
            self.load_surfaces(selected_files, self.import_panel.length_unit)

    def _choose_project(self) -> None:
        """Choose and restore an existing femx-studio project archive."""

        dialog = QFileDialog(
            self,
            "Open projects",
            "",
            f"femx-studio projects (*{PROJECT_EXTENSION});;All files (*)",
        )
        dialog.setFileMode(QFileDialog.FileMode.ExistingFiles)
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptOpen)
        _configure_file_dialog(dialog)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        selected_files = dialog.selectedFiles() if accepted else []
        dialog.deleteLater()
        if accepted:
            for selected_file in selected_files:
                self.open_project(selected_file)

    def _choose_cfd_flow_result(self) -> None:
        """Choose an XDMF trajectory without requiring job metadata."""

        dialog = QFileDialog(
            self,
            "Open CFD result",
            "",
            "XDMF results (*.xdmf *.xmf);;All files (*)",
        )
        dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptOpen)
        _configure_file_dialog(dialog)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        selected_files = dialog.selectedFiles() if accepted else []
        dialog.deleteLater()
        if accepted and selected_files:
            self.open_cfd_flow_result(selected_files[0])

    def _choose_project_save_path(self) -> Path | None:
        """Return a project destination selected with the styled save dialog."""

        initial_path = self.session.project_path
        if initial_path is None:
            base = self.session.source_path
            initial_path = (
                base.with_suffix(PROJECT_EXTENSION)
                if base is not None
                else Path(f"Untitled{PROJECT_EXTENSION}")
            )
        dialog = QFileDialog(
            self,
            "Save project",
            str(initial_path),
            f"femx-studio projects (*{PROJECT_EXTENSION});;All files (*)",
        )
        dialog.setFileMode(QFileDialog.FileMode.AnyFile)
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        _configure_file_dialog(dialog)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        selected_files = dialog.selectedFiles() if accepted else []
        dialog.deleteLater()
        if not accepted or not selected_files:
            return None
        path = Path(selected_files[0]).expanduser()
        return path if path.suffix else path.with_suffix(PROJECT_EXTENSION)

    def _confirm_discard_changes(self, pending_action: str) -> bool:
        """Offer to save a dirty session before replacing or closing it."""

        if not self.session.is_dirty:
            return True
        choice = QMessageBox.warning(
            self,
            "Unsaved project",
            f"Save changes before {pending_action}?",
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )
        if choice == QMessageBox.StandardButton.Save:
            return self.save_project()
        return choice == QMessageBox.StandardButton.Discard

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and hasattr(
            self, "window_title_bar"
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

    def _choose_cfd_job_directory(self) -> None:
        current = Path(self.cfd_panel.job_directory).expanduser()
        initial = current if current.is_dir() else current.parent
        dialog = QFileDialog(
            self,
            "Choose a CFD job directory",
            str(initial),
        )
        dialog.setFileMode(QFileDialog.FileMode.Directory)
        dialog.setOption(QFileDialog.Option.ShowDirsOnly, True)
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptOpen)
        _configure_file_dialog(dialog)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        selected_files = dialog.selectedFiles() if accepted else []
        dialog.deleteLater()
        if selected_files:
            self.cfd_panel.job_edit.setText(selected_files[0])

    def configure_cfd_runtime(self) -> bool:
        """Open the application-wide CFD runtime preference."""

        dialog = _CfdRuntimeDialog(self.cfd_runtime_locator, self)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        dialog.deleteLater()
        self._refresh_cfd_runtime_status()
        return accepted

    def _refresh_cfd_runtime_status(self) -> None:
        try:
            runtime = self.cfd_runtime_locator.resolve()
        except CfdRuntimeError as error:
            self.cfd_panel.set_runtime_status(False, str(error))
            return
        self.cfd_panel.set_runtime_status(
            True,
            f"{runtime.source} · {runtime.cfd_executable.name}",
        )

    def _choose_existing_cfd_job_action(self, directory: Path) -> str:
        """Ask whether to replace a recognized run or cancel."""

        dialog = QMessageBox(self)
        dialog.setWindowTitle("CFD job directory is not empty")
        dialog.setIcon(QMessageBox.Icon.Warning)
        dialog.setText(f"{directory} is not empty.")
        recognized = is_cfd_job_directory(directory)
        dialog.setInformativeText(
            "Replace all contents of this existing CFD run?"
            if recognized
            else "Studio can only replace a recognized femx-studio CFD run."
        )
        replace_button = dialog.addButton(
            "Replace",
            QMessageBox.ButtonRole.DestructiveRole,
        )
        replace_button.setEnabled(recognized)
        cancel_button = dialog.addButton(QMessageBox.StandardButton.Cancel)
        dialog.setDefaultButton(cancel_button)
        dialog.setEscapeButton(cancel_button)
        dialog.exec()
        clicked = dialog.clickedButton()
        dialog.deleteLater()
        if clicked is replace_button and recognized:
            return "replace"
        return "cancel"

    def _prepare_cfd_job_directory(self) -> tuple[Path, bool] | None:
        """Resolve a user-approved target and whether it may be replaced."""

        directory = Path(self.cfd_panel.job_directory).expanduser()
        try:
            nonempty = directory.is_dir() and any(directory.iterdir())
        except OSError as error:
            raise OSError(
                f"CFD job directory cannot be inspected: {directory}"
            ) from error
        if not nonempty:
            return directory, False

        action = self._choose_existing_cfd_job_action(directory)
        if action == "replace":
            return directory, True
        return None

    def run_cfd(self) -> bool:
        """Create a portable job and start femx-cfd asynchronously."""

        surface = self.session.surface
        mesh = self.cfd_panel.mesh_summary
        if surface is None or mesh is None:
            self.cfd_panel.set_error("Generate a current volume mesh before CFD")
            return False
        try:
            try:
                runtime = self.cfd_runtime_locator.resolve()
            except CfdRuntimeError as error:
                self.cfd_panel.set_runtime_status(False, str(error))
                self.cfd_panel.set_error(str(error))
                if not self.configure_cfd_runtime():
                    self._show_status_message("CFD solver was not configured")
                    return False
                runtime = self.cfd_runtime_locator.resolve()
            self.cfd_panel.set_runtime_status(
                True,
                f"{runtime.source} · {runtime.cfd_executable.name}",
            )
            setup = self.cfd_panel.options
            prepared_directory = self._prepare_cfd_job_directory()
            if prepared_directory is None:
                self._show_status_message("CFD run canceled")
                return False
            job_directory, replace_existing = prepared_directory
            files = write_cfd_job(
                job_directory,
                surface,
                mesh,
                setup,
                replace_existing=replace_existing,
            )
            self.cfd_job.command = runtime.command(setup.mpi_processes)
            self.cfd_job_files = files
            self.session.clear_cfd_result()
            self._clear_project_cfd_result()
            self.cfd_panel.set_busy(True)
            self.activity_toggle.setChecked(True)
            self.cfd_item.setExpanded(True)
            self.project_tree.setCurrentItem(self.cfd_run_item)
            self.cfd_job.start(files.case_path, files.result_path)
        except Exception as error:
            self.cfd_panel.set_error(str(error))
            self._show_status_message("Could not start CFD")
            return False
        self._show_status_message(f"Started CFD job at {files.directory}")
        return True

    def _handle_cfd_progress(self, event: object) -> None:
        if not isinstance(event, dict):
            return
        self.cfd_panel.set_progress(event)
        if event.get("type") == "stage" and isinstance(event.get("message"), str):
            self._show_status_message(str(event["message"]))

    def _handle_cfd_message(self, message: str) -> None:
        self.activity_log.appendPlainText(message)

    def _handle_cfd_completed(self, result_path: object) -> None:
        if not isinstance(result_path, (str, Path)):
            self._handle_cfd_failed("CFD returned an invalid result path")
            return
        try:
            result = load_cfd_result(result_path)
        except Exception as error:
            self._handle_cfd_failed(str(error))
            return

        job_directory = (
            self.cfd_job_files.directory
            if self.cfd_job_files is not None
            else result.directory.parent
        )
        self.session.set_cfd_result(
            job_directory,
            result.directory,
            self.cfd_panel.result_view_state,
        )
        self._show_status_message(f"CFD completed: {result.flow_path}")

    def _restore_project_cfd_result(
        self,
        reference: object,
        *,
        visible: bool = True,
    ) -> None:
        """Load a completed external result associated with the active project."""

        if not isinstance(reference, CfdResultReference):
            self._clear_project_cfd_result()
            return
        if (
            reference.flow_path is not None
            and self.cfd_flow_series is not None
            and self.cfd_flow_series.path == reference.flow_path
            and self.cfd_result_item is not None
            and self.cfd_panel.result_view_state == reference.view
        ):
            return
        try:
            if reference.flow_path is not None:
                self._display_cfd_flow(
                    reference.flow_path,
                    reference.view,
                    visible=visible,
                )
            else:
                assert reference.result_directory is not None
                result = load_cfd_result(reference.result_directory)
                self._display_cfd_flow(
                    result.flow_path,
                    reference.view,
                    visible=visible,
                )
        except Exception as error:
            self._show_missing_cfd_result(reference, str(error))

    def _show_missing_cfd_result(
        self,
        reference: CfdResultReference,
        message: str,
    ) -> None:
        self._clear_project_cfd_result()
        resource_path = reference.resource_path
        self.cfd_result_item = QTreeWidgetItem((f"{resource_path.name} (missing)",))
        self._configure_project_item(
            self.cfd_result_item,
            _CFD_PAGE,
            _CFD_WORKSPACE,
        )
        detail = f"Saved CFD result is unavailable: {resource_path} ({message})"
        self.cfd_result_item.setToolTip(0, detail)
        self.cfd_results_item.addChild(self.cfd_result_item)
        self.cfd_results_item.setExpanded(True)
        self.cfd_panel.set_error(detail)
        self._sync_active_workspace_state()
        self._show_status_message(detail)
        self.activity_toggle.setChecked(True)

    def _display_cfd_flow(
        self,
        flow_path: str | Path,
        state: CfdResultViewState,
        *,
        visible: bool = True,
    ) -> None:
        """Display one XDMF trajectory and restore its visualization controls."""

        path = Path(flow_path).expanduser().resolve()
        series = CfdFlowSeries(path)
        selected_index = (
            len(series.times) - 1
            if state.time_step_index is None
            else min(state.time_step_index, len(series.times) - 1)
        )
        flow = series.read_step(selected_index)

        self._clear_project_cfd_result()
        self.cfd_panel.restore_result_view_state(state)
        self.cfd_panel.set_completed(path)
        self.cfd_result_item = QTreeWidgetItem((path.name,))
        self._configure_project_item(
            self.cfd_result_item,
            _CFD_PAGE,
            _CFD_WORKSPACE,
        )
        self.cfd_result_item.setData(
            0,
            _CFD_SECTION_ROLE,
            CfdPanelPage.RESULTS.value,
        )
        self.cfd_result_item.setData(0, _CFD_RESULT_VISIBILITY_ROLE, True)
        self.cfd_result_item.setCheckState(
            0,
            Qt.CheckState.Checked if visible else Qt.CheckState.Unchecked,
        )
        self.cfd_result_item.setToolTip(0, str(path))
        self.cfd_results_item.addChild(self.cfd_result_item)
        self.cfd_item.setExpanded(True)
        self.cfd_results_item.setExpanded(True)
        self.project_tree.setCurrentItem(self.cfd_result_item)
        length_unit = (
            self.session.surface.length_unit
            if self.session.surface is not None
            else "m"
        )
        if visible:
            self._set_active_geometry_layer_visible(False)
        self.vtk_view.set_flow_result(flow, length_unit)
        self.vtk_view.set_flow_component(state.velocity_component)
        self._sync_cfd_automatic_color_range()
        self.vtk_view.set_flow_slice(
            state.slice_visible,
            state.slice_axis,
            state.slice_position,
        )
        self.vtk_view.set_flow_slice_smoothing(state.slice_smoothing)
        self.vtk_view.set_flow_slice_widget_visible(state.slice_widget_visible)
        self.vtk_view.set_flow_slice_context_visible(state.slice_context_visible)
        self.vtk_view.set_flow_color_range(
            state.fixed_color_range,
            state.color_range_minimum,
            state.color_range_maximum,
        )
        self.vtk_view.set_flow_visible(visible)
        self.cfd_flow_series = series
        self.cfd_panel.set_result_times(series.times, selected_index)
        self._sync_active_workspace_state()
        self._show_status_message(f"Loaded CFD result: {path}")

    def open_cfd_flow_result(self, path: str | Path) -> bool:
        """Open a standalone XDMF trajectory and associate it when possible."""

        flow_path = Path(path).expanduser().resolve()
        try:
            self._display_cfd_flow(flow_path, CfdResultViewState())
            if self.session.surface is not None:
                self.session.set_cfd_flow_result(
                    flow_path,
                    self.cfd_panel.result_view_state,
                )
            elif self._active_workspace is not None:
                self._active_workspace.standalone_cfd_result = CfdResultReference(
                    job_directory=None,
                    result_directory=None,
                    view=self.cfd_panel.result_view_state,
                    flow_path=flow_path,
                )
                self.project_root_item.setText(0, flow_path.stem)
                self.project_root_item.setToolTip(0, str(flow_path))
        except Exception as error:
            self._show_status_message("Could not open CFD result")
            QMessageBox.critical(self, "Could not open CFD result", str(error))
            return False
        return True

    def _set_cfd_result_time_step(self, index: int) -> None:
        """Display one saved XDMF time level without resetting the camera."""

        if self.cfd_flow_series is None:
            return
        try:
            flow = self.cfd_flow_series.read_step(index)
            self.vtk_view.update_flow_result(flow)
            self._sync_cfd_automatic_color_range()
            self._sync_cfd_result_view_state()
        except Exception as error:
            self.cfd_panel.stop_result_playback()
            self._handle_cfd_message(
                f"Could not display CFD time step {index + 1}: {error}"
            )

    def _set_cfd_velocity_component(self, component: str) -> None:
        self.vtk_view.set_flow_component(component)
        self._sync_cfd_automatic_color_range()
        self._sync_cfd_result_view_state()

    def _set_cfd_color_range(
        self,
        fixed: bool,
        lower: float,
        upper: float,
    ) -> None:
        self.vtk_view.set_flow_color_range(fixed, lower, upper)
        self._sync_cfd_automatic_color_range()
        self._sync_cfd_result_view_state()

    def _set_cfd_slice(self, enabled: bool, axis: str, position: float) -> None:
        self.vtk_view.set_flow_slice(enabled, axis, position)
        self._sync_cfd_result_view_state()

    def _set_cfd_slice_position(self, position: float) -> None:
        self.vtk_view.set_flow_slice_position(position)
        self._sync_cfd_result_view_state()

    def _sync_cfd_slice_position_from_view(self, position: float) -> None:
        self.cfd_panel.set_slice_position(position)
        self._sync_cfd_result_view_state()

    def _set_cfd_slice_smoothing(self, smooth: bool) -> None:
        self.vtk_view.set_flow_slice_smoothing(smooth)
        self._sync_cfd_result_view_state()

    def _set_cfd_slice_widget_visible(self, visible: bool) -> None:
        self.vtk_view.set_flow_slice_widget_visible(visible)
        self._sync_cfd_result_view_state()

    def _set_cfd_slice_context_visible(self, visible: bool) -> None:
        self.vtk_view.set_flow_slice_context_visible(visible)
        self._sync_cfd_result_view_state()

    def _sync_cfd_result_view_state(self) -> None:
        if self.session.cfd_result is not None:
            self.session.update_cfd_result_view(self.cfd_panel.result_view_state)
        elif (
            self._active_workspace is not None
            and self._active_workspace.standalone_cfd_result is not None
        ):
            reference = self._active_workspace.standalone_cfd_result
            self._active_workspace.standalone_cfd_result = CfdResultReference(
                job_directory=None,
                result_directory=None,
                view=self.cfd_panel.result_view_state,
                flow_path=reference.flow_path,
            )

    def _sync_cfd_automatic_color_range(self) -> None:
        self.cfd_panel.set_automatic_color_range(*self.vtk_view.flow_automatic_range)

    def _handle_cfd_failed(self, message: str) -> None:
        self.cfd_panel.set_error(f"CFD failed: {message}")
        self._show_status_message(f"CFD failed: {message}")
        self.activity_toggle.setChecked(True)

    def _handle_cfd_canceled(self) -> None:
        self.cfd_panel.set_canceled()
        self._show_status_message("CFD run canceled")

    def load_surface(self, path: str, length_unit: str = "m") -> bool:
        """Import a surface into its own workspace without replacing others."""

        if self.vtk_view.cut_active:
            self.vtk_view.cancel_plane_cut()
            self._set_cut_task_active(False)
        workspace: _WorkspaceState | None = None
        previous: _WorkspaceState | None = None
        try:
            workspace, previous = self._workspace_for_new_document()
            self.session.load_surface(path, length_unit)
        except Exception as error:  # GUI boundary: preserve the previous valid session
            if workspace is not None:
                self._remove_failed_workspace(workspace, previous)
            self._show_status_message("Geometry import failed")
            QMessageBox.critical(self, "Could not open geometry", str(error))
            return False
        self._sync_active_workspace_state()
        self._sync_workspace_overlays()
        return True

    def load_surfaces(
        self,
        paths: list[str] | tuple[str, ...],
        length_unit: str = "m",
    ) -> int:
        """Import every selected geometry and return the success count."""

        loaded = 0
        for path in paths:
            if self.load_surface(path, length_unit):
                loaded += 1
        return loaded

    def load_stl(self, path: str, length_unit: str = "m") -> bool:
        """Backward-compatible alias for :meth:`load_surface`."""

        return self.load_surface(path, length_unit)

    def save_project(self, path: str | Path | None = None) -> bool:
        """Save to the active project path, prompting when none exists."""

        target = (
            Path(path).expanduser() if path is not None else self.session.project_path
        )
        if target is None:
            target = self._choose_project_save_path()
        if target is None:
            return False
        if not target.suffix:
            target = target.with_suffix(PROJECT_EXTENSION)
        try:
            self.session.save_project(target)
        except Exception as error:
            self._show_status_message("Project save failed")
            QMessageBox.critical(self, "Could not save project", str(error))
            return False
        return True

    def save_project_as(self) -> bool:
        """Prompt for a new project path and save the active session there."""

        target = self._choose_project_save_path()
        return self.save_project(target) if target is not None else False

    def open_project(self, path: str | Path) -> bool:
        """Restore a project into a new independently selectable workspace."""

        if self.vtk_view.cut_active:
            self.vtk_view.cancel_plane_cut()
            self._set_cut_task_active(False)
        workspace: _WorkspaceState | None = None
        previous: _WorkspaceState | None = None
        try:
            workspace, previous = self._workspace_for_new_document()
            self.session.load_project(path)
        except Exception as error:
            if workspace is not None:
                self._remove_failed_workspace(workspace, previous)
            self._show_status_message("Project open failed")
            QMessageBox.critical(self, "Could not open project", str(error))
            return False
        self._sync_active_workspace_state()
        self._sync_workspace_overlays()
        return True

    def detect_openings(self) -> bool:
        """Detect opening loops and report processing errors in the GUI."""

        try:
            self.session.detect_openings()
        except Exception as error:
            self._show_status_message("Opening detection failed")
            QMessageBox.critical(self, "Could not detect openings", str(error))
            return False
        return True

    def start_plane_cut(self) -> bool:
        """Start an interactive, non-destructive plane-cut preview."""

        try:
            self.vtk_view.start_plane_cut()
        except Exception as error:
            self._show_status_message("Could not start plane cut")
            QMessageBox.critical(self, "Could not start plane cut", str(error))
            return False
        self._set_cut_task_active(True)
        self.undo_cut_action.setEnabled(False)
        self._show_status_message(
            "Position the plane, select intersection contours, then apply the cut"
        )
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

        if not self._confirm_truncate_geometry_history():
            return False
        try:
            origin, normal, keep_positive = self.vtk_view.plane_cut_parameters()
            selected_candidate_points = self.vtk_view.plane_cut_candidate_points()
            self.session.apply_plane_cut(
                origin,
                normal,
                keep_positive=keep_positive,
                selected_candidate_points=selected_candidate_points,
            )
        except Exception as error:
            self._show_status_message("Plane cut failed")
            QMessageBox.critical(self, "Could not apply plane cut", str(error))
            return False
        self._set_cut_task_active(False)
        return True

    def cancel_plane_cut(self) -> None:
        """Discard the current plane-cut preview."""

        self.vtk_view.cancel_plane_cut()
        self._set_cut_task_active(False)
        self.undo_cut_action.setEnabled(self._cut_undo_available)
        self._show_status_message("Plane cut canceled")

    def undo_plane_cut(self) -> bool:
        """Restore the surface from immediately before the last cut."""

        try:
            self.session.undo_plane_cut()
        except Exception as error:
            self._show_status_message("Could not undo plane cut")
            QMessageBox.critical(self, "Could not undo plane cut", str(error))
            return False
        self._set_cut_task_active(False)
        return True

    def cap_openings(self) -> bool:
        """Create labeled caps for all detected openings."""

        if not self._confirm_truncate_geometry_history():
            return False
        try:
            self.session.cap_detected_openings()
        except Exception as error:
            self._show_status_message("Cap creation failed")
            QMessageBox.critical(self, "Could not create caps", str(error))
            return False
        return True

    def update_boundary(self, boundary_id: int, name: str) -> bool:
        """Apply boundary edits while keeping GUI errors recoverable."""

        if not self._confirm_truncate_geometry_history():
            return False
        try:
            self.session.update_boundary(boundary_id, name)
        except Exception as error:
            self._show_status_message("Boundary update failed")
            QMessageBox.critical(self, "Could not update boundary", str(error))
            return False
        return True

    def remesh_surface(
        self,
        target_size: float | None = None,
    ) -> bool:
        """Remesh the complete surface and report recoverable GUI failures."""

        if self.vtk_view.cut_active:
            QMessageBox.warning(
                self,
                "Could not remesh surface",
                "Apply or cancel the active plane cut before remeshing.",
            )
            return False
        if not self._confirm_truncate_geometry_history():
            return False

        self.remesh_panel.set_busy(True)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        QApplication.processEvents()
        try:
            self.session.remesh_surface(target_size)
        except Exception as error:
            self._show_status_message("Surface remeshing failed")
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
            self._show_status_message("Could not undo surface remesh")
            QMessageBox.critical(self, "Could not undo remesh", str(error))
            return False
        return True

    def generate_volume_mesh(
        self, output_path: str, target_size: float | None = None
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
            self._show_status_message("Volume mesh generation failed")
            self.meshing_panel.set_error("Volume mesh generation failed")
            QMessageBox.critical(self, "Could not generate volume mesh", str(error))
            return False
        finally:
            self.meshing_panel.set_busy(False)
        return True

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if self.cfd_job.is_active and self.isVisible():
            choice = QMessageBox.question(
                self,
                "CFD is running",
                "Cancel the active CFD run and close Studio?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if choice != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.cfd_job.stop_and_wait()
        if self.isVisible():
            for workspace in tuple(self._workspaces):
                if not workspace.session.is_dirty:
                    continue
                if workspace is not self._active_workspace:
                    self._activate_workspace(workspace)
                    self.project_tree.setCurrentItem(workspace.root_item)
                if not self._confirm_discard_changes("closing"):
                    event.ignore()
                    return
        self.cfd_job.stop_and_wait()
        super().closeEvent(event)
