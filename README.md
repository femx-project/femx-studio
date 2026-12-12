# femx-studio

Desktop GUI for vascular surface preprocessing, volume-mesh generation, and
forward CFD execution with femx-cfd.

![Screenshot of the femx-studio GUI](docs/images/femx-studio-gui.png)

## Workflow

1. Open one or more STL/PLY surfaces or tagged Gmsh volume meshes.
2. Cut and cap the vessel, edit boundary names, and remesh when needed.
3. Generate a tetrahedral volume mesh.
4. Assign CFD boundary conditions and solver settings.
5. Select a job directory and run femx-cfd.

## Development setup

Create the tested Conda environment, which includes femx v0.9.1 and femx-cfd
v0.6.3:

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
