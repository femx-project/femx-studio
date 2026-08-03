"""Qt adapter between the application model and GUI widgets."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, Signal

from studio.meshing import (
    GmshMeshSummary,
    MeshOptions,
    generate_mesh as _generate_mesh,
    load_gmsh_mesh as _load_gmsh_mesh,
)
from studio.model import Boundary, BoundarySource, CfdSetup, SurfaceModel
from studio.project import CfdResultReference, CfdResultViewState, VolumeMeshReference
from studio.project import load_project as _load_project
from studio.project import save_project as _save_project
from studio.processing import (
    CapResult,
    OpeningLoop,
    PlaneCutResult,
    SurfaceSummary,
    SurfaceRemeshResult,
    SurfaceValidationReport,
    cap_openings,
    cut_surface_with_plane,
    detect_openings,
    load_ply as _load_ply,
    load_stl as _load_stl,
    summarize_surface,
    remesh_surface as _remesh_surface,
    validate_surface,
)


OpeningSignature = tuple[tuple[float, float, float], ...]
CutUndoState = tuple[
    SurfaceModel,
    tuple[OpeningLoop, ...],
    tuple[BoundarySource, ...],
]


def _with_length_unit(surface: SurfaceModel, length_unit: str) -> SurfaceModel:
    """Reinterpret unchanged surface coordinates in one length unit."""

    if surface.length_unit == length_unit:
        return surface
    return SurfaceModel(
        poly_data=surface.poly_data,
        boundaries=surface.boundaries,
        length_unit=length_unit,
    )


def _opening_signature(surface: SurfaceModel, opening: OpeningLoop) -> OpeningSignature:
    """Identify an unchanged opening independently of VTK point numbering."""

    coordinates = surface.points()[list(opening.point_ids)]
    return tuple(
        sorted(
            tuple(float(value) for value in coordinate) for coordinate in coordinates
        )
    )


def _match_remeshed_opening_sources(
    previous_openings: tuple[OpeningLoop, ...],
    previous_sources: tuple[BoundarySource, ...],
    output_openings: tuple[OpeningLoop, ...],
) -> tuple[BoundarySource, ...]:
    """Carry opening provenance across changed rim point coordinates."""

    if not output_openings:
        return ()
    if len(previous_openings) != len(output_openings):
        return (BoundarySource.ORIGINAL_OPENING,) * len(output_openings)

    pair_scores: list[tuple[float, int, int]] = []
    for output_index, output in enumerate(output_openings):
        output_centroid = tuple(float(value) for value in output.centroid)
        for previous_index, previous in enumerate(previous_openings):
            distance = sum(
                (current - old) ** 2
                for current, old in zip(
                    output_centroid,
                    previous.centroid,
                    strict=True,
                )
            )
            perimeter_scale = max(output.perimeter, previous.perimeter, 1.0e-15)
            perimeter_difference = (
                abs(output.perimeter - previous.perimeter) / perimeter_scale
            )
            pair_scores.append(
                (
                    distance + perimeter_difference * perimeter_difference,
                    output_index,
                    previous_index,
                )
            )

    matched: list[BoundarySource | None] = [None] * len(output_openings)
    used_previous: set[int] = set()
    for _, output_index, previous_index in sorted(pair_scores):
        if matched[output_index] is not None or previous_index in used_previous:
            continue
        matched[output_index] = previous_sources[previous_index]
        used_previous.add(previous_index)
    return tuple(
        source if source is not None else BoundarySource.ORIGINAL_OPENING
        for source in matched
    )


class StudioSession(QObject):
    """Own the surface currently displayed by the application.

    A load is committed to the session only after import, summary calculation,
    and validation have all succeeded. Widgets therefore never observe a
    partially updated state.
    """

    source_changed = Signal(str)
    surface_changed = Signal(object)
    summary_changed = Signal(object)
    validation_changed = Signal(object)
    openings_changed = Signal(object)
    boundaries_changed = Signal(object)
    project_path_changed = Signal(object)
    dirty_changed = Signal(bool)
    cut_undo_available_changed = Signal(bool)
    remesh_undo_available_changed = Signal(bool)
    surface_remeshed = Signal(object)
    mesh_generated = Signal(object)
    cfd_setup_changed = Signal(object)
    cfd_result_changed = Signal(object)
    length_unit_changed = Signal(object)
    project_resource_warning = Signal(str)
    status_message = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.source_path: Path | None = None
        self.project_path: Path | None = None
        self.is_dirty = False
        self.surface: SurfaceModel | None = None
        self.summary: SurfaceSummary | None = None
        self.validation: SurfaceValidationReport | None = None
        self.cfd_setup = CfdSetup()
        self.volume_mesh_summary: GmshMeshSummary | None = None
        self.volume_mesh_reference: VolumeMeshReference | None = None
        self.cfd_result: CfdResultReference | None = None
        self.openings: tuple[OpeningLoop, ...] = ()
        self._opening_sources: tuple[BoundarySource, ...] = ()
        self._cut_undo_stack: list[CutUndoState] = []
        self._surface_before_remesh: SurfaceModel | None = None
        self._openings_before_remesh: tuple[OpeningLoop, ...] = ()
        self._opening_sources_before_remesh: tuple[BoundarySource, ...] = ()

    def _reconcile_cfd_setup(
        self, surface: SurfaceModel, *, reset: bool = False
    ) -> None:
        setup = CfdSetup() if reset else self.cfd_setup
        reconciled = setup.for_boundary_ids(surface.boundaries)
        if reconciled == self.cfd_setup:
            return
        self.cfd_setup = reconciled
        self.cfd_setup_changed.emit(reconciled)

    def _set_dirty(self, dirty: bool) -> None:
        dirty = bool(dirty)
        if dirty == self.is_dirty:
            return
        self.is_dirty = dirty
        self.dirty_changed.emit(dirty)

    def _invalidate_derived_state(self, *, clear_mesh: bool = True) -> None:
        """Drop mesh/result references made stale by a model edit."""

        if clear_mesh:
            self.volume_mesh_summary = None
            self.volume_mesh_reference = None
        had_result = self.cfd_result is not None
        self.cfd_result = None
        if had_result:
            self.cfd_result_changed.emit(None)

    def _opening_sources_for_project(self) -> tuple[BoundarySource, ...]:
        """Return provenance for every geometric opening in the saved surface."""

        if self.surface is None:
            return ()
        known_sources = {
            _opening_signature(self.surface, opening): source
            for opening, source in zip(
                self.openings,
                self._opening_sources,
                strict=True,
            )
        }
        return tuple(
            known_sources.get(
                _opening_signature(self.surface, opening),
                BoundarySource.ORIGINAL_OPENING,
            )
            for opening in detect_openings(self.surface)
        )

    def _clear_remesh_undo(self) -> None:
        had_undo = self._surface_before_remesh is not None
        self._surface_before_remesh = None
        self._openings_before_remesh = ()
        self._opening_sources_before_remesh = ()
        if had_undo:
            self.remesh_undo_available_changed.emit(False)

    def load_surface(self, path: str | Path, length_unit: str = "m") -> SurfaceModel:
        """Import a surface or Gmsh volume mesh and publish the session state."""

        source_path = Path(path).expanduser().resolve()
        imported_mesh: GmshMeshSummary | None = None
        loaders = {
            ".stl": _load_stl,
            ".ply": _load_ply,
        }
        suffix = source_path.suffix.lower()
        if suffix == ".msh":
            imported = _load_gmsh_mesh(source_path, length_unit)
            surface = imported.surface
            imported_mesh = imported.summary
        else:
            try:
                loader = loaders[suffix]
            except KeyError as error:
                raise ValueError(
                    f"unsupported geometry format "
                    f"'{source_path.suffix or '(none)'}'; "
                    "expected .stl, .ply, or .msh"
                ) from error
            surface = loader(source_path, length_unit=length_unit)
        summary = summarize_surface(surface)
        validation = validate_surface(surface)

        self.source_path = source_path
        self.project_path = None
        self.surface = surface
        self.summary = summary
        self.validation = validation
        self.cfd_setup = CfdSetup().for_boundary_ids(surface.boundaries)
        self.volume_mesh_summary = imported_mesh
        self.volume_mesh_reference = (
            VolumeMeshReference(imported_mesh.output_path)
            if imported_mesh is not None
            else None
        )
        self.cfd_result = None
        self.openings = ()
        self._opening_sources = ()
        self._cut_undo_stack.clear()
        self._surface_before_remesh = None
        self._openings_before_remesh = ()
        self._opening_sources_before_remesh = ()

        self.source_changed.emit(str(source_path))
        self.project_path_changed.emit(None)
        self.surface_changed.emit(surface)
        self.cfd_setup_changed.emit(self.cfd_setup)
        self.summary_changed.emit(summary)
        self.validation_changed.emit(validation)
        self.openings_changed.emit(self.openings)
        self.cut_undo_available_changed.emit(False)
        self.remesh_undo_available_changed.emit(False)
        if imported_mesh is not None:
            self.mesh_generated.emit(imported_mesh)
        self._set_dirty(True)
        if imported_mesh is None:
            self.status_message.emit(
                f"Loaded {source_path.name}: {summary.num_triangles:,} triangles"
            )
        else:
            self.status_message.emit(
                f"Loaded {source_path.name}: "
                f"{imported_mesh.num_tetrahedra:,} tetrahedra and "
                f"{len(surface.boundaries)} boundary tag(s)"
            )
        return surface

    def load_stl(self, path: str | Path, length_unit: str = "m") -> SurfaceModel:
        """Backward-compatible alias for :meth:`load_surface`."""

        return self.load_surface(path, length_unit)

    def set_length_unit(self, length_unit: str) -> SurfaceModel:
        """Reinterpret the current coordinates without resetting edited state."""

        if self.surface is None:
            raise RuntimeError("load a surface before changing its length unit")
        if self.surface.length_unit == length_unit:
            return self.surface

        surface = _with_length_unit(self.surface, length_unit)
        summary = summarize_surface(surface)
        self._cut_undo_stack = [
            (_with_length_unit(previous, length_unit), openings, opening_sources)
            for previous, openings, opening_sources in self._cut_undo_stack
        ]
        if self._surface_before_remesh is not None:
            self._surface_before_remesh = _with_length_unit(
                self._surface_before_remesh,
                length_unit,
            )

        self.surface = surface
        self.summary = summary
        self._invalidate_derived_state(clear_mesh=False)

        self.length_unit_changed.emit(surface)
        self.summary_changed.emit(summary)
        self._set_dirty(True)
        self.status_message.emit(f"Interpreting unchanged coordinates as {length_unit}")
        return surface

    def apply_plane_cut(
        self,
        origin: tuple[float, float, float],
        normal: tuple[float, float, float],
        *,
        keep_positive: bool = True,
    ) -> PlaneCutResult:
        """Apply a plane cut and append the previous state to undo history."""

        if self.surface is None:
            raise RuntimeError("load a surface before cutting")

        previous_surface = self.surface
        known_sources = {
            _opening_signature(previous_surface, opening): source
            for opening, source in zip(
                self.openings, self._opening_sources, strict=True
            )
        }
        previous_openings = detect_openings(previous_surface)
        previous_sources = {
            _opening_signature(previous_surface, opening): known_sources.get(
                _opening_signature(previous_surface, opening),
                BoundarySource.ORIGINAL_OPENING,
            )
            for opening in previous_openings
        }
        result = cut_surface_with_plane(
            previous_surface,
            origin,
            normal,
            keep_positive=keep_positive,
        )
        summary = summarize_surface(result.surface)
        self._invalidate_derived_state()

        self._cut_undo_stack.append(
            (previous_surface, self.openings, self._opening_sources)
        )
        self.surface = result.surface
        self._reconcile_cfd_setup(result.surface)
        self.summary = summary
        self.validation = result.validation
        self.openings = detect_openings(result.surface)
        self._opening_sources = tuple(
            previous_sources.get(
                _opening_signature(result.surface, opening),
                BoundarySource.CUT,
            )
            for opening in self.openings
        )
        self._clear_remesh_undo()

        self.surface_changed.emit(result.surface)
        self.summary_changed.emit(summary)
        self.validation_changed.emit(result.validation)
        self.openings_changed.emit(self.openings)
        self.cut_undo_available_changed.emit(True)
        self._set_dirty(True)
        fragments = (
            f"; discarded {result.num_discarded_components} disconnected fragment(s)"
            if result.num_discarded_components
            else ""
        )
        slivers = (
            f"; removed {result.num_discarded_degenerate_triangles} numerical sliver(s)"
            if result.num_discarded_degenerate_triangles
            else ""
        )
        self.status_message.emit(
            f"Cut surface: {result.output_num_triangles:,} triangles remain; "
            f"detected {len(self.openings)} opening(s){fragments}{slivers}"
        )
        return result

    def undo_plane_cut(self) -> SurfaceModel:
        """Restore the state before the last cut while retaining older history."""

        if not self._cut_undo_stack:
            raise RuntimeError("no plane cut is available to undo")

        surface, openings, opening_sources = self._cut_undo_stack.pop()
        summary = summarize_surface(surface)
        validation = validate_surface(surface)
        self._invalidate_derived_state()

        self.surface = surface
        self._reconcile_cfd_setup(surface)
        self.summary = summary
        self.validation = validation
        self.openings = openings
        self._opening_sources = opening_sources
        self._clear_remesh_undo()

        self.surface_changed.emit(surface)
        self.summary_changed.emit(summary)
        self.validation_changed.emit(validation)
        self.openings_changed.emit(self.openings)
        self.cut_undo_available_changed.emit(bool(self._cut_undo_stack))
        self._set_dirty(True)
        self.status_message.emit("Undid the last plane cut")
        return surface

    def load_ply(self, path: str | Path, length_unit: str = "m") -> SurfaceModel:
        """Load a PLY through the generic surface-import path."""

        return self.load_surface(path, length_unit)

    def detect_openings(self) -> tuple[OpeningLoop, ...]:
        """Find every closed boundary loop on the current surface."""

        if self.surface is None:
            raise RuntimeError("load a surface before detecting openings")
        known_sources = {
            _opening_signature(self.surface, opening): source
            for opening, source in zip(
                self.openings, self._opening_sources, strict=True
            )
        }
        openings = detect_openings(self.surface)
        self.openings = openings
        self._opening_sources = tuple(
            known_sources.get(
                _opening_signature(self.surface, opening),
                BoundarySource.ORIGINAL_OPENING,
            )
            for opening in openings
        )
        self.openings_changed.emit(openings)
        self.status_message.emit(f"Detected {len(openings)} opening(s)")
        return openings

    def cap_detected_openings(self) -> CapResult:
        """Cap all currently detected opening loops and publish the result."""

        if self.surface is None:
            raise RuntimeError("load a surface before capping openings")
        if not self.openings:
            raise RuntimeError("detect one or more openings before creating caps")

        result = cap_openings(
            self.surface,
            self.openings,
            boundary_sources=self._opening_sources,
        )
        summary = summarize_surface(result.surface)
        self._invalidate_derived_state()

        self.surface = result.surface
        self._reconcile_cfd_setup(result.surface)
        self.summary = summary
        self.validation = result.validation
        self.openings = ()
        self._opening_sources = ()
        self._clear_remesh_undo()

        self.surface_changed.emit(result.surface)
        self.summary_changed.emit(summary)
        self.validation_changed.emit(result.validation)
        self.openings_changed.emit(self.openings)
        self._set_dirty(True)
        self.status_message.emit(
            f"Created {len(result.created_boundary_ids)} cap boundary(ies)"
        )
        return result

    def remesh_surface(self, target_size: float | None = None) -> SurfaceRemeshResult:
        """Remesh the complete current surface and preserve boundary metadata."""

        if self.surface is None:
            raise RuntimeError("load a surface before remeshing")

        previous_surface = self.surface
        previous_session_openings = self.openings
        previous_session_sources = self._opening_sources
        known_sources = {
            _opening_signature(previous_surface, opening): source
            for opening, source in zip(
                previous_session_openings,
                previous_session_sources,
                strict=True,
            )
        }
        previous_openings = detect_openings(previous_surface)
        previous_sources = tuple(
            known_sources.get(
                _opening_signature(previous_surface, opening),
                BoundarySource.ORIGINAL_OPENING,
            )
            for opening in previous_openings
        )

        self.status_message.emit("Remeshing the complete surface…")
        result = _remesh_surface(previous_surface, target_size)
        summary = summarize_surface(result.surface)
        self._invalidate_derived_state()
        output_openings = detect_openings(result.surface)
        output_sources = _match_remeshed_opening_sources(
            previous_openings,
            previous_sources,
            output_openings,
        )

        self._surface_before_remesh = previous_surface
        self._openings_before_remesh = previous_session_openings
        self._opening_sources_before_remesh = previous_session_sources
        self.surface = result.surface
        self._reconcile_cfd_setup(result.surface)
        self.summary = summary
        self.validation = result.validation
        self.openings = output_openings
        self._opening_sources = output_sources

        self.surface_changed.emit(result.surface)
        self.summary_changed.emit(summary)
        self.validation_changed.emit(result.validation)
        self.openings_changed.emit(output_openings)
        self.remesh_undo_available_changed.emit(True)
        self.surface_remeshed.emit(result)
        self._set_dirty(True)
        self.status_message.emit(
            f"Remeshed surface: {result.input_num_triangles:,} → "
            f"{result.output_num_triangles:,} triangles at "
            f"target size {result.target_size:.6g} {result.surface.length_unit}"
        )
        return result

    def undo_surface_remesh(self) -> SurfaceModel:
        """Restore the surface that existed immediately before remeshing."""

        if self._surface_before_remesh is None:
            raise RuntimeError("no surface remesh is available to undo")

        surface = self._surface_before_remesh
        openings = self._openings_before_remesh
        opening_sources = self._opening_sources_before_remesh
        summary = summarize_surface(surface)
        validation = validate_surface(surface)
        self._invalidate_derived_state()

        self.surface = surface
        self._reconcile_cfd_setup(surface)
        self.summary = summary
        self.validation = validation
        self.openings = openings
        self._opening_sources = opening_sources
        self._surface_before_remesh = None
        self._openings_before_remesh = ()
        self._opening_sources_before_remesh = ()

        self.surface_changed.emit(surface)
        self.summary_changed.emit(summary)
        self.validation_changed.emit(validation)
        self.openings_changed.emit(openings)
        self.remesh_undo_available_changed.emit(False)
        self._set_dirty(True)
        self.status_message.emit("Undid the last surface remesh")
        return surface

    def update_boundary(self, boundary_id: int, name: str) -> Boundary:
        """Replace editable metadata while preserving the stable boundary ID."""

        if self.surface is None:
            raise RuntimeError("load a surface before editing boundaries")
        try:
            current = self.surface.boundaries[boundary_id]
        except KeyError as error:
            raise ValueError(f"unknown boundary ID: {boundary_id}") from error

        updated = Boundary(
            boundary_id=current.boundary_id,
            name=name,
            source=current.source,
            color=current.color,
        )
        boundaries = dict(self.surface.boundaries)
        boundaries[boundary_id] = updated
        surface = SurfaceModel(
            poly_data=self.surface.poly_data,
            boundaries=boundaries,
            length_unit=self.surface.length_unit,
        )

        self._invalidate_derived_state()
        self.surface = surface
        self.boundaries_changed.emit(surface)
        self._set_dirty(True)
        self.status_message.emit(f"Updated boundary {boundary_id} tag: {updated.name}")
        return updated

    def set_cfd_setup(self, setup: CfdSetup) -> None:
        """Replace project-owned CFD settings from the editor panel."""

        if self.surface is None:
            return
        reconciled = setup.for_boundary_ids(self.surface.boundaries)
        if reconciled == self.cfd_setup:
            return
        self._invalidate_derived_state(clear_mesh=False)
        self.cfd_setup = reconciled
        self._set_dirty(True)

    def save_project(self, path: str | Path) -> Path:
        """Persist the current edited surface and mark the session clean."""

        if self.surface is None:
            raise RuntimeError("load a surface before saving a project")
        project_path = _save_project(
            path,
            self.surface,
            self.source_path,
            self._opening_sources_for_project(),
            self.cfd_setup,
            volume_mesh=self.volume_mesh_reference,
            cfd_result=self.cfd_result,
        )
        self.project_path = project_path
        self.project_path_changed.emit(project_path)
        self._set_dirty(False)
        self.status_message.emit(f"Saved project to {project_path}")
        return project_path

    def load_project(self, path: str | Path) -> SurfaceModel:
        """Restore a saved project as a complete, clean session transition."""

        project_path = Path(path).expanduser().resolve()
        project = _load_project(project_path)
        surface = project.surface
        summary = summarize_surface(surface)
        validation = validate_surface(surface)
        openings = detect_openings(surface)
        if len(openings) != len(project.opening_sources):
            raise ValueError(
                "project opening metadata does not match the saved surface"
            )

        restored_mesh: GmshMeshSummary | None = None
        mesh_warning: str | None = None
        if project.volume_mesh is not None:
            try:
                imported = _load_gmsh_mesh(
                    project.volume_mesh.path,
                    surface.length_unit,
                )
                expected_names = {
                    boundary.name for boundary in surface.boundaries.values()
                }
                if set(imported.summary.boundary_physical_tags) != expected_names:
                    raise ValueError(
                        "saved volume-mesh boundary tags do not match the project"
                    )
                restored_mesh = imported.summary
            except Exception as error:
                mesh_warning = (
                    f"Saved volume mesh is unavailable: "
                    f"{project.volume_mesh.path} ({error})"
                )

        self.source_path = project.source_path
        self.project_path = project_path
        self.surface = surface
        self.summary = summary
        self.validation = validation
        self.cfd_setup = project.cfd_setup
        self.volume_mesh_summary = restored_mesh
        self.volume_mesh_reference = project.volume_mesh
        self.cfd_result = project.cfd_result
        self.openings = openings
        self._opening_sources = project.opening_sources
        self._cut_undo_stack.clear()
        self._surface_before_remesh = None
        self._openings_before_remesh = ()
        self._opening_sources_before_remesh = ()

        display_path = project.source_path or project_path
        self.source_changed.emit(str(display_path))
        self.project_path_changed.emit(project_path)
        self.surface_changed.emit(surface)
        self.cfd_setup_changed.emit(self.cfd_setup)
        self.summary_changed.emit(summary)
        self.validation_changed.emit(validation)
        self.openings_changed.emit(openings)
        self.cut_undo_available_changed.emit(False)
        self.remesh_undo_available_changed.emit(False)
        if restored_mesh is not None:
            self.mesh_generated.emit(restored_mesh)
        elif mesh_warning is not None:
            self.project_resource_warning.emit(mesh_warning)
        if self.cfd_result is not None:
            self.cfd_result_changed.emit(self.cfd_result)
        self._set_dirty(False)
        self.status_message.emit(f"Opened project {project_path.name}")
        return surface

    def generate_volume_mesh(
        self, output_path: str | Path, target_size: float | None = None
    ) -> GmshMeshSummary:
        """Generate a labeled tetrahedral mesh from the current surface."""

        if self.surface is None or self.validation is None:
            raise RuntimeError("load a surface before generating a mesh")
        if not self.validation.is_valid_for_meshing:
            raise RuntimeError(
                "resolve surface validation issues before generating a mesh"
            )

        self.status_message.emit("Generating volume mesh…")
        summary = _generate_mesh(
            self.surface,
            output_path,
            MeshOptions(target_size=target_size),
        )
        self.volume_mesh_summary = summary
        self.volume_mesh_reference = VolumeMeshReference(
            summary.output_path,
            target_size,
        )
        self._invalidate_derived_state(clear_mesh=False)
        self.mesh_generated.emit(summary)
        self._set_dirty(True)
        self.status_message.emit(
            f"Generated {summary.num_tetrahedra:,} tetrahedra at {summary.output_path}"
        )
        return summary

    def set_cfd_result(
        self,
        job_directory: str | Path,
        result_directory: str | Path,
        view: CfdResultViewState | None = None,
    ) -> CfdResultReference:
        """Associate one completed external CFD result with the project."""

        reference = CfdResultReference(
            job_directory=Path(job_directory),
            result_directory=Path(result_directory),
            view=view or CfdResultViewState(),
        )
        if reference == self.cfd_result:
            return reference
        self.cfd_result = reference
        self.cfd_result_changed.emit(reference)
        self._set_dirty(True)
        return reference

    def set_cfd_flow_result(
        self,
        flow_path: str | Path,
        view: CfdResultViewState | None = None,
    ) -> CfdResultReference:
        """Associate a directly opened XDMF trajectory with the project."""

        reference = CfdResultReference(
            job_directory=None,
            result_directory=None,
            view=view or CfdResultViewState(),
            flow_path=Path(flow_path),
        )
        if reference == self.cfd_result:
            return reference
        self.cfd_result = reference
        self.cfd_result_changed.emit(reference)
        self._set_dirty(True)
        return reference

    def update_cfd_result_view(self, view: CfdResultViewState) -> None:
        """Persist visualization controls for the associated CFD result."""

        if self.cfd_result is None or self.cfd_result.view == view:
            return
        self.cfd_result = CfdResultReference(
            job_directory=self.cfd_result.job_directory,
            result_directory=self.cfd_result.result_directory,
            view=view,
            flow_path=self.cfd_result.flow_path,
        )
        self._set_dirty(True)

    def clear_cfd_result(self) -> None:
        """Forget a stale result while retaining the current volume mesh."""

        if self.cfd_result is None:
            return
        self.cfd_result = None
        self.cfd_result_changed.emit(None)
        self._set_dirty(True)
