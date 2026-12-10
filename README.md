# US Relief

An interactive 3D relief map of the US (`viewer/`) and a set of 3D-printable,
four-colored, puzzle-fit state pieces (`print/`). Both build on shared data in `shared/`.

## Getting started

Needs [uv](https://docs.astral.sh/uv/). Build the shared data (state boundaries,
neighbors, and a four-coloring) and run its tests:

```bash
uv run build-shared
uv run pytest
```

`shared/README.md` describes each output.

The 3D viewer (see `viewer/README.md`):

```bash
uv run build-viewer
python3 -m http.server 8000 --directory viewer   # then open http://localhost:8000
```

3D-printable pieces (see `print/README.md`); whole states are in progress, the
test-print kit works:

```bash
uv run fetch-elevation
uv run print-test-kit      # print/out/test_kit/
```

## License

MIT; see `LICENSE`.
