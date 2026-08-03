# femx-studio

Desktop GUI for surface preprocessing, volume-mesh generation, and forward CFD
execution with femx-cfd.

## CFD workflow

femx-studio keeps the Qt/VTK application process separate from the PETSc solver
process. The standard Conda environment includes femx-cfd, which Studio starts
as `femx-cfd run` through Qt's process API. They exchange portable `case.yaml`,
Gmsh, JSON, XDMF, and HDF5 files.

The standard environment puts `femx-cfd` on `PATH`, so no separate CFD
environment is needed. Studio can also use a bundled `cfd-runtime` or an
executable selected once from `Settings > CFD Runtime…`. Then:

1. Load the surface and confirm the coordinate unit, which defaults to meters.
   If it was selected incorrectly, change it in the Import properties; Studio
   keeps the edited geometry, boundary tags, volume mesh, and CFD setup.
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
after such an edit. As with STL and PLY, confirm the coordinate length unit
because MSH does not provide a reliable unit declaration. Changing only this
unit reinterprets the unchanged coordinates and invalidates any displayed CFD
result, without reloading the model or resetting its CFD setup.

`Surface Remesh` treats the requested size as the preferred Gmsh sizing target,
with its sizing field limited to 90% through 100% of that value. Gmsh smoothing
during surface generation and a final node-relocation pass reduce stretched
triangles without adding a separate smoothing implementation. Studio applies
three generation-time smoothing passes and three node-relocation passes.

Boundary tags describe geometry and do not imply CFD behavior. The project file
is the editable source of truth for tag names and CFD assignments. On each run,
Studio generates `case.yaml` as a self-contained snapshot for femx-cfd and
keeps it with the mesh and results so that the completed run can be reproduced.

The project also records the current volume mesh, its target-size option, and a
completed CFD job/result using paths relative to the `.femxstudio` file. Reopen
the project to restore the mesh, result time series, velocity component, color
range, selected time step, and slice controls. Keep the project, `mesh`, and
`cfd` directories together when moving a case to another computer. If an
external file is missing, Studio still opens the edited surface and CFD setup,
marks the missing item in the project tree, and reports its expected path.
Generating a mesh, completing CFD, or changing a restored result view marks the
project as modified; save the project again to retain that association or view.

New projects archive a linear `Geometry` history containing `Source` and every
committed cut, cap, or remesh state. A checkbox shows or hides each
state as a viewer layer; `[Active]` identifies the state used by subsequent
operations. Select another entry and choose `Set as Active` to inspect or resume
from it without removing later states. If a new shape operation starts from an
older entry, Studio confirms before replacing its later history. Mesh and CFD
references remain associated with the Geometry revision that produced them,
and external files are never deleted by a history change. Older project formats
still open and are promoted to a one- or two-entry Geometry history when needed.
Right-click a Geometry entry to activate it or delete it with every later
Geometry state and associated project-owned Mesh/CFD reference. Deleting Source
returns Studio to its empty state. These actions never delete external geometry,
`.msh`, XDMF/HDF5, or CFD run-directory files.

`File > Open CFD Result…` can also open a femx-cfd `.xdmf`/`.xmf`
trajectory directly, without `status.json` or `result.json`. Studio expects nodal
`velocity` data and treats the flow coordinates as meters. Keep every HDF5 file
referenced by the XDMF beside it (or at its recorded relative path). When a
surface/project is already open, saving the project records the direct XDMF
path and the current result-view controls; it does not infer CFD boundary or
solver settings from the result file.

The `CFD` project object separates the workflow into focused property pages:
`Physics`, `Boundary Conditions`, `Solver`, `Run`, and `Results`.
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
native tetrahedral cut. Loading a CFD result unchecks the active Geometry layer
so the velocity field is unobstructed. The result's project-tree checkbox can
then show or hide the flow independently without unloading it.

For a nonempty recognized femx-studio CFD job directory, Studio offers only
`Replace` and `Cancel`; replacement is never enabled for an unrelated directory.
Keep each run's input, status, and result files together.
The Solver page names the available backends explicitly. PETSc exposes its MPI
process count and a table of named options. ReSolve uses the GPU backend and has
an independent named-options table. These detailed settings are collapsed by
default; normal cases can leave their defaults unchanged.

## Development setup

Create and activate the tested Conda environment. It installs femx v0.9.0 and
femx-cfd v0.5.4 from their released tags:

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
`femx-cfd run` command in the same Conda environment:

```bash
FEMX_CFD_RUNTIME="$CONDA_PREFIX" pytest \
  tests/integration/test_cfd_forward_workflow.py
```
