# femx-studio

Desktop GUI for surface preprocessing, volume-mesh generation, and forward CFD
execution with femx-cfd.

## CFD workflow

femx-studio keeps the Qt/VTK application process separate from the PETSc solver
process. The standard Conda environment includes femx-cfd, which Studio starts
as `femx-forward` through Qt's process API. They exchange portable `case.yaml`,
Gmsh, JSON, XDMF, and HDF5 files.

The standard environment puts `femx-forward` on `PATH`, so no separate CFD
environment is needed. Studio can also use a bundled `cfd-runtime` or an
executable selected once from `Settings > CFD Runtime…`. Then:

1. Load the surface and select the correct coordinate unit.
2. Detect and cap the required openings. Studio assigns stable internal IDs and
   editable tags such as `boundary_1`, `boundary_2`, and `boundary_3`.
3. Rename those tags in the `Boundaries` workspace when descriptive names are
   useful, then generate the volume mesh after the tag names are final.
4. Open the `CFD` workspace and assign a condition to every tag. Use `Velocity
   0` for fixed walls, one positive `Velocity` for the inlet, and `Pressure`
   for outlets.
5. Choose a new empty job directory, enter the physical and time-integration
   settings, and select `Run CFD`.

An existing Gmsh `.msh` volume mesh can be opened instead of steps 1–3. The
importer accepts first-order tetrahedra with exactly one physical volume and
requires every exterior CFD boundary to be a named Physical Surface. Those
Physical Surface names become the boundary tags shown by Studio. Renaming an
imported tag makes the imported mesh stale, so generate a replacement mesh
after such an edit. As with STL and PLY, select the coordinate length unit while
importing because MSH does not provide a reliable unit declaration.

Boundary tags describe geometry and do not imply CFD behavior. The project file
is the editable source of truth for tag names and CFD assignments. On each run,
Studio generates `case.yaml` as a self-contained snapshot for femx-cfd and
keeps it with the mesh and results so that the completed run can be reproduced.

The `Forward CFD` project object separates the workflow into focused property
pages: `Physics`, `Boundary Conditions`, `Solver`, `Run`, and `Results`.
The Run page summarizes mesh, setup, boundary, solver, and runtime readiness
before execution. Studio switches to Run while a job is active and to Results
after a flow result has been loaded.

The message drawer shows solver progress and diagnostics. A running job can be
canceled without terminating Studio. On completion, Studio validates the
result manifest and reads the final XDMF time level. The result view uses a
blue-to-red rainbow map for velocity magnitude by default and includes a
`m/s` color legend. The CFD properties can switch between magnitude and the
signed X, Y, or Z velocity components. The color legend can be dragged and
resized directly in the 3D view. Enable `Show interactive slice` to inspect an
internal section. The axis and position controls initialize the plane; drag
its 3D handle to translate or rotate it freely. `Smooth` resamples only the
current section onto a regular 2D grid for display; turn it off to inspect the
native tetrahedral cut.

Studio refuses to overwrite a nonempty CFD job directory. Choose a new
directory for each run so its input, status, and result files remain together.
The Solver page names the available backends explicitly. PETSc exposes its MPI
process count and a table of named options. ReSolve uses the GPU backend and has
an independent named-options table. These detailed settings are collapsed by
default; normal cases can leave their defaults unchanged.

## Development setup

Create and activate a dedicated Conda environment:

```bash
conda env create --file environment.yml
conda activate femx-studio
```

This installs the Qt/VTK application dependencies together with the PETSc,
femx, and femx-cfd runtime, and may take several minutes. Configure GitHub SSH
access first because the tagged femx-cfd source is fetched over SSH.

Install and run femx-studio:

```bash
python -m pip install --no-deps -e .
femx-studio
```

Lint the Python sources and run the test suite in the same environment:

```bash
ruff check studio tests
pytest
```

The optional cross-project test runs a Studio-generated 3D mesh through the
`femx-forward` command in the same Conda environment:

```bash
FEMX_CFD_RUNTIME="$CONDA_PREFIX" pytest \
  tests/integration/test_cfd_forward_workflow.py
```
