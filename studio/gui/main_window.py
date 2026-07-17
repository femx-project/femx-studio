"""Main application window for the surface preprocessing workflow."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QFileInfo, QPointF, QSize, Qt, Signal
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
    QApplication,
    QDialog,
    QFileDialog,
    QFileIconProvider,
    QHBoxLayout,
    QLabel,
    QListView,
    QMainWindow,
    QMenuBar,
    QMessageBox,
    QPlainTextEdit,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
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
    CutPanel,
    ImportPanel,
    MeshDisplayPanel,
    MeshingPanel,
    OpeningsPanel,
    RemeshPanel,
    ValidationPanel,
)
from studio.integration import (
    CfdCommand,
    CfdJob,
    CfdJobFiles,
    load_cfd_result,
    read_final_flow,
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
from studio.model import SurfaceModel
from studio.project import PROJECT_EXTENSION


_PAGE_ROLE = int(Qt.ItemDataRole.UserRole)
_WORKSPACE_ROLE = _PAGE_ROLE + 1
_BOUNDARY_ID_ROLE = _PAGE_ROLE + 2

_GEOMETRY_PAGE = 0
_SURFACE_MESH_PAGE = 1
_BOUNDARIES_PAGE = 2
_VOLUME_MESH_PAGE = 3
_CFD_PAGE = 4
_CUT_PLANE_PAGE = 5

_MODEL_WORKSPACE = 0
_MESH_WORKSPACE = 1
_CFD_WORKSPACE = 2


def _project_icon(kind: str) -> QIcon:
    """Load a project-data category icon from the bundled SVG assets."""

    filenames = {
        "geometry": "geometry.svg",
        "boundaries": "boundary.svg",
        "mesh": "mesh.svg",
    }
    if kind not in filenames:
        raise ValueError(f"unknown project icon kind: {kind}")
    icon_path = Path(__file__).resolve().parents[1] / "assets" / "icons" / filenames[kind]
    return QIcon(str(icon_path))


def _file_dialog_icon(kind: str,
                      color: QColor
        ) -> QIcon:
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

    def __init__(self,
                 color: QColor
        ) -> None:
        super().__init__()
        self._color = QColor(color)

    def icon(self,
             icon_type_or_info
        ) -> QIcon:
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


class MainWindow(QMainWindow):
    """Compose workflow panels and the central VTK surface view."""

    theme_changed = Signal(str)

    def __init__(self,
                 session: StudioSession | None = None,
                 parent: QWidget | None = None,
                 theme: StudioTheme | str = DEFAULT_THEME
        ) -> None:
        super().__init__(parent)
        self.current_theme = coerce_theme(theme)
        self.setObjectName("mainWindow")
        self.setWindowTitle("femx-studio")
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self._set_initial_window_geometry()
        self._build_window_chrome()

        self.session = session or StudioSession(self)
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
        self.vtk_view = VtkSurfaceView()
        self._cut_undo_available = False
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
        self.set_theme(self.current_theme, emit_change=False)
        self._connect_session()
        self._connect_cfd_job()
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
        self.project_pane.setMinimumWidth(118)
        self.project_pane.setMaximumWidth(158)
        project_layout = QVBoxLayout(self.project_pane)
        project_layout.setContentsMargins(4, 5, 4, 4)
        project_layout.setSpacing(3)

        project_title = QLabel("PROJECT")
        project_title.setObjectName("projectPaneTitle")
        self.project_tree = QTreeWidget()
        self.project_tree.setObjectName("projectTree")
        self.project_tree.setHeaderHidden(True)
        self.project_tree.setRootIsDecorated(True)
        self.project_tree.setIndentation(12)
        self.project_tree.setIconSize(QSize(13, 13))
        self.project_tree.setUniformRowHeights(True)
        project_layout.addWidget(project_title)
        project_layout.addWidget(self.project_tree, 1)

        self.properties_pane = QWidget()
        self.properties_pane.setObjectName("propertiesPane")
        self.properties_pane.setMinimumWidth(285)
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
            "Select an item in the project tree\n"
            "to edit its properties."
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
            (("Forward CFD", self.cfd_panel),),
        )
        self.property_sections: dict[int, tuple[PropertySection, ...]] = {}
        for page_index, definitions in enumerate(page_definitions):
            page, sections = self._property_page(definitions)
            self.property_sections[page_index] = sections
            self.properties_stack.addWidget(page)
        cut_page, cut_sections = self._property_page(
            (("Plane Cut", self.cut_panel.editor_widget),)
        )
        self.property_sections[_CUT_PLANE_PAGE] = cut_sections
        self.properties_stack.addWidget(cut_page)

        self.project_root_item = QTreeWidgetItem(("Untitled",))
        root_font = self.project_root_item.font(0)
        root_font.setBold(True)
        self.project_root_item.setFont(0, root_font)
        self._configure_project_item(
            self.project_root_item,
            _GEOMETRY_PAGE,
            _MODEL_WORKSPACE,
        )
        self.project_tree.addTopLevelItem(self.project_root_item)

        self.geometry_item = QTreeWidgetItem(("Geometry",))
        self.geometry_item.setIcon(0, _project_icon("geometry"))
        self._configure_project_item(
            self.geometry_item,
            _GEOMETRY_PAGE,
            _MODEL_WORKSPACE,
        )
        self.project_root_item.addChild(self.geometry_item)
        self.source_surface_item = QTreeWidgetItem(("No surface loaded",))
        self._configure_project_item(
            self.source_surface_item,
            _GEOMETRY_PAGE,
            _MODEL_WORKSPACE,
        )
        self.geometry_item.addChild(self.source_surface_item)

        self.boundaries_item = QTreeWidgetItem(("Boundaries",))
        self.boundaries_item.setIcon(0, _project_icon("boundaries"))
        self._configure_project_item(
            self.boundaries_item,
            _BOUNDARIES_PAGE,
            _MODEL_WORKSPACE,
        )
        self.project_root_item.addChild(self.boundaries_item)
        self.no_boundaries_item = QTreeWidgetItem(("No boundaries",))
        self._configure_project_item(
            self.no_boundaries_item,
            _BOUNDARIES_PAGE,
            _MODEL_WORKSPACE,
        )
        self.boundaries_item.addChild(self.no_boundaries_item)
        self._boundary_tree_items: dict[int, QTreeWidgetItem] = {}

        self.mesh_item = QTreeWidgetItem(("Mesh",))
        self.mesh_item.setIcon(0, _project_icon("mesh"))
        self._configure_project_item(
            self.mesh_item,
            _SURFACE_MESH_PAGE,
            _MESH_WORKSPACE,
        )
        self.project_root_item.addChild(self.mesh_item)
        self.surface_mesh_item = QTreeWidgetItem(("Surface Mesh",))
        self._configure_project_item(
            self.surface_mesh_item,
            _SURFACE_MESH_PAGE,
            _MESH_WORKSPACE,
        )
        self.mesh_item.addChild(self.surface_mesh_item)
        self.volume_mesh_item = QTreeWidgetItem(("Volume Mesh",))
        self._configure_project_item(
            self.volume_mesh_item,
            _VOLUME_MESH_PAGE,
            _MESH_WORKSPACE,
        )
        self.mesh_item.addChild(self.volume_mesh_item)
        self.volume_mesh_output_item: QTreeWidgetItem | None = None

        self.simulation_item = QTreeWidgetItem(("Simulation",))
        self._configure_project_item(
            self.simulation_item,
            _CFD_PAGE,
            _CFD_WORKSPACE,
        )
        self.project_root_item.addChild(self.simulation_item)
        self.cfd_case_item = QTreeWidgetItem(("Forward CFD",))
        self._configure_project_item(
            self.cfd_case_item,
            _CFD_PAGE,
            _CFD_WORKSPACE,
        )
        self.simulation_item.addChild(self.cfd_case_item)
        self.cfd_result_item: QTreeWidgetItem | None = None

        self.project_root_item.setExpanded(True)
        self.geometry_item.setExpanded(False)
        self.boundaries_item.setExpanded(False)
        self.mesh_item.setExpanded(False)
        self.simulation_item.setExpanded(False)

        self.project_tree.currentItemChanged.connect(self._show_property_page)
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
        self.main_splitter.setSizes((132, 778, 290))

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
    def _configure_project_item(item: QTreeWidgetItem,
                                page_index: int,
                                workspace_index: int
        ) -> None:
        """Associate one project object with its contextual property page."""

        item.setData(0, _PAGE_ROLE, page_index)
        item.setData(0, _WORKSPACE_ROLE, workspace_index)

    def _property_page(self,
                       definitions: tuple[tuple[str, QWidget], ...]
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

    def _show_property_page(self,
                            current: QTreeWidgetItem | None,
                            _previous: QTreeWidgetItem | None
        ) -> None:
        """Show the property page represented by the selected project item."""

        if current is None:
            self.properties_page_title.clear()
            self.properties_empty_state.setVisible(True)
            self.properties_stack.setVisible(False)
            if self.boundary_panel.selected_boundary_id is not None:
                self.boundary_panel.select_boundary(None)
            return
        page_index = current.data(0, _PAGE_ROLE)
        if not isinstance(page_index, int):
            return
        self.properties_stack.setCurrentIndex(page_index)
        self.properties_empty_state.setVisible(False)
        self.properties_stack.setVisible(True)
        self.properties_page_title.setText(current.text(0))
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

    def _set_cut_task_active(self,
                             active: bool
        ) -> None:
        """Enter or leave the dedicated Cut Plane property page."""

        self.cut_panel.set_active(active)
        self.project_tree.setEnabled(not active)
        self.workspace_tabs.setEnabled(not active)
        if active:
            self.properties_stack.setCurrentIndex(_CUT_PLANE_PAGE)
            self.properties_page_title.setText("Geometry › Cut Plane")
            return
        self._show_property_page(self.project_tree.currentItem(), None)

    def _sync_project_boundary_selection(self,
                                         boundary_id: object
        ) -> None:
        """Keep table selections represented by the corresponding tree object."""

        if isinstance(boundary_id, int):
            item = self._boundary_tree_items.get(boundary_id)
            if item is not None and self.project_tree.currentItem() is not item:
                self.project_tree.setCurrentItem(item)
            return
        current = self.project_tree.currentItem()
        if (
            current is not None
            and isinstance(current.data(0, _BOUNDARY_ID_ROLE), int)
        ):
            self.project_tree.setCurrentItem(self.boundaries_item)

    def _switch_workspace(self,
                          workspace_index: int
        ) -> None:
        """Open the default project object for the selected workspace."""

        target = {
            _MODEL_WORKSPACE: self.geometry_item,
            _MESH_WORKSPACE: self.surface_mesh_item,
            _CFD_WORKSPACE: self.cfd_case_item,
        }.get(workspace_index)
        if target is not None:
            self.project_tree.setCurrentItem(target)

    def _set_activity_expanded(self,
                               expanded: bool
        ) -> None:
        """Expand or collapse the persistent processing-message drawer."""

        self.activity_toggle.setArrowType(
            Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow
        )
        self.activity_log.setVisible(expanded)

    def _show_status_message(self,
                             message: str
        ) -> None:
        """Show the latest message and retain it in the activity history."""

        self.statusBar().showMessage(message)
        self.activity_summary.setText(message)
        self.activity_log.appendPlainText(message)

    def _update_project_source(self,
                               source_path: str
        ) -> None:
        """Represent the loaded source as a project object."""

        path = Path(source_path)
        self.project_root_item.setText(0, path.stem)
        self.source_surface_item.setText(0, path.name)
        self.source_surface_item.setToolTip(0, str(path))
        if self.volume_mesh_output_item is not None:
            self.volume_mesh_item.removeChild(self.volume_mesh_output_item)
            self.volume_mesh_output_item = None
        self._clear_project_cfd_result()
        self.project_tree.setCurrentItem(self.source_surface_item)
        self._update_document_title()

    def _update_project_path(self,
                             project_path: object
        ) -> None:
        """Use the saved project name as the project hierarchy root."""

        if isinstance(project_path, Path):
            self.project_root_item.setText(0, project_path.stem)
            self.project_root_item.setToolTip(0, str(project_path))
        else:
            self.project_root_item.setToolTip(0, "")
        self._update_document_title()

    def _update_document_title(self,
                               *_args: object
        ) -> None:
        """Show the active document and an asterisk for unsaved changes."""

        document_path = self.session.project_path or self.session.source_path
        if document_path is None:
            self.setWindowTitle("femx-studio")
            return
        marker = "*" if self.session.is_dirty else ""
        self.setWindowTitle(f"{document_path.name}{marker} — femx-studio")

    def _update_project_surface(self,
                                surface: SurfaceModel
        ) -> None:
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
                f"ID {boundary_id} · {boundary.kind.value}",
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

    def _clear_project_cfd_result(self) -> None:
        if self.cfd_result_item is not None:
            self.cfd_case_item.removeChild(self.cfd_result_item)
            self.cfd_result_item = None

    def _update_project_mesh(self,
                             summary: GmshMeshSummary
        ) -> None:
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

    def _build_actions(self) -> None:
        self.open_action = QAction("Open Surface…", self)
        self.open_action.setObjectName("openSurfaceAction")
        self.open_action.setShortcut(QKeySequence.StandardKey.Open)
        self.open_action.triggered.connect(self._choose_surface)

        self.open_project_action = QAction("Open Project…", self)
        self.open_project_action.setObjectName("openProjectAction")
        self.open_project_action.setShortcut(QKeySequence("Ctrl+Shift+O"))
        self.open_project_action.triggered.connect(self._choose_project)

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

        file_menu = self.app_menu_bar.addMenu("File")
        file_menu.addAction(self.open_action)
        file_menu.addAction(self.open_project_action)
        file_menu.addSeparator()
        file_menu.addAction(self.save_project_action)
        file_menu.addAction(self.save_project_as_action)
        file_menu.addSeparator()
        file_menu.addAction(exit_action)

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

        self.import_panel.browse_requested.connect(self._choose_surface)
        self.import_panel.import_requested.connect(self.load_surface)
        self.openings_panel.detect_requested.connect(self.detect_openings)
        self.openings_panel.cap_all_requested.connect(self.cap_openings)
        self.cut_panel.start_requested.connect(self.start_plane_cut)
        self.cut_panel.flip_requested.connect(self.flip_plane_cut_side)
        self.cut_panel.apply_requested.connect(self.apply_plane_cut)
        self.cut_panel.cancel_requested.connect(self.cancel_plane_cut)
        self.remesh_panel.remesh_requested.connect(self.remesh_surface)
        self.remesh_panel.undo_requested.connect(self.undo_surface_remesh)
        self.meshing_panel.browse_requested.connect(self._choose_mesh_output)
        self.meshing_panel.generate_requested.connect(self.generate_volume_mesh)
        self.cfd_panel.browse_requested.connect(self._choose_cfd_job_directory)
        self.cfd_panel.run_requested.connect(self.run_cfd)
        self.cfd_panel.cancel_requested.connect(self.cfd_job.cancel)
        self.mesh_display_panel.edges_visible_changed.connect(
            self.mesh_edges_action.setChecked
        )
        self.mesh_display_panel.edge_width_changed.connect(
            self.vtk_view.set_mesh_edge_width
        )

    def set_theme(self,
                  theme: StudioTheme | str,
                  *,
                  emit_change: bool = True
        ) -> None:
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

    def _set_mesh_edges_visible(self,
                                visible: bool
        ) -> None:
        """Synchronize mesh-edge visibility across the menu and inspector."""

        self.vtk_view.set_mesh_edges_visible(visible)
        self.mesh_display_panel.set_edges_visible(visible)

    def _connect_session(self) -> None:
        self.session.source_changed.connect(self.import_panel.set_source_path)
        self.session.source_changed.connect(self.meshing_panel.set_source_path)
        self.session.source_changed.connect(self.cfd_panel.set_source_path)
        self.session.source_changed.connect(self._update_project_source)
        self.session.project_path_changed.connect(self._update_project_path)
        self.session.dirty_changed.connect(self._update_document_title)
        self.session.surface_changed.connect(self.vtk_view.set_surface)
        self.session.surface_changed.connect(self._update_project_surface)
        self.session.surface_changed.connect(lambda _surface: self.fit_action.setEnabled(True))
        self.session.surface_changed.connect(
            lambda _surface: self.save_project_action.setEnabled(True)
        )
        self.session.surface_changed.connect(
            lambda _surface: self.save_project_as_action.setEnabled(True)
        )
        self.session.surface_changed.connect(self.openings_panel.set_surface_available)
        self.session.surface_changed.connect(self.cut_panel.set_surface_available)
        self.session.surface_changed.connect(self.boundary_panel.set_surface)
        self.session.surface_changed.connect(self.remesh_panel.set_surface)
        self.session.surface_changed.connect(self.meshing_panel.set_surface)
        self.session.surface_changed.connect(self.cfd_panel.set_surface)
        self.session.summary_changed.connect(self.import_panel.set_summary)
        self.session.validation_changed.connect(self.validation_panel.set_report)
        self.session.validation_changed.connect(self.meshing_panel.set_validation)
        self.session.openings_changed.connect(self.openings_panel.set_openings)
        self.session.openings_changed.connect(self.vtk_view.set_openings)
        self.session.boundaries_changed.connect(self.boundary_panel.set_surface)
        self.session.boundaries_changed.connect(self.vtk_view.update_boundary_metadata)
        self.session.boundaries_changed.connect(self._update_project_surface)
        self.session.boundaries_changed.connect(self.cfd_panel.set_surface)
        self.session.cut_undo_available_changed.connect(
            self._set_cut_undo_available
        )
        self.session.remesh_undo_available_changed.connect(
            self.remesh_panel.set_undo_available
        )
        self.session.surface_remeshed.connect(self.remesh_panel.set_result)
        self.session.mesh_generated.connect(self.meshing_panel.set_generated_summary)
        self.session.mesh_generated.connect(self._update_project_mesh)
        self.session.mesh_generated.connect(self.cfd_panel.set_mesh_summary)
        self.boundary_panel.selection_changed.connect(
            self.vtk_view.set_selected_boundary
        )
        self.boundary_panel.selection_changed.connect(
            self._sync_project_boundary_selection
        )
        self.boundary_panel.update_requested.connect(self.update_boundary)
        self.session.status_message.connect(self._show_status_message)

    def _connect_cfd_job(self) -> None:
        self.cfd_job.progress_received.connect(self._handle_cfd_progress)
        self.cfd_job.message_received.connect(self._handle_cfd_message)
        self.cfd_job.completed.connect(self._handle_cfd_completed)
        self.cfd_job.failed.connect(self._handle_cfd_failed)
        self.cfd_job.canceled.connect(self._handle_cfd_canceled)

    def _set_cut_undo_available(self,
                                available: bool
        ) -> None:
        """Track cut history while disabling Undo during an active preview."""

        self._cut_undo_available = available
        self.undo_cut_action.setEnabled(available and not self.vtk_view.cut_active)

    def _choose_surface(self) -> None:
        if not self._confirm_discard_changes("opening another surface"):
            return
        dialog = QFileDialog(
            self,
            "Open surface",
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

    def _choose_project(self) -> None:
        """Choose and restore an existing femx-studio project archive."""

        if not self._confirm_discard_changes("opening another project"):
            return
        dialog = QFileDialog(
            self,
            "Open project",
            "",
            f"femx-studio projects (*{PROJECT_EXTENSION});;All files (*)",
        )
        dialog.setFileMode(QFileDialog.FileMode.ExistingFile)
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptOpen)
        _configure_file_dialog(dialog)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        selected_files = dialog.selectedFiles() if accepted else []
        dialog.deleteLater()
        if accepted and selected_files:
            self.open_project(selected_files[0])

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

    def _confirm_discard_changes(self,
                                 pending_action: str
        ) -> bool:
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

    def changeEvent(self,
                    event: QEvent
        ) -> None:  # noqa: N802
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

    def _choose_cfd_job_directory(self) -> None:
        current = Path(self.cfd_panel.job_directory).expanduser()
        initial = current if current.is_dir() else current.parent
        dialog = QFileDialog(
            self,
            "Choose an empty CFD job directory",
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

    def run_cfd(self) -> bool:
        """Create a portable job and start femx-forward asynchronously."""

        surface = self.session.surface
        mesh = self.cfd_panel.mesh_summary
        if surface is None or mesh is None:
            self.cfd_panel.set_error("Generate a current volume mesh before CFD")
            return False
        try:
            files = write_cfd_job(
                self.cfd_panel.job_directory,
                surface,
                mesh,
                self.cfd_panel.options,
            )
            self.cfd_job.command = CfdCommand.conda(
                self.cfd_panel.conda_environment
            )
            self.cfd_job_files = files
            self._clear_project_cfd_result()
            self.cfd_panel.set_busy(True)
            self.activity_toggle.setChecked(True)
            self.project_tree.setCurrentItem(self.cfd_case_item)
            self.cfd_job.start(files.case_path, files.result_path)
        except Exception as error:
            self.cfd_panel.set_error(str(error))
            self._show_status_message("Could not start CFD")
            return False
        self._show_status_message(f"Started CFD job at {files.directory}")
        return True

    def _handle_cfd_progress(self,
                             event: object
        ) -> None:
        if not isinstance(event, dict):
            return
        self.cfd_panel.set_progress(event)
        if event.get("type") == "stage" and isinstance(event.get("message"), str):
            self._show_status_message(str(event["message"]))

    def _handle_cfd_message(self,
                            message: str
        ) -> None:
        self.activity_log.appendPlainText(message)

    def _handle_cfd_completed(self,
                              result_path: object
        ) -> None:
        if not isinstance(result_path, (str, Path)):
            self._handle_cfd_failed("CFD returned an invalid result path")
            return
        try:
            result = load_cfd_result(result_path)
        except Exception as error:
            self._handle_cfd_failed(str(error))
            return

        self.cfd_panel.set_completed(result.flow_path)
        self.cfd_result_item = QTreeWidgetItem((result.flow_path.name,))
        self._configure_project_item(
            self.cfd_result_item,
            _CFD_PAGE,
            _CFD_WORKSPACE,
        )
        self.cfd_result_item.setToolTip(0, str(result.flow_path))
        self.cfd_case_item.addChild(self.cfd_result_item)
        self.simulation_item.setExpanded(True)
        self.cfd_case_item.setExpanded(True)
        self.project_tree.setCurrentItem(self.cfd_result_item)
        try:
            flow = read_final_flow(result.flow_path)
            length_unit = (
                self.session.surface.length_unit
                if self.session.surface is not None
                else "m"
            )
            self.vtk_view.set_flow_result(flow, length_unit)
        except Exception as error:
            self._handle_cfd_message(f"Could not display CFD result: {error}")
        self._show_status_message(f"CFD completed: {result.flow_path}")

    def _handle_cfd_failed(self,
                           message: str
        ) -> None:
        self.cfd_panel.set_error(f"CFD failed: {message}")
        self._show_status_message(f"CFD failed: {message}")
        self.activity_toggle.setChecked(True)

    def _handle_cfd_canceled(self) -> None:
        self.cfd_panel.set_canceled()
        self._show_status_message("CFD run canceled")

    def load_surface(self,
                     path: str,
                     length_unit: str = "mm"
        ) -> bool:
        """Load a surface and report errors without terminating the GUI."""

        if self.vtk_view.cut_active:
            self.vtk_view.cancel_plane_cut()
            self._set_cut_task_active(False)
        try:
            self.session.load_surface(path, length_unit)
        except Exception as error:  # GUI boundary: preserve the previous valid session
            self._show_status_message("Surface import failed")
            QMessageBox.critical(self, "Could not open surface", str(error))
            return False
        return True

    def load_stl(self,
                 path: str,
                 length_unit: str = "mm"
        ) -> bool:
        """Backward-compatible alias for :meth:`load_surface`."""

        return self.load_surface(path, length_unit)

    def save_project(self,
                     path: str | Path | None = None
        ) -> bool:
        """Save to the active project path, prompting when none exists."""

        target = Path(path).expanduser() if path is not None else self.session.project_path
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

    def open_project(self,
                     path: str | Path
        ) -> bool:
        """Restore a project and report format or I/O errors in the GUI."""

        if self.vtk_view.cut_active:
            self.vtk_view.cancel_plane_cut()
            self._set_cut_task_active(False)
        try:
            self.session.load_project(path)
        except Exception as error:
            self._show_status_message("Project open failed")
            QMessageBox.critical(self, "Could not open project", str(error))
            return False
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
        self._show_status_message("Drag or rotate the plane, then apply the cut")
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

        try:
            self.session.cap_detected_openings()
        except Exception as error:
            self._show_status_message("Cap creation failed")
            QMessageBox.critical(self, "Could not create caps", str(error))
            return False
        return True

    def update_boundary(self,
                        boundary_id: int,
                        name: str,
                        kind: str
        ) -> bool:
        """Apply boundary edits while keeping GUI errors recoverable."""

        try:
            self.session.update_boundary(boundary_id, name, kind)
        except Exception as error:
            self._show_status_message("Boundary update failed")
            QMessageBox.critical(self, "Could not update boundary", str(error))
            return False
        return True

    def remesh_surface(self,
                       target_size: float | None = None
        ) -> bool:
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

    def generate_volume_mesh(self,
                             output_path: str,
                             target_size: float | None = None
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

    def closeEvent(self,
                   event: QCloseEvent
        ) -> None:  # noqa: N802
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
        if self.isVisible() and not self._confirm_discard_changes("closing"):
            event.ignore()
            return
        self.cfd_job.stop_and_wait()
        super().closeEvent(event)
