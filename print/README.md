# print/

Turns the shared state geometry and elevation into 3D-printable STL pieces.
Settings live in `shared/config.toml` (`[scale]`, `[elevation]`, `[print]`).

```bash
uv run build-shared        # state geometry, colors (shared/build/)
uv run fetch-elevation     # Terrarium tiles -> shared/build/elevation.npz (re-runnable)
uv run print-test-kit      # border coupons -> print/out/test_kit/
uv run slice-test-kit      # G-code per plate -> print/out/test_kit/gcode/
```

## How a piece is made

Print millimetres are EPSG:5070 metres / scale × 1000, with no offset, so the
heightfield grid (every `mesh_step_mm`, 0.4 mm) is the same for every piece and
neighbors get identical heights along shared borders. A piece is the
intersection (manifold3d) of:

- a closed heightfield block over the footprint's bounding box: terrain on top,
  flat bottom at z = 0;
- the state's footprint, inset by half of `fit_clearance_mm`, extruded upward.

The top surface is `base_thickness_mm` plus the relief (`usrelief.relief`, linear
for now; the nonlinear model is issue #7). The label (postal code, plus the
variant for test coupons) is cut `label_depth_mm` into the bottom, mirrored so it
reads correctly when the piece is turned over. Output is binary STL, flat
bottom on the bed at z = 0.

Elevation is AWS Terrain Tiles (Terrarium) at zoom 7, resampled once to a 1 km
EPSG:5070 grid and box-averaged to the mesh step. At 1 km, peaks come out a few
hundred metres low (Whitney ~3,970 m vs 4,421 m), which is still finer than a nozzle
width at 1:5.5M.

## Test-print kit

`[[print.test_kit]]` sets in config. Each crops a square window from the listed
states and prints one interlocking piece per state per variant:

- `relief`: CO and UT at 10×, 20× and 30×, clearance 0.2 mm;
- `fit`: the same at 20× with clearance 0.1 and 0.3 mm.

Files are `<set>_<ex>x_c<clearance>_<STATE>_<color>.stl`. `manifest.json` lists
size, height, volume, solid-PLA grams, watertightness and the gap between the
pair; `preview.png` renders each pair.

## Slicing

`uv run slice-test-kit` runs OrcaSlicer's command line. It looks for `$ORCA_SLICER`,
`orca-slicer` on PATH, `~/Applications/OrcaSlicer*.AppImage`, then
`/Applications/OrcaSlicer.app`. The CLI can't read the app's packed system
presets, so the presets named in `[print.slicer]` (Neptune 3 Pro 0.4 nozzle,
0.12 mm Fine, Generic PLA Matte) are fetched from OrcaSlicer's source at the
configured version into `shared/data/orca/`, flattened, and `overrides` applied.
Each plate is one test set in one color: `<set>_<color>.gcode`, plus a `.3mf`
project to open in the OrcaSlicer GUI, and `slices.json` with time and grams.
