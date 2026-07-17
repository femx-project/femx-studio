# femx-studio

Desktop GUI for surface preprocessing and mesh generation.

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
