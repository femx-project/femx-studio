# femx-studio

Desktop GUI for surface preprocessing, volume-mesh generation, and forward CFD
execution with femx-cfd.

## CFD workflow

femx-studio keeps the Qt/VTK environment separate from PETSc and femx-cfd. It
starts `femx-forward` through Qt's process API and exchanges portable
`case.yaml`, Gmsh, JSON, XDMF, and HDF5 files.

Prepare a Conda environment named `femx-cfd` by following the femx-cfd setup
instructions. Then, in Studio:

1. Load the surface and select the correct coordinate unit.
2. Classify exactly one boundary as `inlet`, at least one as `outlet`, and the
   vessel surface as `wall`.
3. Generate the volume mesh after the boundary names and types are final.
4. Open the `CFD` workspace, choose a new empty job directory, and enter the
   physical and time-integration settings.
5. Confirm the Conda environment name and select `Run CFD`.

The message drawer shows solver progress and diagnostics. A running job can be
canceled without terminating Studio. On completion, Studio validates the
result manifest, reads the final XDMF time level, and displays velocity
magnitude in the surface coordinate unit.

Studio refuses to overwrite a nonempty CFD job directory. Choose a new
directory for each run so its input, status, and result files remain together.

## Development setup

Create and activate a dedicated Conda environment:

```bash
conda env create --file environment.yml
conda activate femx-studio
```

This may take several minutes.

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

The optional cross-project test runs a Studio-generated 3D mesh through an
installed `femx-forward` command:

```bash
FEMX_CFD_CONDA_ENV=femx-cfd pytest \
  tests/integration/test_cfd_forward_workflow.py
```
