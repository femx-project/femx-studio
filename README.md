# femx-studio

Python GUI for femx preprocessing and analysis workflows.

The first implementation target is a vascular preprocessing workflow that
turns a labeled, watertight surface into a Gmsh tetrahedral mesh with named
physical boundaries.

## Development environment

```bash
conda activate my-env
python -m pip install --no-deps -e .
```

The conda environment supplies the native Qt, VTK and Gmsh dependencies. The
femx Python package must also be installed in the same environment.

## Tests

```bash
conda activate my-env
pytest
```

The initial integration test covers the vertical slice from a labeled VTK
surface through Gmsh volume generation to loading the result with femx.
