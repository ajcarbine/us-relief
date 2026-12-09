"""Build viewer/data/: what the web viewer reads from the shared layer.

The viewer is a static page and can't read TOML or EPSG:5070 TopoJSON, so this
converts the shared outputs once:

  viewer/data/states.geojson  real geography (states.topojson) in WGS84, each
                              state carrying its palette index and hex color
  viewer/data/mask.geojson    everything outside the included states, so print
                              preview can hide what won't be printed
  viewer/data/config.json     the config values the viewer uses (palette,
                              print exaggeration, scale, included states)

Re-run after `build-shared` or after editing shared/config.toml. Nothing here
is configuration of its own: every value comes from config.toml or shared/build.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import shapely

from .coloring import COLORS_PATH
from .config import REPO_ROOT, Config
from .topo import read_topojson
from .topology import TOPO_PATH

VIEWER_DATA = REPO_ROOT / "viewer" / "data"
STATES_GEOJSON = VIEWER_DATA / "states.geojson"
MASK_GEOJSON = VIEWER_DATA / "mask.geojson"
CONFIG_JSON = VIEWER_DATA / "config.json"

DECIMALS = 5  # ~1 m; the source is simplified to ~1.8 km


def _need(path: Path) -> Path:
    if not path.exists():
        sys.exit(f"{path} is missing: run `uv run build-shared` first")
    return path


def states_geojson(cfg: Config) -> dict:
    gdf = read_topojson(_need(TOPO_PATH)).set_crs(cfg.crs, allow_override=True)
    colors = json.loads(_need(COLORS_PATH).read_text())["colors"]
    missing = sorted(set(gdf.postal) - set(colors))
    if missing:
        sys.exit(f"no color for {missing}: colors.json is stale, re-run build-shared")
    gdf = gdf.to_crs("EPSG:4326")
    geoms = shapely.transform(gdf.geometry.values, lambda xy: np.round(xy, DECIMALS))
    features = []
    for row, geom in zip(gdf.itertuples(), geoms):
        idx = colors[row.postal]["index"]
        features.append({
            "type": "Feature",
            "properties": {
                "postal": row.postal,
                "name": row.name,
                "fips": row.fips,
                "color_index": idx,
                "color": cfg.palette[idx]["hex"],
            },
            "geometry": shapely.geometry.mapping(geom),
        })
    return {"type": "FeatureCollection", "features": features}


def mask_geojson(states: dict) -> dict:
    """The world (Web Mercator latitude range) minus the union of the states."""
    land = shapely.union_all([shapely.geometry.shape(f["geometry"]) for f in states["features"]])
    world = shapely.box(-180.0, -85.06, 180.0, 85.06)
    geom = shapely.transform(world.difference(land), lambda xy: np.round(xy, DECIMALS))
    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {}, "geometry": shapely.geometry.mapping(geom)}]}


def viewer_config(cfg: Config) -> dict:
    return {
        "source": "generated from shared/config.toml by `uv run build-viewer`",
        "included": cfg.included,
        "scale_denominator": cfg.scale_denominator,
        "vertical_exaggeration": float(cfg.raw["scale"]["vertical_exaggeration"]),
        "palette": [
            {"name": p["name"], "filament": p["filament"], "hex": p["hex"]}
            for p in cfg.palette
        ],
    }


def build(cfg: Config) -> list[Path]:
    VIEWER_DATA.mkdir(parents=True, exist_ok=True)
    gj = states_geojson(cfg)
    STATES_GEOJSON.write_text(json.dumps(gj, separators=(",", ":")))
    MASK_GEOJSON.write_text(json.dumps(mask_geojson(gj), separators=(",", ":")))
    CONFIG_JSON.write_text(json.dumps(viewer_config(cfg), indent=1))
    kb = STATES_GEOJSON.stat().st_size / 1024
    print(f"viewer/data: {len(gj['features'])} states ({kb:.0f} KB), mask.geojson, config.json")
    return [STATES_GEOJSON, MASK_GEOJSON, CONFIG_JSON]


def main() -> None:
    build(Config.load())


if __name__ == "__main__":
    main()
