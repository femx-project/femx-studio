"""VTK render widget for labeled vascular surfaces."""

from __future__ import annotations

import math

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QVBoxLayout, QWidget
from vtkmodules.qt.QVTKRenderWindowInteractor import QVTKRenderWindowInteractor
from vtkmodules.vtkCommonCore import vtkCommand, vtkObjectFactory, vtkUnsignedCharArray
from vtkmodules.vtkCommonDataModel import (
    vtkCellArray,
    vtkDataSet,
    vtkPlane,
    vtkPolyData,
)
from vtkmodules.vtkFiltersCore import (
    vtkClipPolyData,
    vtkExtractEdges,
    vtkPolyDataConnectivityFilter,
    vtkTriangleFilter,
)
from vtkmodules.vtkInteractionWidgets import (
    vtkImplicitPlaneRepresentation,
    vtkImplicitPlaneWidget2,
)
from vtkmodules.vtkRenderingCore import (
    vtkActor,
    vtkDataSetMapper,
    vtkPolyDataMapper,
    vtkRenderer,
)

# Register the OpenGL backend and the standard mouse interaction style.
import vtkmodules.vtkInteractionStyle  # noqa: F401
import vtkmodules.vtkRenderingOpenGL2  # noqa: F401  # register OpenGL backend
from vtkmodules.vtkInteractionStyle import vtkInteractorStyleTrackballCamera

from studio.gui.theme import DEFAULT_THEME, ViewerColors, viewer_colors_for
from studio.model import BoundaryType, SurfaceModel
from studio.processing import OpeningLoop


_COLOR_ARRAY_NAME = "boundary_color"
_LENGTH_UNIT_DISPLAY_SCALES = {"mm": 1.0e3, "cm": 1.0e2, "m": 1.0}

# vtkImplicitPlaneRepresentation internally creates vtkCutter instances. The
# Viskores override bundled with the current conda VTK supports only float32
# output points and warns on every interaction when a surface uses float64.
# Use the standard VTK cutter from the outset instead of repeatedly falling
# back after a failed accelerated attempt.
vtkObjectFactory.SetAllEnableFlags(0, "vtkCutter", "vtkmSlice")


class _VisibleCursorQVTKRenderWindowInteractor(QVTKRenderWindowInteractor):
    """Keep a visible cursor when VTK is embedded through XWayland."""

    def HideCursor(self) -> None:  # noqa: N802
        self.setCursor(Qt.CursorShape.ArrowCursor)

    def ShowCursor(self) -> None:  # noqa: N802
        self.setCursor(Qt.CursorShape.ArrowCursor)

    def enterEvent(self,
                   event
        ) -> None:  # noqa: N802, ANN001
        super().enterEvent(event)
        QTimer.singleShot(0, self.ShowCursor)


class VtkSurfaceView(QWidget):
    """Display a surface using the color assigned to each boundary."""

    def __init__(self,
                 parent: QWidget | None = None
        ) -> None:
        super().__init__(parent)
        self.setObjectName("vtkSurfaceView")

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

        self.mapper = vtkPolyDataMapper()
        self.mapper.SetScalarModeToUseCellFieldData()
        self.mapper.SelectColorArray(_COLOR_ARRAY_NAME)
        self.mapper.SetColorModeToDirectScalars()
        self.mapper.ScalarVisibilityOn()

        self.actor = vtkActor()
        self.actor.SetMapper(self.mapper)
        self.actor.GetProperty().SetInterpolationToFlat()
        self.actor.GetProperty().SetOpacity(1.0)
        self.actor.GetProperty().SetEdgeColor(0.03, 0.06, 0.10)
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
        self.flow_actor = vtkActor()
        self.flow_actor.SetMapper(self.flow_mapper)
        self.flow_actor.SetVisibility(False)
        self.renderer.AddActor(self.flow_actor)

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
        self.flow_data: vtkDataSet | None = None
        self.display_poly_data: vtkPolyData | None = None
        self.openings: tuple[OpeningLoop, ...] = ()
        self.openings_poly_data: vtkPolyData | None = None
        self.selected_boundary_id: int | None = None
        self.selection_poly_data: vtkPolyData | None = None
        self.interactor = self.vtk_widget.GetRenderWindow().GetInteractor()
        self.interaction_style = vtkInteractorStyleTrackballCamera()
        self.interactor.SetInteractorStyle(self.interaction_style)
        self._interactor_initialized = False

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
        self.cut_widget.AddObserver(vtkCommand.InteractionEvent, self._move_cut_plane)
        self.cut_active = False
        self.cut_keep_positive = True
        self.set_theme_colors(viewer_colors_for(DEFAULT_THEME))

    def set_theme_colors(self,
                         colors: ViewerColors
        ) -> None:
        """Apply coordinated colors while preserving the gradient viewer."""

        self.renderer.SetBackground(*colors.background)
        self.renderer.SetBackground2(*colors.background_top)
        self.renderer.GradientBackgroundOn()
        self.actor.GetProperty().SetEdgeColor(*colors.edge)
        self.openings_actor.GetProperty().SetColor(*colors.openings)
        self.selection_actor.GetProperty().SetColor(*colors.selection)
        self.cut_representation.GetPlaneProperty().SetColor(*colors.cut_plane)
        self._render_if_visible()

    def set_surface(self,
                    surface: SurfaceModel
        ) -> None:
        """Show a surface with direct RGB colors stored per triangle."""

        if self.cut_active:
            self.cancel_plane_cut()
        self._set_colored_surface(surface)
        self.flow_data = None
        self.flow_actor.SetVisibility(False)
        self.actor.SetVisibility(True)
        self.set_selected_boundary(None)
        self.set_openings(())
        self.fit_to_view()

    def set_flow_result(self,
                        flow: vtkDataSet,
                        display_length_unit: str
        ) -> None:
        """Show a final CFD state colored by velocity magnitude."""

        if not isinstance(flow, vtkDataSet) or flow.GetNumberOfPoints() == 0:
            raise ValueError("CFD flow must be a nonempty VTK data set")
        velocity = flow.GetPointData().GetArray("velocity")
        if velocity is None or velocity.GetNumberOfComponents() < 2:
            raise ValueError("CFD flow is missing the nodal velocity field")
        try:
            display_scale = _LENGTH_UNIT_DISPLAY_SCALES[display_length_unit]
        except KeyError as error:
            raise ValueError(
                f"unsupported display length unit: {display_length_unit}"
            ) from error

        self.flow_data = flow
        self.flow_mapper.SetInputData(flow)
        self.flow_mapper.SetScalarRange(*velocity.GetRange(-1))
        self.flow_actor.SetScale(display_scale)
        self.flow_actor.SetVisibility(True)
        self.actor.SetVisibility(False)
        self.openings_actor.SetVisibility(False)
        self.selection_actor.SetVisibility(False)
        self.fit_to_view()

    def update_boundary_metadata(self,
                                 surface: SurfaceModel
        ) -> None:
        """Refresh boundary colors without resetting the camera."""

        if self.surface is None or surface.poly_data is not self.surface.poly_data:
            self.set_surface(surface)
            return
        selected_boundary_id = self.selected_boundary_id
        self._set_colored_surface(surface)
        self.set_selected_boundary(selected_boundary_id)

    def set_mesh_edges_visible(self,
                               visible: bool
        ) -> None:
        """Show or hide every surface-triangle edge over the shaded model."""

        self.actor.GetProperty().SetEdgeVisibility(bool(visible))
        self._render_if_visible()

    def set_mesh_edge_width(self,
                            width: float
        ) -> None:
        """Set the rendered triangle-edge width in display pixels."""

        if not math.isfinite(width) or width <= 0.0:
            raise ValueError("mesh edge width must be positive and finite")
        self.actor.GetProperty().SetLineWidth(float(width))
        self._render_if_visible()

    def _set_colored_surface(self,
                             surface: SurfaceModel
        ) -> None:
        surface.validate()
        boundary_ids = surface.boundary_ids()
        colors = vtkUnsignedCharArray()
        colors.SetName(_COLOR_ARRAY_NAME)
        colors.SetNumberOfComponents(3)
        colors.SetNumberOfTuples(surface.num_triangles)
        for cell_id, boundary_id in enumerate(boundary_ids):
            color = surface.boundaries[int(boundary_id)].color
            colors.SetTuple3(cell_id, *(round(component * 255) for component in color))

        display = vtkPolyData()
        display.ShallowCopy(surface.poly_data)
        display.GetCellData().AddArray(colors)
        display.GetCellData().SetActiveScalars(_COLOR_ARRAY_NAME)

        self.surface = surface
        self.display_poly_data = display
        self.mapper.SetInputData(display)

    def start_plane_cut(self) -> None:
        """Show a draggable plane and preview the retained half-surface."""

        if self.surface is None or self.display_poly_data is None:
            raise RuntimeError("load a surface before cutting")
        if self.cut_active:
            return

        bounds = self.surface.poly_data.GetBounds()
        center = tuple(
            (bounds[2 * axis] + bounds[2 * axis + 1]) * 0.5 for axis in range(3)
        )
        dimensions = tuple(
            bounds[2 * axis + 1] - bounds[2 * axis] for axis in range(3)
        )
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
        self.cut_widget.On()
        self._render_if_visible()

    def flip_plane_cut_side(self) -> None:
        """Toggle which side of the interactive plane remains visible."""

        if not self.cut_active:
            raise RuntimeError("start a plane cut before flipping its side")
        self.cut_keep_positive = not self.cut_keep_positive
        self.cut_clipper.SetInsideOut(not self.cut_keep_positive)
        self.cut_clipper.Modified()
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

    def cancel_plane_cut(self) -> None:
        """Remove the plane and restore the unmodified surface display."""

        if not self.cut_active:
            return
        self.cut_widget.Off()
        self.cut_active = False
        if self.display_poly_data is not None:
            self.mapper.SetInputData(self.display_poly_data)
        self.set_openings(self.openings)
        self.set_selected_boundary(self.selected_boundary_id)
        self._render_if_visible()

    def _move_cut_plane(self,
                        *_args: object
        ) -> None:
        self.cut_representation.GetPlane(self.cut_plane)
        self.cut_plane.Modified()
        self.cut_clipper.Modified()
        self._render_if_visible()

    def set_selected_boundary(self,
                              boundary_id: int | None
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
            self._render_if_visible()
            return

        is_wall = self.surface.boundaries[boundary_id].kind is BoundaryType.WALL
        self.selection_actor.GetProperty().SetLineWidth(1.0 if is_wall else 1.5)
        self.selection_actor.GetProperty().SetRenderLinesAsTubes(not is_wall)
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
        self.selection_actor.SetVisibility(True)
        self._render_if_visible()

    def set_openings(self,
                     openings: tuple[OpeningLoop, ...]
        ) -> None:
        """Overlay detected opening loops without modifying the surface."""

        self.openings = tuple(openings)
        if self.surface is None or not self.openings:
            self.openings_poly_data = None
            self.openings_actor.SetVisibility(False)
            self._render_if_visible()
            return

        lines = vtkCellArray()
        for opening in self.openings:
            closed_ids = (*opening.point_ids, opening.point_ids[0])
            lines.InsertNextCell(len(closed_ids), closed_ids)

        overlay = vtkPolyData()
        overlay.SetPoints(self.surface.poly_data.GetPoints())
        overlay.SetLines(lines)
        self.openings_poly_data = overlay
        self.openings_mapper.SetInputData(overlay)
        self.openings_actor.SetVisibility(True)
        self._render_if_visible()

    def fit_to_view(self) -> None:
        """Reset the camera so the current surface fills the view."""

        if self.surface is None:
            return
        self.renderer.ResetCamera()
        self.renderer.ResetCameraClippingRange()
        self._render_if_visible()

    def _render_if_visible(self) -> None:
        """Avoid creating a native VTK window for hidden GUI test widgets."""

        if self.isVisible():
            self.vtk_widget.GetRenderWindow().Render()

    def showEvent(self,
                  event
        ) -> None:  # noqa: N802, ANN001
        super().showEvent(event)
        if not self._interactor_initialized:
            self.interactor.Initialize()
            self._interactor_initialized = True
        self.vtk_widget.setCursor(Qt.CursorShape.ArrowCursor)
        QTimer.singleShot(
            0, lambda: self.vtk_widget.setCursor(Qt.CursorShape.ArrowCursor)
        )
        self._render_if_visible()

    def closeEvent(self,
                   event
        ) -> None:  # noqa: N802, ANN001
        self.cut_widget.Off()
        self.vtk_widget.Finalize()
        super().closeEvent(event)
