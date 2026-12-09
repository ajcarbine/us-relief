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

`shared/README.md` describes each output. `viewer/` and `print/` come next.

## License

MIT; see `LICENSE`.
