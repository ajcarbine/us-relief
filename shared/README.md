# shared/

Data and code used by both `viewer/` and `print/`. Settings live in `config.toml`.

```bash
uv run build-shared        # fetch (if needed) + build everything below
uv run fetch-boundaries    # only the Census download (--force to re-fetch)
uv run pytest              # checks on the built outputs
uv run build-viewer        # convert outputs + config for viewer/ (viewer/data/)
uv run fetch-elevation     # Terrarium tiles (data/terrarium/) -> build/elevation.npz
```

Outputs in `build/` (gitignored, rebuild any time):

| file | contents |
|---|---|
| `states.topojson` | **viewer**: included states with real geography (all islands), EPSG:5070 metres, object `states`, properties `postal`, `name`, `fips`; shared arcs so neighbors' borders are identical |
| `print_states.topojson` | **print**: same borders, but parts narrower than `min_feature_mm` dropped and the `[print.parts]` fixups applied (drop / merge into neighbor / bridge to mainland) |
| `print_parts.json` / `.geojson` | every print edit: dropped parts, merged parts, and bridge strips (the print pipeline should hold bridges at base thickness) |
| `adjacency.json` | neighbor pairs (shared border of positive length) with shared length in km, plus a neighbor list per state; union over both files |
| `colors.json` | palette index and name per state; balanced 4-coloring |
| `preview.png` | 2D sanity-check map |
| `elevation.npz` | elevation in metres on a 1 km EPSG:5070 grid (`usrelief.elevation.Grid`), from AWS Terrain Tiles at zoom 7 |

Read either file in Python with `usrelief.topo.read_topojson`.

If a scale or `min_feature_mm` change makes a new part narrow that borders
another state, the build stops and lists it; add a fixup for it in
`[print.parts]` of `config.toml`.
