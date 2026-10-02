# Changelog

All notable changes to femx-studio are documented in this file.

## Unreleased

- Added independent project-tree workspaces so multiple geometries or projects
  can remain open and be switched without discarding their editing state.
- Added multi-file geometry import and workspace closing from the project tree.
- Added simultaneous rendering for checked geometry layers across workspaces
  and per-workspace surface opacity controls retained while switching.
- Added hover-highlighted, selectable plane-cut intersection contours so a cut
  can be limited to chosen vessel branches while unselected intersections
  remain connected.
- Simplified the pre-1.0 project format to current Geometry history only. Studio
  now rejects older project formats instead of carrying development migrations.
- Removed unused compatibility aliases for surface loading, source activation,
  themes, CFD setup types, and legacy solver-option representations.
- Changed the default application and 3D-view theme from dark to light while
  preserving each user's saved theme selection.
- Fixed Qt/VTK shutdown so closing Studio releases render resources and GUI
  tests do not progressively slow down in the same process.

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
