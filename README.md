# femx-studio

Python GUI for femx preprocessing and analysis workflows.

## Run the application

```bash
conda activate my-env
python -m femx_studio
```

The editable install also provides the `femx-studio` command.

The current GUI can load and validate an STL or PLY surface, detect existing
opening loops, create interactive plane-cut previews, retain either side of a
cut, and create separately labeled cap boundaries. Plane cuts can be undone,
and cap names and semantic types can then be edited from the boundary table.
Caps are locally remeshed with fixed rim edges and interior triangles sized to
match the adjacent surface mesh. The complete prepared surface can then be
remeshed at an automatic or user-selected target edge size; wall and cap
boundary labels are retained, and the operation can be undone.
The View menu can overlay triangle edges on the shaded surface, while the
Surface Mesh display properties adjust their width for dense or coarse meshes.
The workspace separates Model and Mesh workflows across the top while keeping
project data in a shared hierarchy on the left, a central 3D view, and
contextual properties on the right. The project hierarchy tracks the source
surface, named boundaries, surface mesh, and generated volume mesh. A
collapsible message drawer retains processing and validation feedback.
Once validation passes, the GUI can generate a labeled Gmsh tetrahedral mesh
with an automatic or user-selected target element size.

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
