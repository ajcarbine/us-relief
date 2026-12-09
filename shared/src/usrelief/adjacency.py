"""Build shared/build/adjacency.json from states.topojson and print_states.topojson.

The coloring has to hold for both geometries, so a pair counts if it is
adjacent in either (today they agree).

Two states are neighbors when they share a border of positive length. In
DE-9IM terms: interiors disjoint and boundaries meeting in a 1-D set
(pattern F***1****). Point contact (Four Corners) is dimension 0, so it does
not count.
"""

from __future__ import annotations

import json
from pathlib import Path

import geopandas as gpd
import shapely

from .config import BUILD_DIR
from .topo import read_topojson
from .topology import PRINT_TOPO_PATH, TOPO_PATH

ADJ_PATH = BUILD_DIR / "adjacency.json"
TOUCH_ALONG_LINE = "F***1****"


def adjacency(gdf: gpd.GeoDataFrame, key: str = "postal") -> dict[tuple[str, str], float]:
    """{(a, b): shared border length} for every neighbor pair, a < b."""
    geoms = gdf.geometry.values
    names = gdf[key].tolist()
    tree = shapely.STRtree(geoms)
    pairs = {}
    for i, j in zip(*tree.query(geoms, predicate="touches")):
        if i >= j:
            continue
        if shapely.relate_pattern(geoms[i], geoms[j], TOUCH_ALONG_LINE):
            length = shapely.length(shapely.intersection(geoms[i].boundary, geoms[j].boundary))
            if length > 0:
                pairs[tuple(sorted((names[i], names[j])))] = float(length)
    return dict(sorted(pairs.items()))


def build(paths: tuple[Path, ...] = (TOPO_PATH, PRINT_TOPO_PATH)) -> Path:
    per_file = [adjacency(read_topojson(p)) for p in paths]
    pairs: dict[tuple[str, str], float] = {}
    for d in per_file:
        for k, L in d.items():
            pairs[k] = min(L, pairs.get(k, L))
    pairs = dict(sorted(pairs.items()))
    only = {p.name: sorted("-".join(k) for k in set(pairs) - set(d)) for p, d in zip(paths, per_file)}
    states = sorted(read_topojson(paths[0]).postal)
    neighbors = {s: [] for s in states}
    for a, b in pairs:
        neighbors[a].append(b)
        neighbors[b].append(a)
    out = {
        "rule": "shared border of positive length; point contact excluded; "
                "union over states.topojson and print_states.topojson",
        "missing_from": only,
        "n_states": len(neighbors),
        "n_pairs": len(pairs),
        "pairs": [{"a": a, "b": b, "shared_km": round(L / 1000, 2)} for (a, b), L in pairs.items()],
        "neighbors": {k: sorted(v) for k, v in neighbors.items()},
    }
    ADJ_PATH.write_text(json.dumps(out, indent=1))
    print(f"adjacency.json: {len(pairs)} neighbor pairs among {len(neighbors)} states"
          + "".join(f"; not in {k}: {v}" for k, v in only.items() if v))
    return ADJ_PATH


def load_neighbors(path: Path = ADJ_PATH) -> dict[str, list[str]]:
    return json.loads(path.read_text())["neighbors"]
