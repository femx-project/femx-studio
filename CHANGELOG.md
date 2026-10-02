# Changelog

All notable changes to femx-studio are documented in this file.

## Unreleased

## v0.3.0

- Added multi-workspace editing with multi-file import and per-workspace display
  controls.
- Added selectable plane-cut intersections for cutting chosen vessel branches.
- Removed pre-1.0 project migrations and unused compatibility APIs. Studio now
  supports only the current project format.
- Changed the default application and 3D-view theme from dark to light.

## v0.2.4

- Updated the tested femx-cfd runtime to v0.6.2.

## v0.2.3

- Rendered multi-boundary surfaces as constant-color boundary blocks, avoiding
  OpenGL cell-color buffer limits after creating caps on large surfaces.

## v0.2.2

- Rendered single-boundary surfaces with one uniform actor color instead of a
  per-cell color buffer, avoiding OpenGL texture-buffer limits on large input
  surfaces and software renderers.

## v0.2.1

- Updated the tested femx-cfd runtime to v0.6.0.

## v0.2.0

- Added forward CFD setup, execution, and result visualization through
  femx-cfd.
- Added tagged Gmsh volume-mesh import and direct XDMF/XMF result loading.
- Added Geometry history for viewing, activating, and deleting cut, cap, and
  remesh revisions.
- Saved and restored volume meshes, CFD settings, results, and visualization
  state in `.femxstudio` projects.
- Changed the default coordinate unit to meters and allowed unit changes
  without discarding geometry edits or CFD setup.
- Improved surface-remesh quality and refined the mesh and CFD visualization
  controls.

## v0.1.0 

- Initial release with vascular surface import, validation, cutting, capping,
  surface remeshing, volume-mesh generation, project save/restore, and the Qt/
  VTK desktop interface.
