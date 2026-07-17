# femx-studio

Desktop GUI for femx surface preprocessing and mesh generation.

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

Run the test suite with `pytest` in the same environment. The femx integration
tests require the femx Python package to be installed separately.
