# femx-studio

Desktop GUI for vascular surface preprocessing, volume-mesh generation, and
forward CFD execution with femx-cfd.

See [CHANGELOG.md](CHANGELOG.md) for release history.

## Workflow

1. Open an STL/PLY surface or a tagged Gmsh volume mesh.
2. Cut and cap the vessel, edit boundary names, and remesh when needed.
3. Generate a tetrahedral volume mesh.
4. Assign CFD boundary conditions and solver settings.
5. Select a job directory and run femx-cfd.

The Geometry tree keeps the source and committed cut, cap, and remesh states.
Each state can be shown, hidden, or made active for subsequent operations.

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
v0.6.0:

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
