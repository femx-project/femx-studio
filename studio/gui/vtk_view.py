"""VTK render widget for labeled vascular surfaces."""

from __future__ import annotations

import math
import os
from pathlib import Path

import numpy as np
from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QVBoxLayout, QWidget
from vtkmodules.qt.QVTKRenderWindowInteractor import QVTKRenderWindowInteractor
from vtkmodules.vtkCommonCore import (
    vtkCommand,
    vtkLookupTable,
    vtkObjectFactory,
    vtkPoints,
)
from vtkmodules.vtkCommonDataModel import (
    vtkCellArray,
    vtkDataObject,
    vtkDataSet,
    vtkMultiBlockDataSet,
    vtkPlane,
    vtkPolyData,
)
from vtkmodules.vtkFiltersCore import (
    vtkClipPolyData,
    vtkCutter,
    vtkExtractEdges,
    vtkPolyDataConnectivityFilter,
    vtkProbeFilter,
    vtkThreshold,
    vtkTriangleFilter,
)
from vtkmodules.vtkFiltersSources import vtkPlaneSource
from vtkmodules.vtkInteractionWidgets import (
    vtkImplicitPlaneRepresentation,
    vtkImplicitPlaneWidget2,
    vtkOrientationMarkerWidget,
    vtkScalarBarWidget,
)
from vtkmodules.vtkRenderingAnnotation import vtkAxesActor, vtkScalarBarActor
from vtkmodules.vtkRenderingCore import (
    vtkActor,
    vtkCellPicker,
    vtkCompositeDataDisplayAttributes,
    vtkCompositePolyDataMapper,
    vtkDataSetMapper,
    vtkPolyDataMapper,
    vtkRenderer,
    vtkTextProperty,
)
from vtk.util.numpy_support import (
    numpy_to_vtk,
    numpy_to_vtkIdTypeArray,
    vtk_to_numpy,
)

# Register the OpenGL backend and the standard mouse interaction style.
import vtkmodules.vtkInteractionStyle  # noqa: F401
import vtkmodules.vtkRenderingOpenGL2  # noqa: F401  # register OpenGL backend
from vtkmodules.vtkInteractionStyle import vtkInteractorStyleTrackballCamera

from studio.gui.theme import DEFAULT_THEME, ViewerColors, viewer_colors_for
from studio.model import BoundarySource, GeometryRevision, SurfaceModel
from studio.processing import (
    OpeningLoop,
    PlaneCutCandidate,
    SurfaceCutError,
    cut_surface_with_plane,
    detect_openings,
    plane_cut_candidates,
)


_LENGTH_UNIT_DISPLAY_SCALES = {"mm": 1.0e3, "cm": 1.0e2, "m": 1.0}
_VELOCITY_COMPONENTS = {
    "magnitude": (-1, "Magnitude [m/s]"),
    "x": (0, "X component [m/s]"),
    "y": (1, "Y component [m/s]"),
    "z": (2, "Z component [m/s]"),
}
_SLICE_AXES = {"x": 0, "y": 1, "z": 2}
_FLOW_COLOR_ANCHORS = (
    (0.00, (0.02, 0.04, 0.55)),
    (0.22, (0.00, 0.30, 1.00)),
    (0.42, (0.00, 0.85, 1.00)),
    (0.50, (0.42, 1.00, 0.28)),
    (0.58, (1.00, 0.94, 0.00)),
    (0.80, (1.00, 0.24, 0.00)),
    (1.00, (0.55, 0.00, 0.00)),
)
_SMOOTH_SLICE_LONGEST_RESOLUTION = 256


def _cross(
    first: tuple[float, float, float],
    second: tuple[float, float, float],
) -> tuple[float, float, float]:
    return (
        first[1] * second[2] - first[2] * second[1],
        first[2] * second[0] - first[0] * second[2],
        first[0] * second[1] - first[1] * second[0],
    )


def _normalized(
    vector: tuple[float, float, float],
) -> tuple[float, float, float]:
    length = math.sqrt(sum(value * value for value in vector))
    if length <= 0.0:
        raise ValueError("slice plane direction must be nonzero")
    return tuple(value / length for value in vector)


def _bounds_corners(
    bounds: tuple[float, float, float, float, float, float],
) -> tuple[tuple[float, float, float], ...]:
    return tuple(
        (
            bounds[x_index],
            bounds[y_index],
            bounds[z_index],
        )
        for x_index in (0, 1)
        for y_index in (2, 3)
        for z_index in (4, 5)
    )


def _times_new_roman_font_file() -> Path | None:
    candidates: list[Path] = []
    windows_directory = os.environ.get("WINDIR")
    if windows_directory:
        candidates.append(Path(windows_directory) / "Fonts" / "times.ttf")
    candidates.extend(
        (
            Path("/mnt/c/Windows/Fonts/times.ttf"),
            Path("/usr/share/fonts/truetype/msttcorefonts/Times_New_Roman.ttf"),
            Path("/usr/share/fonts/truetype/msttcorefonts/times.ttf"),
            Path("/Library/Fonts/Times New Roman.ttf"),
        )
    )
    return next((path for path in candidates if path.is_file()), None)


def _use_times_new_roman(text_property: vtkTextProperty) -> None:
    font_file = _times_new_roman_font_file()
    if font_file is None:
        text_property.SetFontFamilyToTimes()
        return
    text_property.SetFontFile(str(font_file))
    text_property.SetFontFamily(vtkTextProperty.GetFontFamilyFromString("File"))


def _flow_color(position: float) -> tuple[float, float, float]:
    for (lower_position, lower), (upper_position, upper) in zip(
        _FLOW_COLOR_ANCHORS,
        _FLOW_COLOR_ANCHORS[1:],
    ):
        if position <= upper_position:
            weight = (position - lower_position) / (upper_position - lower_position)
            return tuple(
                lower[index] + weight * (upper[index] - lower[index])
                for index in range(3)
            )
    return _FLOW_COLOR_ANCHORS[-1][1]


def _build_flow_lookup_table(table: vtkLookupTable) -> None:
    count = table.GetNumberOfTableValues()
    for index in range(count):
        color = _flow_color(index / (count - 1))
        table.SetTableValue(index, *color, 1.0)


# vtkImplicitPlaneRepresentation internally creates vtkCutter instances. The
# Viskores override bundled with the current conda VTK supports only float32
# output points and warns on every interaction when a surface uses float64.
# Use the standard VTK cutter from the outset instead of repeatedly falling
# back after a failed accelerated attempt.
vtkObjectFactory.SetAllEnableFlags(0, "vtkCutter", "vtkmSlice")
# The accelerated threshold has the same initialization limitation in this
# environment and can terminate the process while masking invalid probe cells.
vtkObjectFactory.SetAllEnableFlags(0, "vtkThreshold", "vtkmThreshold")


class _VisibleCursorQVTKRenderWindowInteractor(QVTKRenderWindowInteractor):
    """Keep a visible cursor when VTK is embedded through XWayland."""

    def HideCursor(self) -> None:  # noqa: N802
        self.setCursor(Qt.CursorShape.ArrowCursor)

    def ShowCursor(self) -> None:  # noqa: N802
        self.setCursor(Qt.CursorShape.ArrowCursor)

    def enterEvent(self, event) -> None:  # noqa: N802, ANN001
        super().enterEvent(event)
        QTimer.singleShot(0, self.ShowCursor)


class VtkSurfaceView(QWidget):
    """Display a surface using the color assigned to each boundary."""

    flow_slice_position_changed = Signal(float)
    cut_candidates_changed = Signal(int, int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("vtkSurfaceView")
        self._shutdown_complete = False

        self.vtk_widget = _VisibleCursorQVTKRenderWindowInteractor(self)
        self.vtk_widget.setCursor(Qt.CursorShape.ArrowCursor)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.vtk_widget)

        self.renderer = vtkRenderer()
        self.renderer.SetBackground(0.06, 0.08, 0.12)
        self.renderer.SetBackground2(0.12, 0.17, 0.23)
        self.renderer.GradientBackgroundOn()
        self.vtk_widget.GetRenderWindow().AddRenderer(self.renderer)

        self.mapper = vtkCompositePolyDataMapper()
        self.mapper.ScalarVisibilityOff()

        self.actor = vtkActor()
        self.actor.SetMapper(self.mapper)
        self.actor.GetProperty().SetInterpolationToFlat()
        self.actor.GetProperty().SetOpacity(1.0)
        self.actor.GetProperty().SetEdgeColor(0.0, 0.0, 0.0)
        self.actor.GetProperty().SetEdgeOpacity(0.6)
        self.actor.GetProperty().SetLineWidth(1.0)
        self.actor.GetProperty().EdgeVisibilityOff()
        self.actor.ForceOpaqueOn()
        self.actor.SetVisibility(False)
        self.renderer.AddActor(self.actor)

        self.flow_mapper = vtkDataSetMapper()
        self.flow_mapper.SetScalarModeToUsePointFieldData()
        self.flow_mapper.SelectColorArray("velocity")
        self.flow_mapper.SetColorModeToMapScalars()
        self.flow_mapper.ScalarVisibilityOn()
        self.flow_lookup_table = vtkLookupTable()
        self.flow_lookup_table.SetNumberOfTableValues(256)
        self.flow_lookup_table.Build()
        _build_flow_lookup_table(self.flow_lookup_table)
        self.flow_mapper.SetLookupTable(self.flow_lookup_table)
        self.flow_mapper.UseLookupTableScalarRangeOn()

        self.flow_slice_plane = vtkPlane()
        self.flow_slice_cutter = vtkCutter()
        self.flow_slice_cutter.SetCutFunction(self.flow_slice_plane)
        self.flow_slice_grid = vtkPlaneSource()
        self.flow_slice_probe = vtkProbeFilter()
        self.flow_slice_probe.SetInputConnection(self.flow_slice_grid.GetOutputPort())
        self.flow_slice_probe.SetValidPointMaskArrayName("vtkValidPointMask")
        self.flow_slice_valid_cells = vtkThreshold()
        self.flow_slice_valid_cells.SetInputConnection(
            self.flow_slice_probe.GetOutputPort()
        )
        self.flow_slice_valid_cells.SetInputArrayToProcess(
            0,
            0,
            0,
            vtkDataObject.FIELD_ASSOCIATION_POINTS,
            "vtkValidPointMask",
        )
        self.flow_slice_valid_cells.SetUpperThreshold(0.5)
        self.flow_slice_valid_cells.SetThresholdFunction(vtkThreshold.THRESHOLD_UPPER)
        self.flow_slice_valid_cells.SetAllScalars(True)

        self.flow_context_mapper = vtkDataSetMapper()
        self.flow_context_mapper.ScalarVisibilityOff()
        self.flow_context_actor = vtkActor()
        self.flow_context_actor.SetMapper(self.flow_context_mapper)
        self.flow_context_actor.GetProperty().SetColor(0.78, 0.82, 0.88)
        self.flow_context_actor.GetProperty().SetOpacity(0.13)
        self.flow_context_actor.ForceTranslucentOn()
        self.flow_context_actor.PickableOff()
        self.flow_context_actor.SetVisibility(False)
        self.renderer.AddActor(self.flow_context_actor)

        self.flow_actor = vtkActor()
        self.flow_actor.SetMapper(self.flow_mapper)
        self.flow_actor.SetVisibility(False)
        self.renderer.AddActor(self.flow_actor)

        self.flow_scalar_bar = vtkScalarBarActor()
        self.flow_scalar_bar.SetLookupTable(self.flow_lookup_table)
        self.flow_scalar_bar.SetOrientationToVertical()
        self.flow_scalar_bar.SetTextPositionToSucceedScalarBar()
        self.flow_scalar_bar.SetTitle("Magnitude [m/s]")
        self.flow_scalar_bar.SetNumberOfLabels(5)
        self.flow_scalar_bar.SetLabelFormat("%.3g")
        self.flow_scalar_bar.SetVerticalTitleSeparation(6)
        self.flow_scalar_bar.SetTextPad(2)
        for text_property in (
            self.flow_scalar_bar.GetTitleTextProperty(),
            self.flow_scalar_bar.GetLabelTextProperty(),
        ):
            _use_times_new_roman(text_property)
            text_property.SetOrientation(0.0)
            text_property.BoldOff()
            text_property.ItalicOff()
            text_property.ShadowOff()
        self.flow_scalar_bar.SetVisibility(False)

        self.openings_mapper = vtkPolyDataMapper()
        self.openings_actor = vtkActor()
        self.openings_actor.SetMapper(self.openings_mapper)
        self.openings_actor.GetProperty().SetColor(0.34, 0.66, 0.90)
        self.openings_actor.GetProperty().SetLineWidth(4.0)
        self.openings_actor.SetVisibility(False)
        self.renderer.AddActor(self.openings_actor)

        self.selection_mapper = vtkPolyDataMapper()
        self.selection_edges = vtkExtractEdges()
        self.selection_mapper.SetInputConnection(self.selection_edges.GetOutputPort())
        # The selected edges occupy the exact same coordinates as the surface.
        # Pull line fragments toward the camera to prevent angle-dependent
        # z-fighting from hiding shared triangle diagonals.
        self.selection_mapper.SetResolveCoincidentTopologyToPolygonOffset()
        self.selection_mapper.SetRelativeCoincidentTopologyLineOffsetParameters(
            -1.0,
            -1.0,
        )
        self.selection_actor = vtkActor()
        self.selection_actor.SetMapper(self.selection_mapper)
        self.selection_actor.GetProperty().SetColor(0.84, 0.61, 0.29)
        self.selection_actor.GetProperty().SetLineWidth(1.5)
        self.selection_actor.GetProperty().RenderLinesAsTubesOn()
        self.selection_actor.GetProperty().LightingOff()
        self.selection_actor.GetProperty().SetOpacity(1.0)
        self.selection_actor.ForceOpaqueOn()
        self.selection_actor.SetVisibility(False)
        self.renderer.AddActor(self.selection_actor)

        self.surface: SurfaceModel | None = None
        self.geometry_history: tuple[GeometryRevision, ...] = ()
        self.active_geometry_revision_id: str | None = None
        self.visible_geometry_revision_ids: set[str] = set()
        self.geometry_comparison_mappers: dict[str, vtkCompositePolyDataMapper] = {}
        self.geometry_comparison_actors: dict[str, vtkActor] = {}
        self.geometry_comparison_opening_mappers: dict[str, vtkPolyDataMapper] = {}
        self.geometry_comparison_opening_actors: dict[str, vtkActor] = {}
        self.workspace_overlay_mappers: dict[str, vtkCompositePolyDataMapper] = {}
        self.workspace_overlay_actors: dict[str, vtkActor] = {}
        self.surface_opacity = 1.0
        self.flow_data: vtkDataSet | None = None
        self.flow_visible = False
        self.flow_display_scale = 1.0
        self.flow_component = "magnitude"
        self.flow_automatic_range = (0.0, 1.0)
        self.flow_range_fixed = False
        self.flow_fixed_range = (0.0, 1.0)
        self.flow_slice_enabled = False
        self.flow_slice_context_visible = True
        self.flow_slice_smooth = True
        self.flow_slice_widget_visible = True
        self.flow_slice_axis = "x"
        self.flow_slice_position = 0.5
        self.display_poly_data: vtkPolyData | None = None
        self.openings: tuple[OpeningLoop, ...] = ()
        self.openings_poly_data: vtkPolyData | None = None
        self.selected_boundary_id: int | None = None
        self.selection_poly_data: vtkPolyData | None = None
        self.interactor = self.vtk_widget.GetRenderWindow().GetInteractor()
        self.interaction_style = vtkInteractorStyleTrackballCamera()
        self.interactor.SetInteractorStyle(self.interaction_style)
        self._interactor_initialized = False
        self.cut_candidate_picker = vtkCellPicker()
        self.cut_candidate_picker.SetTolerance(0.01)
        self.cut_candidate_picker.PickFromListOn()
        self.cut_candidates: tuple[PlaneCutCandidate, ...] = ()
        self.selected_cut_candidate_ids: set[int] = set()
        self._hovered_cut_candidate_id: int | None = None
        self.cut_candidate_mappers: dict[int, vtkPolyDataMapper] = {}
        self.cut_candidate_actors: dict[int, vtkActor] = {}
        self._cut_candidate_color = (0.34, 0.66, 0.90)
        self._cut_candidate_selected_color = (0.72, 0.95, 0.29)
        self._cut_candidate_hover_color = (1.0, 0.45, 0.08)
        self._cut_candidate_selected_hover_color = (1.0, 0.90, 0.10)

        self.orientation_axes = vtkAxesActor()
        self.orientation_axes.SetXAxisLabelText("X")
        self.orientation_axes.SetYAxisLabelText("Y")
        self.orientation_axes.SetZAxisLabelText("Z")
        self.orientation_axes.SetTotalLength(1.0, 1.0, 1.0)
        self.orientation_axes.SetNormalizedShaftLength(0.72, 0.72, 0.72)
        self.orientation_axes.SetNormalizedTipLength(0.28, 0.28, 0.28)
        self.orientation_axes.SetShaftTypeToCylinder()
        self.orientation_widget = vtkOrientationMarkerWidget()
        self.orientation_widget.SetOrientationMarker(self.orientation_axes)
        self.orientation_widget.SetInteractor(self.interactor)
        self.orientation_widget.SetViewport(0.015, 0.015, 0.15, 0.15)

        self.flow_slice_representation = vtkImplicitPlaneRepresentation()
        self.flow_slice_representation.SetPlaceFactor(1.0)
        self.flow_slice_representation.DrawOutlineOn()
        self.flow_slice_representation.DrawPlaneOn()
        self.flow_slice_representation.OutlineTranslationOn()
        self.flow_slice_representation.GetPlaneProperty().SetOpacity(0.16)
        self.flow_slice_widget = vtkImplicitPlaneWidget2()
        self.flow_slice_widget.SetInteractor(self.interactor)
        self.flow_slice_widget.SetDefaultRenderer(self.renderer)
        self.flow_slice_widget.SetRepresentation(self.flow_slice_representation)
        self.flow_slice_widget.AddObserver(
            vtkCommand.InteractionEvent,
            self._move_flow_slice_plane,
        )

        self.flow_scalar_bar_widget = vtkScalarBarWidget()
        self.flow_scalar_bar_widget.SetInteractor(self.interactor)
        self.flow_scalar_bar_widget.SetDefaultRenderer(self.renderer)
        self.flow_scalar_bar_widget.SetScalarBarActor(self.flow_scalar_bar)
        self.flow_scalar_bar_widget.RepositionableOn()
        self.flow_scalar_bar_widget.ResizableOn()
        scalar_bar_representation = (
            self.flow_scalar_bar_widget.GetScalarBarRepresentation()
        )
        scalar_bar_representation.SetOrientation(1)
        scalar_bar_representation.SetPosition(0.88, 0.33)
        scalar_bar_representation.SetPosition2(0.10, 0.34)
        scalar_bar_representation.SetShowBorderToActive()

        self.cut_plane = vtkPlane()
        self.cut_clipper = vtkClipPolyData()
        self.cut_clipper.SetClipFunction(self.cut_plane)
        self.cut_triangles = vtkTriangleFilter()
        self.cut_triangles.SetInputConnection(self.cut_clipper.GetOutputPort())
        self.cut_triangles.PassVertsOff()
        self.cut_triangles.PassLinesOff()
        self.cut_connectivity = vtkPolyDataConnectivityFilter()
        self.cut_connectivity.SetInputConnection(self.cut_triangles.GetOutputPort())
        self.cut_connectivity.SetExtractionModeToLargestRegion()
        self.cut_connectivity.ColorRegionsOff()
        self.cut_representation = vtkImplicitPlaneRepresentation()
        self.cut_representation.SetPlaceFactor(1.05)
        self.cut_representation.DrawPlaneOn()
        self.cut_representation.GetPlaneProperty().SetColor(0.72, 0.95, 0.29)
        self.cut_representation.GetPlaneProperty().SetOpacity(0.18)
        self.cut_widget = vtkImplicitPlaneWidget2()
        self.cut_widget.SetInteractor(self.interactor)
        self.cut_widget.SetDefaultRenderer(self.renderer)
        self.cut_widget.SetRepresentation(self.cut_representation)
        self.cut_widget.AddObserver(
            vtkCommand.InteractionEvent,
            self._move_cut_plane,
        )
        self.cut_widget.AddObserver(
            vtkCommand.EndInteractionEvent,
            self._finish_moving_cut_plane,
        )
        self.interactor.AddObserver(
            vtkCommand.LeftButtonPressEvent,
            self._pick_cut_candidate,
            1.0,
        )
        self.interactor.AddObserver(
            vtkCommand.MouseMoveEvent,
            self._hover_cut_candidate,
            1.0,
        )
        self.interactor.AddObserver(
            vtkCommand.LeaveEvent,
            self._leave_cut_candidates,
            1.0,
        )
        self.cut_active = False
        self.cut_keep_positive = True
        self.set_theme_colors(viewer_colors_for(DEFAULT_THEME))

    def set_theme_colors(self, colors: ViewerColors) -> None:
        """Apply coordinated colors while preserving the gradient viewer."""

        self.renderer.SetBackground(*colors.background)
        self.renderer.SetBackground2(*colors.background_top)
        self.renderer.GradientBackgroundOn()
        self.actor.GetProperty().SetEdgeColor(*colors.edge)
        dark_background = sum(colors.background) < 1.5
        for actor in self.geometry_comparison_actors.values():
            actor.GetProperty().SetEdgeColor(*colors.edge)
        for actor in self.workspace_overlay_actors.values():
            actor.GetProperty().SetEdgeColor(*colors.edge)
        for actor in self.geometry_comparison_opening_actors.values():
            actor.GetProperty().SetColor(*colors.openings)
        self.openings_actor.GetProperty().SetColor(*colors.openings)
        self.selection_actor.GetProperty().SetColor(*colors.selection)
        self.cut_representation.GetPlaneProperty().SetColor(*colors.cut_plane)
        self._cut_candidate_color = tuple(
            0.45 * colors.openings[index] + 0.55 * colors.background_top[index]
            for index in range(3)
        )
        self._cut_candidate_selected_color = colors.cut_plane
        self._update_cut_candidate_appearance()
        self.flow_slice_representation.GetPlaneProperty().SetColor(*colors.cut_plane)
        self.flow_slice_representation.GetOutlineProperty().SetColor(*colors.cut_plane)
        self.flow_slice_representation.GetNormalProperty().SetColor(*colors.cut_plane)
        label_color = (0.95, 0.95, 0.95) if dark_background else (0.08, 0.08, 0.08)
        context_color = (0.78, 0.82, 0.88) if dark_background else (0.22, 0.25, 0.29)
        self.flow_context_actor.GetProperty().SetColor(*context_color)
        self.flow_scalar_bar.GetTitleTextProperty().SetColor(*label_color)
        self.flow_scalar_bar.GetLabelTextProperty().SetColor(*label_color)
        for caption in (
            self.orientation_axes.GetXAxisCaptionActor2D(),
            self.orientation_axes.GetYAxisCaptionActor2D(),
            self.orientation_axes.GetZAxisCaptionActor2D(),
        ):
            caption.GetCaptionTextProperty().SetColor(*label_color)
        self._render_if_visible()

    def set_surface(self, surface: SurfaceModel) -> None:
        """Show a surface with direct RGB colors stored per triangle."""

        if self.cut_active:
            self.cancel_plane_cut()
        self._set_colored_surface(surface)
        self.flow_data = None
        self.flow_visible = False
        self.flow_slice_widget.Off()
        self.flow_scalar_bar_widget.Off()
        self.flow_context_actor.SetVisibility(False)
        self.flow_actor.SetVisibility(False)
        self.flow_scalar_bar.SetVisibility(False)
        self.actor.GetProperty().SetRepresentationToSurface()
        self.actor.GetProperty().SetOpacity(self.surface_opacity)
        self.actor.GetProperty().LightingOn()
        self._set_actor_opacity(self.actor, self.surface_opacity)
        self.actor.SetVisibility(
            not self.geometry_history
            or self.active_geometry_revision_id in self.visible_geometry_revision_ids
        )
        self.set_selected_boundary(None, render=False)
        self.set_openings((), render=False)
        self.fit_to_view()

    def clear(self) -> None:
        """Remove Geometry and CFD data from the viewer."""

        if self.cut_active:
            self.cancel_plane_cut()
        self.set_workspace_overlays({})
        self.set_geometry_history((), "", set())
        self.surface = None
        self.display_poly_data = None
        self.mapper.SetCompositeDataDisplayAttributes(None)
        self.mapper.SetInputData(vtkPolyData())
        self.actor.SetVisibility(False)
        self.set_openings((), render=False)
        self.set_selected_boundary(None, render=False)
        self.flow_data = None
        self.flow_visible = False
        self.flow_slice_widget.Off()
        self.flow_scalar_bar_widget.Off()
        self.flow_context_actor.SetVisibility(False)
        self.flow_actor.SetVisibility(False)
        self.flow_scalar_bar.SetVisibility(False)
        self._render_if_visible()

    def set_flow_result(self, flow: vtkDataSet, display_length_unit: str) -> None:
        """Show a CFD state colored by velocity magnitude."""

        self._validate_flow_result(flow)
        try:
            display_scale = _LENGTH_UNIT_DISPLAY_SCALES[display_length_unit]
        except KeyError as error:
            raise ValueError(
                f"unsupported display length unit: {display_length_unit}"
            ) from error

        self.flow_data = flow
        self.flow_visible = True
        self.flow_display_scale = display_scale
        self.flow_slice_cutter.SetInputData(flow)
        self.flow_slice_probe.SetSourceData(flow)
        self.flow_context_mapper.SetInputData(flow)
        self._place_flow_slice_widget()
        self._update_flow_component()
        self._update_flow_slice()
        self.flow_actor.SetScale(display_scale)
        self.flow_context_actor.SetScale(display_scale)
        self._sync_flow_visibility()
        self.actor.SetVisibility(
            not self.geometry_history
            or self.active_geometry_revision_id in self.visible_geometry_revision_ids
        )
        self.openings_actor.SetVisibility(False)
        self.selection_actor.SetVisibility(False)
        self.fit_to_view()

    def set_flow_visible(self, visible: bool) -> None:
        """Show or hide the loaded CFD result without unloading its data."""

        self.flow_visible = bool(visible)
        self._sync_flow_visibility()
        self._render_if_visible()

    def _sync_flow_visibility(self) -> None:
        visible = self.flow_data is not None and self.flow_visible
        self.flow_actor.SetVisibility(visible)
        self.flow_scalar_bar.SetVisibility(visible)
        if visible:
            self.flow_scalar_bar_widget.On()
            self.actor.GetProperty().SetRepresentationToWireframe()
            self.actor.GetProperty().SetOpacity(0.24 * self.surface_opacity)
            self.actor.GetProperty().LightingOff()
            self.actor.ForceOpaqueOff()
            self.actor.ForceTranslucentOn()
        else:
            self.flow_scalar_bar_widget.Off()
            self.actor.GetProperty().SetRepresentationToSurface()
            self.actor.GetProperty().SetOpacity(self.surface_opacity)
            self.actor.GetProperty().LightingOn()
            self._set_actor_opacity(self.actor, self.surface_opacity)
        self.flow_context_actor.SetVisibility(
            visible and self.flow_slice_enabled and self.flow_slice_context_visible
        )
        if visible and self.flow_slice_enabled and self.flow_slice_widget_visible:
            self.flow_slice_widget.On()
        else:
            self.flow_slice_widget.Off()

    def set_geometry_history(
        self,
        revisions: tuple[GeometryRevision, ...],
        active_revision_id: str,
        visible_revision_ids: set[str],
    ) -> None:
        """Display inactive revisions as normally shaded surface layers."""

        previous_active_revision_id = self.active_geometry_revision_id
        for actor in self.geometry_comparison_actors.values():
            self.renderer.RemoveActor(actor)
        for actor in self.geometry_comparison_opening_actors.values():
            self.renderer.RemoveActor(actor)
        self.geometry_comparison_mappers = {}
        self.geometry_comparison_actors = {}
        self.geometry_comparison_opening_mappers = {}
        self.geometry_comparison_opening_actors = {}
        self.geometry_history = tuple(revisions)
        self.active_geometry_revision_id = active_revision_id
        valid_ids = {revision.revision_id for revision in revisions}
        self.visible_geometry_revision_ids = set(visible_revision_ids) & valid_ids

        for revision in revisions:
            if revision.revision_id == active_revision_id:
                continue
            mapper = vtkCompositePolyDataMapper()
            actor = vtkActor()
            actor.SetMapper(mapper)
            self._configure_surface_coloring(
                mapper,
                actor,
                revision.surface,
                self._display_poly_data(revision.surface),
            )
            active_property = self.actor.GetProperty()
            actor.GetProperty().SetInterpolationToFlat()
            actor.GetProperty().SetOpacity(self.surface_opacity)
            actor.GetProperty().SetEdgeColor(*active_property.GetEdgeColor())
            actor.GetProperty().SetEdgeOpacity(active_property.GetEdgeOpacity())
            actor.GetProperty().SetLineWidth(active_property.GetLineWidth())
            actor.GetProperty().SetEdgeVisibility(active_property.GetEdgeVisibility())
            actor.GetProperty().LightingOn()
            self._set_actor_opacity(actor, self.surface_opacity)
            actor.PickableOff()
            actor.SetVisibility(
                revision.revision_id in self.visible_geometry_revision_ids
            )
            self.renderer.AddActor(actor)
            self.geometry_comparison_mappers[revision.revision_id] = mapper
            self.geometry_comparison_actors[revision.revision_id] = actor

            if revision.opening_sources:
                openings = detect_openings(revision.surface)
                opening_mapper = vtkPolyDataMapper()
                opening_mapper.SetInputData(
                    self._opening_overlay(revision.surface, openings)
                )
                opening_actor = vtkActor()
                opening_actor.SetMapper(opening_mapper)
                opening_actor.GetProperty().SetColor(
                    *self.openings_actor.GetProperty().GetColor()
                )
                opening_actor.GetProperty().SetLineWidth(
                    self.openings_actor.GetProperty().GetLineWidth()
                )
                opening_actor.PickableOff()
                opening_actor.SetVisibility(
                    revision.revision_id in self.visible_geometry_revision_ids
                )
                self.renderer.AddActor(opening_actor)
                self.geometry_comparison_opening_mappers[revision.revision_id] = (
                    opening_mapper
                )
                self.geometry_comparison_opening_actors[revision.revision_id] = (
                    opening_actor
                )

        self.actor.SetVisibility(
            self.surface is not None
            and active_revision_id in self.visible_geometry_revision_ids
        )
        if previous_active_revision_id != active_revision_id:
            self.openings_actor.SetVisibility(False)
            self.selection_actor.SetVisibility(False)
        else:
            self._sync_active_overlay_visibility()
        self._render_if_visible()

    def set_geometry_revision_visible(
        self,
        revision_id: str,
        visible: bool,
    ) -> None:
        """Show or hide one active or comparison Geometry revision."""

        if visible:
            self.visible_geometry_revision_ids.add(revision_id)
        else:
            self.visible_geometry_revision_ids.discard(revision_id)
        if revision_id == self.active_geometry_revision_id:
            self.actor.SetVisibility(bool(visible) and self.surface is not None)
            self._sync_active_overlay_visibility()
        else:
            actor = self.geometry_comparison_actors.get(revision_id)
            if actor is not None:
                actor.SetVisibility(bool(visible))
            opening_actor = self.geometry_comparison_opening_actors.get(revision_id)
            if opening_actor is not None:
                opening_actor.SetVisibility(bool(visible))
        self._render_if_visible()

    def update_flow_result(self, flow: vtkDataSet) -> None:
        """Replace the displayed time level without resetting view controls."""

        self._validate_flow_result(flow)
        if self.flow_data is None:
            raise RuntimeError("load an initial CFD flow before updating its time")
        self.flow_data = flow
        self.flow_slice_cutter.SetInputData(flow)
        self.flow_slice_probe.SetSourceData(flow)
        self.flow_context_mapper.SetInputData(flow)
        if self.flow_slice_enabled:
            self._move_flow_slice_plane()
            self.flow_context_actor.SetVisibility(
                self.flow_visible and self.flow_slice_context_visible
            )
        else:
            self.flow_mapper.SetInputData(flow)
            self.flow_context_actor.SetVisibility(False)
        self._update_flow_component()
        self._render_if_visible()

    @staticmethod
    def _validate_flow_result(flow: vtkDataSet) -> None:
        if not isinstance(flow, vtkDataSet) or flow.GetNumberOfPoints() == 0:
            raise ValueError("CFD flow must be a nonempty VTK data set")
        velocity = flow.GetPointData().GetArray("velocity")
        if velocity is None or velocity.GetNumberOfComponents() < 3:
            raise ValueError("CFD flow is missing the nodal velocity field")

    def set_flow_component(self, component: str) -> None:
        """Color a CFD result by velocity magnitude or one signed component."""

        normalized = component.strip().lower()
        if normalized not in _VELOCITY_COMPONENTS:
            raise ValueError("velocity component must be one of: magnitude, x, y, z")
        self.flow_component = normalized
        if self.flow_data is not None:
            self._update_flow_component()
            self._render_if_visible()

    def set_flow_color_range(
        self,
        fixed: bool,
        lower: float,
        upper: float,
    ) -> None:
        """Use a fixed scalar range or return to the current automatic range."""

        if not math.isfinite(lower) or not math.isfinite(upper) or lower >= upper:
            raise ValueError("color range minimum must be less than its maximum")
        self.flow_range_fixed = bool(fixed)
        if self.flow_range_fixed:
            self.flow_fixed_range = (float(lower), float(upper))
        if self.flow_data is not None:
            self._update_flow_component()
            self._render_if_visible()

    def set_flow_slice(self, enabled: bool, axis: str, position: float) -> None:
        """Show the exterior or initialize a freely movable planar section."""

        normalized_axis = axis.strip().lower()
        if normalized_axis not in _SLICE_AXES:
            raise ValueError("slice axis must be one of: x, y, z")
        if not math.isfinite(position) or not 0.0 <= position <= 1.0:
            raise ValueError("slice position must be between 0 and 1")
        self.flow_slice_enabled = bool(enabled)
        self.flow_slice_axis = normalized_axis
        self.flow_slice_position = float(position)
        if self.flow_data is not None:
            self._update_flow_slice()
            self._render_if_visible()

    def set_flow_slice_widget_visible(self, visible: bool) -> None:
        """Show or hide the slicer handle while retaining the cut section."""

        self.flow_slice_widget_visible = bool(visible)
        if self.flow_data is not None and self.flow_slice_enabled:
            if self.flow_visible and self.flow_slice_widget_visible:
                self.flow_slice_widget.On()
            else:
                self.flow_slice_widget.Off()
            self._render_if_visible()

    def set_flow_slice_context_visible(self, visible: bool) -> None:
        """Show or hide the translucent original shape around a slice."""

        self.flow_slice_context_visible = bool(visible)
        self.flow_context_actor.SetVisibility(
            self.flow_data is not None
            and self.flow_visible
            and self.flow_slice_enabled
            and self.flow_slice_context_visible
        )
        self._render_if_visible()

    def set_flow_slice_position(self, position: float) -> None:
        """Translate the current slice along its existing plane normal."""

        if not math.isfinite(position) or not 0.0 <= position <= 1.0:
            raise ValueError("slice position must be between 0 and 1")
        self.flow_slice_position = float(position)
        if self.flow_data is None or not self.flow_slice_enabled:
            return

        normal = _normalized(
            tuple(float(value) for value in self.flow_slice_representation.GetNormal())
        )
        lower, upper = self._flow_slice_projection_range(normal)
        target = lower + self.flow_slice_position * (upper - lower)
        display_origin = self.flow_slice_representation.GetOrigin()
        data_origin = tuple(
            float(value) / self.flow_display_scale for value in display_origin
        )
        current = sum(data_origin[index] * normal[index] for index in range(3))
        offset = target - current
        translated_origin = tuple(
            (data_origin[index] + offset * normal[index]) * self.flow_display_scale
            for index in range(3)
        )
        self.flow_slice_representation.SetOrigin(translated_origin)
        self._move_flow_slice_plane()

    def set_flow_slice_smoothing(self, smooth: bool) -> None:
        """Switch between the native cut mesh and a regular sampled plane."""

        self.flow_slice_smooth = bool(smooth)
        if self.flow_data is not None and self.flow_slice_enabled:
            self._set_flow_slice_input()
            self._render_if_visible()

    def _update_flow_component(self) -> None:
        if self.flow_data is None:
            return
        velocity = self.flow_data.GetPointData().GetArray("velocity")
        if velocity is None:
            return
        component_index, title = _VELOCITY_COMPONENTS[self.flow_component]
        if component_index < 0:
            value_range = tuple(float(value) for value in velocity.GetRange(-1))
            lower = max(0.0, value_range[0])
            upper = max(lower, value_range[1])
            if upper <= lower:
                upper = lower + 1.0e-12
            scalar_range = (lower, upper)
            self.flow_lookup_table.SetVectorModeToMagnitude()
        else:
            value_range = tuple(
                float(value) for value in velocity.GetRange(component_index)
            )
            limit = max(abs(value_range[0]), abs(value_range[1]))
            if limit == 0.0:
                limit = 1.0e-12
            scalar_range = (-limit, limit)
            self.flow_lookup_table.SetVectorModeToComponent()
            self.flow_lookup_table.SetVectorComponent(component_index)
        self.flow_automatic_range = scalar_range
        display_range = self.flow_fixed_range if self.flow_range_fixed else scalar_range
        self.flow_lookup_table.SetTableRange(*display_range)
        self.flow_lookup_table.Modified()
        self.flow_mapper.SetScalarRange(*display_range)
        self.flow_scalar_bar.SetTitle(title)

    def _update_flow_slice(self) -> None:
        if self.flow_data is None:
            return
        if not self.flow_slice_enabled:
            self.flow_slice_widget.Off()
            self.flow_mapper.InterpolateScalarsBeforeMappingOff()
            self.flow_mapper.SetInputData(self.flow_data)
            self.flow_context_actor.SetVisibility(False)
            return

        axis_index = _SLICE_AXES[self.flow_slice_axis]
        bounds = self.flow_data.GetBounds()
        origin = [
            (bounds[2 * index] + bounds[2 * index + 1]) * 0.5 for index in range(3)
        ]
        lower = bounds[2 * axis_index]
        upper = bounds[2 * axis_index + 1]
        origin[axis_index] = lower + self.flow_slice_position * (upper - lower)
        normal = [0.0, 0.0, 0.0]
        normal[axis_index] = 1.0
        display_origin = [value * self.flow_display_scale for value in origin]
        self.flow_slice_representation.SetOrigin(display_origin)
        self.flow_slice_representation.SetNormal(normal)
        self._move_flow_slice_plane()
        self.flow_context_actor.SetVisibility(
            self.flow_visible and self.flow_slice_context_visible
        )
        if self.flow_visible and self.flow_slice_widget_visible:
            self.flow_slice_widget.On()
        else:
            self.flow_slice_widget.Off()

    def _place_flow_slice_widget(self) -> None:
        if self.flow_data is None:
            return
        display_bounds = tuple(
            value * self.flow_display_scale for value in self.flow_data.GetBounds()
        )
        self.flow_slice_representation.PlaceWidget(display_bounds)

    def _move_flow_slice_plane(self, *_args: object) -> None:
        display_origin = self.flow_slice_representation.GetOrigin()
        data_origin = tuple(value / self.flow_display_scale for value in display_origin)
        self.flow_slice_plane.SetOrigin(data_origin)
        self.flow_slice_plane.SetNormal(self.flow_slice_representation.GetNormal())
        self.flow_slice_plane.Modified()
        self.flow_slice_cutter.Modified()
        if self.flow_slice_enabled:
            self._set_flow_slice_input()
            self.flow_slice_position = self._current_flow_slice_position()
            self.flow_slice_position_changed.emit(self.flow_slice_position)
        self._render_if_visible()

    def _flow_slice_projection_range(
        self,
        normal: tuple[float, float, float],
    ) -> tuple[float, float]:
        if self.flow_data is None:
            return 0.0, 1.0
        points = self.flow_data.GetPoints()
        if points is None or points.GetNumberOfPoints() == 0:
            return 0.0, 1.0
        coordinates = np.asarray(vtk_to_numpy(points.GetData()))
        projections = coordinates @ np.asarray(normal)
        return float(np.min(projections)), float(np.max(projections))

    def _current_flow_slice_position(self) -> float:
        if self.flow_data is None:
            return self.flow_slice_position
        normal = _normalized(
            tuple(float(value) for value in self.flow_slice_plane.GetNormal())
        )
        lower, upper = self._flow_slice_projection_range(normal)
        if upper <= lower:
            return self.flow_slice_position
        origin = self.flow_slice_plane.GetOrigin()
        projection = sum(origin[index] * normal[index] for index in range(3))
        return max(0.0, min(1.0, (projection - lower) / (upper - lower)))

    def _set_flow_slice_input(self) -> None:
        if self.flow_slice_smooth:
            self._update_smooth_flow_slice_plane()
            self.flow_mapper.InterpolateScalarsBeforeMappingOn()
            self.flow_mapper.SetInputConnection(
                self.flow_slice_valid_cells.GetOutputPort()
            )
            return
        self.flow_mapper.InterpolateScalarsBeforeMappingOff()
        self.flow_mapper.SetInputConnection(self.flow_slice_cutter.GetOutputPort())

    def _update_smooth_flow_slice_plane(self) -> None:
        if self.flow_data is None:
            return
        origin = tuple(float(value) for value in self.flow_slice_plane.GetOrigin())
        normal = _normalized(
            tuple(float(value) for value in self.flow_slice_plane.GetNormal())
        )
        reference = (0.0, 0.0, 1.0) if abs(normal[2]) < 0.9 else (0.0, 1.0, 0.0)
        horizontal = _normalized(_cross(reference, normal))
        vertical = _normalized(_cross(normal, horizontal))
        corners = _bounds_corners(self.flow_data.GetBounds())

        horizontal_positions = tuple(
            sum(
                (corner[index] - origin[index]) * horizontal[index]
                for index in range(3)
            )
            for corner in corners
        )
        vertical_positions = tuple(
            sum((corner[index] - origin[index]) * vertical[index] for index in range(3))
            for corner in corners
        )
        horizontal_minimum = min(horizontal_positions)
        horizontal_maximum = max(horizontal_positions)
        vertical_minimum = min(vertical_positions)
        vertical_maximum = max(vertical_positions)
        horizontal_extent = horizontal_maximum - horizontal_minimum
        vertical_extent = vertical_maximum - vertical_minimum
        longest_extent = max(horizontal_extent, vertical_extent)
        if longest_extent <= 0.0:
            return

        corner = tuple(
            origin[index]
            + horizontal_minimum * horizontal[index]
            + vertical_minimum * vertical[index]
            for index in range(3)
        )
        point_one = tuple(
            corner[index] + horizontal_extent * horizontal[index] for index in range(3)
        )
        point_two = tuple(
            corner[index] + vertical_extent * vertical[index] for index in range(3)
        )
        self.flow_slice_grid.SetOrigin(corner)
        self.flow_slice_grid.SetPoint1(point_one)
        self.flow_slice_grid.SetPoint2(point_two)
        self.flow_slice_grid.SetXResolution(
            max(
                2,
                round(
                    _SMOOTH_SLICE_LONGEST_RESOLUTION
                    * horizontal_extent
                    / longest_extent
                ),
            )
        )
        self.flow_slice_grid.SetYResolution(
            max(
                2,
                round(
                    _SMOOTH_SLICE_LONGEST_RESOLUTION * vertical_extent / longest_extent
                ),
            )
        )
        self.flow_slice_grid.Modified()

    def update_boundary_metadata(self, surface: SurfaceModel) -> None:
        """Refresh boundary colors without resetting the camera."""

        if self.surface is None or surface.poly_data is not self.surface.poly_data:
            self.set_surface(surface)
            return
        selected_boundary_id = self.selected_boundary_id
        self._set_colored_surface(surface)
        self.set_selected_boundary(selected_boundary_id)

    @staticmethod
    def _set_actor_opacity(actor: vtkActor, opacity: float) -> None:
        actor.GetProperty().SetOpacity(opacity)
        if opacity < 1.0:
            actor.ForceOpaqueOff()
            actor.ForceTranslucentOn()
        else:
            actor.ForceTranslucentOff()
            actor.ForceOpaqueOn()

    def set_surface_opacity(self, opacity: float) -> None:
        """Set the active workspace surface opacity."""

        if not math.isfinite(opacity) or not 0.0 <= opacity <= 1.0:
            raise ValueError("surface opacity must be between zero and one")
        self.surface_opacity = float(opacity)
        active_opacity = (
            0.24 * self.surface_opacity
            if self.flow_data is not None and self.flow_visible
            else self.surface_opacity
        )
        self._set_actor_opacity(self.actor, active_opacity)
        for actor in self.geometry_comparison_actors.values():
            self._set_actor_opacity(actor, self.surface_opacity)
        self._render_if_visible()

    def set_workspace_overlays(
        self,
        overlays: dict[str, tuple[SurfaceModel, float]],
    ) -> None:
        """Show selected non-active workspace surfaces in the same renderer."""

        if set(overlays) == set(self.workspace_overlay_actors):
            for workspace_id, (_surface, opacity) in overlays.items():
                if not math.isfinite(opacity) or not 0.0 <= opacity <= 1.0:
                    raise ValueError("workspace opacity must be between zero and one")
                self._set_actor_opacity(
                    self.workspace_overlay_actors[workspace_id],
                    float(opacity),
                )
            self._render_if_visible()
            return
        for actor in self.workspace_overlay_actors.values():
            self.renderer.RemoveActor(actor)
        self.workspace_overlay_mappers = {}
        self.workspace_overlay_actors = {}
        active_property = self.actor.GetProperty()
        for workspace_id, (surface, opacity) in overlays.items():
            if not math.isfinite(opacity) or not 0.0 <= opacity <= 1.0:
                raise ValueError("workspace opacity must be between zero and one")
            mapper = vtkCompositePolyDataMapper()
            actor = vtkActor()
            actor.SetMapper(mapper)
            self._configure_surface_coloring(
                mapper,
                actor,
                surface,
                self._display_poly_data(surface),
            )
            actor.GetProperty().SetInterpolationToFlat()
            actor.GetProperty().SetEdgeColor(*active_property.GetEdgeColor())
            actor.GetProperty().SetEdgeOpacity(active_property.GetEdgeOpacity())
            actor.GetProperty().SetLineWidth(active_property.GetLineWidth())
            actor.GetProperty().SetEdgeVisibility(active_property.GetEdgeVisibility())
            actor.GetProperty().LightingOn()
            self._set_actor_opacity(actor, float(opacity))
            actor.PickableOff()
            self.renderer.AddActor(actor)
            self.workspace_overlay_mappers[workspace_id] = mapper
            self.workspace_overlay_actors[workspace_id] = actor
        if overlays and self.surface is not None:
            self.fit_to_view()
        else:
            self._render_if_visible()

    def set_mesh_edges_visible(self, visible: bool) -> None:
        """Show or hide every surface-triangle edge over the shaded model."""

        self.actor.GetProperty().SetEdgeVisibility(bool(visible))
        for actor in self.geometry_comparison_actors.values():
            actor.GetProperty().SetEdgeVisibility(bool(visible))
        for actor in self.workspace_overlay_actors.values():
            actor.GetProperty().SetEdgeVisibility(bool(visible))
        self._render_if_visible()

    def set_mesh_edge_width(self, width: float) -> None:
        """Set the rendered triangle-edge width in display pixels."""

        if not math.isfinite(width) or width <= 0.0:
            raise ValueError("mesh edge width must be positive and finite")
        self.actor.GetProperty().SetLineWidth(float(width))
        for actor in self.geometry_comparison_actors.values():
            actor.GetProperty().SetLineWidth(float(width))
        for actor in self.workspace_overlay_actors.values():
            actor.GetProperty().SetLineWidth(float(width))
        self._render_if_visible()

    def set_mesh_edge_opacity(self, opacity: float) -> None:
        """Set triangle-edge opacity without changing the surface opacity."""

        if not math.isfinite(opacity) or not 0.0 <= opacity <= 1.0:
            raise ValueError("mesh edge opacity must be between zero and one")
        self.actor.GetProperty().SetEdgeOpacity(float(opacity))
        for actor in self.geometry_comparison_actors.values():
            actor.GetProperty().SetEdgeOpacity(float(opacity))
        for actor in self.workspace_overlay_actors.values():
            actor.GetProperty().SetEdgeOpacity(float(opacity))
        self._render_if_visible()

    @staticmethod
    def _display_poly_data(surface: SurfaceModel) -> vtkPolyData:
        surface.validate()
        display = vtkPolyData()
        display.ShallowCopy(surface.poly_data)
        return display

    @staticmethod
    def _boundary_blocks(
        surface: SurfaceModel,
    ) -> tuple[vtkMultiBlockDataSet, vtkCompositeDataDisplayAttributes]:
        """Partition a surface for constant-color rendering by boundary."""

        boundary_ids = surface.boundary_ids()
        triangles = surface.triangles()
        coordinates = surface.points()
        blocks = vtkMultiBlockDataSet()
        blocks.SetNumberOfBlocks(len(surface.boundaries))
        attributes = vtkCompositeDataDisplayAttributes()

        counts = {
            boundary_id: int(np.count_nonzero(boundary_ids == boundary_id))
            for boundary_id in surface.boundaries
        }
        largest_boundary_id = max(counts, key=counts.get)
        for block_index, (boundary_id, boundary) in enumerate(
            surface.boundaries.items()
        ):
            boundary_triangles = triangles[boundary_ids == boundary_id]
            if boundary_id == largest_boundary_id:
                block_points = surface.poly_data.GetPoints()
                block_triangles = boundary_triangles
            else:
                point_ids, remapped = np.unique(
                    boundary_triangles,
                    return_inverse=True,
                )
                block_points = vtkPoints()
                block_points.SetData(numpy_to_vtk(coordinates[point_ids], deep=True))
                block_triangles = remapped.reshape((-1, 3))

            polygons = vtkCellArray()
            offsets = np.arange(
                0,
                3 * (len(block_triangles) + 1),
                3,
                dtype=np.int64,
            )
            polygons.SetData(
                numpy_to_vtkIdTypeArray(offsets, deep=True),
                numpy_to_vtkIdTypeArray(
                    np.asarray(block_triangles, dtype=np.int64).reshape(-1),
                    deep=True,
                ),
            )
            block = vtkPolyData()
            block.SetPoints(block_points)
            block.SetPolys(polygons)
            blocks.SetBlock(block_index, block)
            attributes.SetBlockColor(block, boundary.color)

        return blocks, attributes

    @classmethod
    def _configure_surface_coloring(
        cls,
        mapper: vtkCompositePolyDataMapper,
        actor: vtkActor,
        surface: SurfaceModel,
        display: vtkPolyData,
    ) -> None:
        """Color boundaries without a surface-sized cell-color buffer."""

        mapper.ScalarVisibilityOff()
        actor.GetProperty().SetColor(*next(iter(surface.boundaries.values())).color)
        if len(surface.boundaries) == 1:
            mapper.SetCompositeDataDisplayAttributes(None)
            mapper.SetInputData(display)
            return

        blocks, attributes = cls._boundary_blocks(surface)
        mapper.SetCompositeDataDisplayAttributes(attributes)
        mapper.SetInputDataObject(blocks)

    def _set_colored_surface(self, surface: SurfaceModel) -> None:
        self.surface = surface
        self.display_poly_data = self._display_poly_data(surface)
        self._configure_surface_coloring(
            self.mapper,
            self.actor,
            surface,
            self.display_poly_data,
        )

    def start_plane_cut(self) -> None:
        """Show a draggable plane and selectable intersection contours."""

        if self.surface is None or self.display_poly_data is None:
            raise RuntimeError("load a surface before cutting")
        if self.cut_active:
            return

        bounds = self.surface.poly_data.GetBounds()
        center = tuple(
            (bounds[2 * axis] + bounds[2 * axis + 1]) * 0.5 for axis in range(3)
        )
        dimensions = tuple(bounds[2 * axis + 1] - bounds[2 * axis] for axis in range(3))
        longest_axis = max(range(3), key=lambda axis: (dimensions[axis], axis))
        normal = tuple(1.0 if axis == longest_axis else 0.0 for axis in range(3))

        self.cut_representation.PlaceWidget(bounds)
        self.cut_representation.SetOrigin(center)
        self.cut_representation.SetNormal(normal)
        self.cut_keep_positive = True
        self.cut_clipper.SetInsideOut(False)
        self.cut_clipper.SetInputData(self.display_poly_data)
        self.mapper.SetInputConnection(self.cut_connectivity.GetOutputPort())
        self.selection_actor.SetVisibility(False)
        self.openings_actor.SetVisibility(False)
        self.cut_active = True
        self._move_cut_plane()
        self._refresh_cut_candidates()
        self.cut_widget.On()
        self._render_if_visible()

    def flip_plane_cut_side(self) -> None:
        """Toggle which side of the interactive plane remains visible."""

        if not self.cut_active:
            raise RuntimeError("start a plane cut before flipping its side")
        self.cut_keep_positive = not self.cut_keep_positive
        self.cut_clipper.SetInsideOut(not self.cut_keep_positive)
        self.cut_clipper.Modified()
        self._refresh_cut_preview()
        self._render_if_visible()

    def plane_cut_parameters(
        self,
    ) -> tuple[
        tuple[float, float, float],
        tuple[float, float, float],
        bool,
    ]:
        """Return the plane parameters currently shown in the preview."""

        if not self.cut_active:
            raise RuntimeError("no plane cut preview is active")
        origin = tuple(float(value) for value in self.cut_representation.GetOrigin())
        normal = tuple(float(value) for value in self.cut_representation.GetNormal())
        return origin, normal, self.cut_keep_positive

    def plane_cut_candidate_points(
        self,
    ) -> tuple[tuple[float, float, float], ...] | None:
        """Return selected contour seeds, or ``None`` when all are selected."""

        if not self.cut_active:
            raise RuntimeError("no plane cut preview is active")
        if not self.selected_cut_candidate_ids:
            raise RuntimeError("select at least one cut intersection")
        if len(self.selected_cut_candidate_ids) == len(self.cut_candidates):
            return None
        return tuple(
            self.cut_candidates[candidate_id].representative_point
            for candidate_id in sorted(self.selected_cut_candidate_ids)
        )

    def select_all_cut_candidates(self) -> None:
        """Select every current plane/surface intersection."""

        if not self.cut_active:
            return
        self.selected_cut_candidate_ids = {
            candidate.candidate_id for candidate in self.cut_candidates
        }
        self._cut_candidate_selection_changed()

    def clear_cut_candidate_selection(self) -> None:
        """Leave all current plane/surface intersections unselected."""

        if not self.cut_active:
            return
        self.selected_cut_candidate_ids.clear()
        self._cut_candidate_selection_changed()

    def toggle_cut_candidate(self, candidate_id: int) -> None:
        """Toggle one candidate, as if its contour was clicked in the view."""

        if not self.cut_active or not 0 <= candidate_id < len(self.cut_candidates):
            return
        if candidate_id in self.selected_cut_candidate_ids:
            self.selected_cut_candidate_ids.remove(candidate_id)
        else:
            self.selected_cut_candidate_ids.add(candidate_id)
        self._cut_candidate_selection_changed()

    def cancel_plane_cut(self) -> None:
        """Remove the plane and restore the unmodified surface display."""

        if not self.cut_active:
            return
        self.cut_widget.Off()
        self.cut_active = False
        self._clear_cut_candidate_actors()
        self.cut_candidates = ()
        self.selected_cut_candidate_ids.clear()
        self._hovered_cut_candidate_id = None
        self.cut_candidates_changed.emit(0, 0)
        if self.surface is not None and self.display_poly_data is not None:
            self._configure_surface_coloring(
                self.mapper,
                self.actor,
                self.surface,
                self.display_poly_data,
            )
        self.set_openings(self.openings)
        self.set_selected_boundary(self.selected_boundary_id)
        self._render_if_visible()

    def _move_cut_plane(self, *_args: object) -> None:
        self.cut_representation.GetPlane(self.cut_plane)
        self.cut_plane.Modified()
        self.cut_clipper.Modified()
        self._hovered_cut_candidate_id = None
        self.mapper.SetCompositeDataDisplayAttributes(None)
        self.mapper.SetInputConnection(self.cut_connectivity.GetOutputPort())
        for actor in self.cut_candidate_actors.values():
            actor.SetVisibility(False)
        self._render_if_visible()

    def _finish_moving_cut_plane(self, *_args: object) -> None:
        self._move_cut_plane()
        self._refresh_cut_candidates()

    def _refresh_cut_candidates(self) -> None:
        if not self.cut_active or self.surface is None:
            return
        previous_candidates = self.cut_candidates
        previous_selected = self.selected_cut_candidate_ids.copy()
        previously_selected_all = bool(previous_candidates) and len(
            previous_selected
        ) == len(previous_candidates)
        selected_centroids = tuple(
            previous_candidates[candidate_id].centroid
            for candidate_id in sorted(previous_selected)
        )
        origin = tuple(float(value) for value in self.cut_representation.GetOrigin())
        normal = tuple(float(value) for value in self.cut_representation.GetNormal())
        try:
            candidates = plane_cut_candidates(self.surface, origin, normal)
        except SurfaceCutError:
            candidates = ()

        self._clear_cut_candidate_actors()
        self.cut_candidates = candidates
        if not previous_candidates or previously_selected_all:
            self.selected_cut_candidate_ids = {
                candidate.candidate_id for candidate in candidates
            }
        elif not candidates:
            self.selected_cut_candidate_ids = set()
        else:
            self.selected_cut_candidate_ids = {
                min(
                    candidates,
                    key=lambda candidate: sum(
                        (candidate.centroid[axis] - centroid[axis]) ** 2
                        for axis in range(3)
                    ),
                ).candidate_id
                for centroid in selected_centroids
            }
        for candidate in candidates:
            points = vtkPoints()
            lines = vtkCellArray()
            for first, second in candidate.segments:
                first_id = points.InsertNextPoint(*first)
                second_id = points.InsertNextPoint(*second)
                lines.InsertNextCell(2, (first_id, second_id))
            contour = vtkPolyData()
            contour.SetPoints(points)
            contour.SetLines(lines)

            mapper = vtkPolyDataMapper()
            mapper.SetInputData(contour)
            mapper.ScalarVisibilityOff()
            mapper.SetResolveCoincidentTopologyToPolygonOffset()
            mapper.SetRelativeCoincidentTopologyLineOffsetParameters(-2.0, -2.0)
            actor = vtkActor()
            actor.SetMapper(mapper)
            actor.GetProperty().RenderLinesAsTubesOn()
            actor.GetProperty().LightingOff()
            actor.ForceOpaqueOn()
            self.renderer.AddActor(actor)
            self.cut_candidate_picker.AddPickList(actor)
            self.cut_candidate_mappers[candidate.candidate_id] = mapper
            self.cut_candidate_actors[candidate.candidate_id] = actor

        self._update_cut_candidate_appearance()
        self.cut_candidates_changed.emit(
            len(self.cut_candidates),
            len(self.selected_cut_candidate_ids),
        )
        self._refresh_cut_preview()
        self._render_if_visible()

    def _clear_cut_candidate_actors(self) -> None:
        for actor in self.cut_candidate_actors.values():
            self.renderer.RemoveActor(actor)
        self._hovered_cut_candidate_id = None
        self.cut_candidate_picker.InitializePickList()
        self.cut_candidate_mappers.clear()
        self.cut_candidate_actors.clear()

    def _update_cut_candidate_appearance(self) -> None:
        for candidate_id, actor in self.cut_candidate_actors.items():
            selected = candidate_id in self.selected_cut_candidate_ids
            hovered = candidate_id == self._hovered_cut_candidate_id
            if selected and hovered:
                color = self._cut_candidate_selected_hover_color
            elif hovered:
                color = self._cut_candidate_hover_color
            elif selected:
                color = self._cut_candidate_selected_color
            else:
                color = self._cut_candidate_color
            actor.GetProperty().SetColor(*color)
            line_width = 8.0 if hovered else 6.0 if selected else 3.0
            actor.GetProperty().SetLineWidth(line_width)
            actor.SetVisibility(self.cut_active)

    def _set_hovered_cut_candidate(self, candidate_id: int | None) -> None:
        if candidate_id is not None and candidate_id not in self.cut_candidate_actors:
            candidate_id = None
        if candidate_id == self._hovered_cut_candidate_id:
            return
        self._hovered_cut_candidate_id = candidate_id
        self._update_cut_candidate_appearance()
        self._render_if_visible()

    def _cut_candidate_selection_changed(self) -> None:
        self._update_cut_candidate_appearance()
        self.cut_candidates_changed.emit(
            len(self.cut_candidates),
            len(self.selected_cut_candidate_ids),
        )
        self._refresh_cut_preview()
        self._render_if_visible()

    def _refresh_cut_preview(self) -> None:
        if self.surface is None or self.display_poly_data is None:
            return
        if not self.selected_cut_candidate_ids:
            self._configure_surface_coloring(
                self.mapper,
                self.actor,
                self.surface,
                self.display_poly_data,
            )
            return
        if len(self.selected_cut_candidate_ids) == len(self.cut_candidates):
            self.mapper.SetCompositeDataDisplayAttributes(None)
            self.mapper.SetInputConnection(self.cut_connectivity.GetOutputPort())
            return

        origin = tuple(float(value) for value in self.cut_representation.GetOrigin())
        normal = tuple(float(value) for value in self.cut_representation.GetNormal())
        selected_points = tuple(
            self.cut_candidates[candidate_id].representative_point
            for candidate_id in sorted(self.selected_cut_candidate_ids)
        )
        try:
            result = cut_surface_with_plane(
                self.surface,
                origin,
                normal,
                keep_positive=self.cut_keep_positive,
                selected_candidate_points=selected_points,
            )
        except SurfaceCutError:
            self._configure_surface_coloring(
                self.mapper,
                self.actor,
                self.surface,
                self.display_poly_data,
            )
            return
        preview = self._display_poly_data(result.surface)
        self._configure_surface_coloring(
            self.mapper,
            self.actor,
            result.surface,
            preview,
        )

    def _candidate_at_event_position(self) -> int | None:
        if not self.cut_active or not self.cut_candidate_actors:
            return None
        x_position, y_position = self.interactor.GetEventPosition()
        if not self.cut_candidate_picker.Pick(
            x_position,
            y_position,
            0.0,
            self.renderer,
        ):
            return None
        picked_actor = self.cut_candidate_picker.GetActor()
        for candidate_id, actor in self.cut_candidate_actors.items():
            if picked_actor == actor:
                return candidate_id
        return None

    def _hover_cut_candidate(self, *_args: object) -> None:
        self._set_hovered_cut_candidate(self._candidate_at_event_position())

    def _leave_cut_candidates(self, *_args: object) -> None:
        self._set_hovered_cut_candidate(None)

    def _pick_cut_candidate(self, *_args: object) -> None:
        candidate_id = self._candidate_at_event_position()
        if candidate_id is not None:
            self._set_hovered_cut_candidate(candidate_id)
            self.toggle_cut_candidate(candidate_id)

    def set_selected_boundary(
        self, boundary_id: int | None, *, render: bool = True
    ) -> None:
        """Highlight triangle edges without obscuring the full wall surface."""

        self.selected_boundary_id = boundary_id
        if (
            self.surface is None
            or boundary_id is None
            or boundary_id not in self.surface.boundaries
        ):
            self.selection_poly_data = None
            self.selection_actor.SetVisibility(False)
            if render:
                self._render_if_visible()
            return

        is_imported = (
            self.surface.boundaries[boundary_id].source
            is BoundarySource.IMPORTED_SURFACE
        )
        self.selection_actor.GetProperty().SetLineWidth(1.0 if is_imported else 1.5)
        self.selection_actor.GetProperty().SetRenderLinesAsTubes(not is_imported)
        selected_triangles = self.surface.triangles()[
            self.surface.boundary_ids() == boundary_id
        ]
        polygons = vtkCellArray()
        for triangle in selected_triangles:
            polygons.InsertNextCell(3, tuple(int(value) for value in triangle))

        selection = vtkPolyData()
        selection.SetPoints(self.surface.poly_data.GetPoints())
        selection.SetPolys(polygons)
        self.selection_edges.SetInputData(selection)
        self.selection_edges.Update()
        self.selection_poly_data = self.selection_edges.GetOutput()
        self._sync_active_overlay_visibility()
        if render:
            self._render_if_visible()

    @staticmethod
    def _opening_overlay(
        surface: SurfaceModel,
        openings: tuple[OpeningLoop, ...],
    ) -> vtkPolyData:
        lines = vtkCellArray()
        for opening in openings:
            closed_ids = (*opening.point_ids, opening.point_ids[0])
            lines.InsertNextCell(len(closed_ids), closed_ids)

        overlay = vtkPolyData()
        overlay.SetPoints(surface.poly_data.GetPoints())
        overlay.SetLines(lines)
        return overlay

    def _active_geometry_is_visible(self) -> bool:
        return bool(
            self.surface is not None
            and (
                not self.geometry_history
                or self.active_geometry_revision_id
                in self.visible_geometry_revision_ids
            )
        )

    def _sync_active_overlay_visibility(self) -> None:
        active_visible = self._active_geometry_is_visible() and not self.cut_active
        self.openings_actor.SetVisibility(active_visible and bool(self.openings))
        self.selection_actor.SetVisibility(
            active_visible
            and self.selected_boundary_id is not None
            and self.selection_poly_data is not None
        )

    def set_openings(
        self, openings: tuple[OpeningLoop, ...], *, render: bool = True
    ) -> None:
        """Overlay detected opening loops without modifying the surface."""

        self.openings = tuple(openings)
        if self.surface is None or not self.openings:
            self.openings_poly_data = None
            self.openings_actor.SetVisibility(False)
            if render:
                self._render_if_visible()
            return

        overlay = self._opening_overlay(self.surface, self.openings)
        self.openings_poly_data = overlay
        self.openings_mapper.SetInputData(overlay)
        self._sync_active_overlay_visibility()
        if render:
            self._render_if_visible()

    def fit_to_view(self) -> None:
        """Reset the camera so the visible surface or CFD result fills the view."""

        if self.surface is None and self.flow_data is None:
            return
        self.renderer.ResetCamera()
        self.renderer.ResetCameraClippingRange()
        self._render_if_visible()

    def _render_if_visible(self) -> None:
        """Avoid creating a native VTK window for hidden GUI test widgets."""

        if self.isVisible():
            self.vtk_widget.GetRenderWindow().Render()

    def showEvent(self, event) -> None:  # noqa: N802, ANN001
        super().showEvent(event)
        if not self._interactor_initialized:
            self.interactor.Initialize()
            self._interactor_initialized = True
        if QGuiApplication.platformName() not in {"minimal", "offscreen"}:
            self.orientation_widget.SetEnabled(True)
            self.orientation_widget.InteractiveOff()
        self.vtk_widget.setCursor(Qt.CursorShape.ArrowCursor)
        QTimer.singleShot(
            0, lambda: self.vtk_widget.setCursor(Qt.CursorShape.ArrowCursor)
        )
        self._render_if_visible()

    def shutdown(self) -> None:
        """Release VTK resources and callback references exactly once."""

        if self._shutdown_complete:
            return
        self._shutdown_complete = True

        self.cut_widget.Off()
        self.flow_slice_widget.Off()
        self.flow_scalar_bar_widget.Off()
        self.orientation_widget.SetEnabled(False)

        for observed in (self.cut_widget, self.flow_slice_widget, self.interactor):
            observed.RemoveAllObservers()

        self.renderer.RemoveAllViewProps()
        self.vtk_widget.GetRenderWindow().RemoveRenderer(self.renderer)
        self.vtk_widget.Finalize()

    def closeEvent(self, event) -> None:  # noqa: N802, ANN001
        self.shutdown()
        super().closeEvent(event)
