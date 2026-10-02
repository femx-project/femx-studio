# femx-studio

Desktop GUI for vascular surface preprocessing, volume-mesh generation, and
forward CFD execution with femx-cfd.

See [CHANGELOG.md](CHANGELOG.md) for release history.

## Workflow

1. Open one or more STL/PLY surfaces or tagged Gmsh volume meshes.
2. Cut and cap the vessel, edit boundary names, and remesh when needed.
3. Generate a tetrahedral volume mesh.
4. Assign CFD boundary conditions and solver settings.
5. Select a job directory and run femx-cfd.

When a cut plane crosses the surface more than once, Studio highlights each
connected intersection contour. Click contours in the 3D view to choose which
ones become cuts; a hovered contour changes color, and unselected intersections
remain joined. The Cut Plane panel also provides **Select all** and **Clear**
controls.

The Geometry tree keeps the source and committed cut, cap, and remesh states.
Each state can be shown, hidden, or made active for subsequent operations.

Each imported geometry or opened project has an independent workspace at the
top level of the project tree. Select any item below a workspace to switch its
geometry, properties, mesh, and CFD state into the editor. **Open Mesh** accepts
multiple files, and a workspace can be closed from its context menu.
Checked Geometry items from every workspace are rendered together in the 3D
view. Ctrl/Shift-select items from multiple workspaces before changing
Display **Opacity** to adjust them together; select one workspace to set its
opacity independently.

Studio can also open a femx-cfd XDMF/XMF result directly. Keep any referenced
HDF5 files at the paths recorded by the XDMF file.

## Projects

`.femxstudio` projects save the editable geometry history, boundary tags, CFD
setup, and references to generated meshes and results. Paths are stored relative
to the project when possible, so keep the project and its mesh and CFD folders
together when moving a case.

Deleting project history never deletes the original geometry, mesh, XDMF/HDF5,
or CFD job-directory files.

## Development setup

Create the tested Conda environment, which includes femx v0.9.0 and femx-cfd
v0.6.2:

```bash
conda env create --file environment.yml
conda activate femx-studio
```

Install and run Studio:

```bash
python -m pip install --no-deps -e .
femx-studio
```

Run lint and tests:

```bash
ruff check studio tests
pytest
```

The optional cross-project test runs a generated mesh through femx-cfd:

```bash
FEMX_CFD_RUNTIME="$CONDA_PREFIX" pytest \
  tests/integration/test_cfd_forward_workflow.py
```
