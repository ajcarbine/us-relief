"""Minimal TopoJSON decoder, independent of the `topojson` package.

The viewer and print pipeline read states.topojson; decoding it here (rather
than with the library that wrote it) means the tests check the file itself.
"""

from __future__ import annotations

import json
from pathlib import Path

import geopandas as gpd
import numpy as np
from shapely.geometry import MultiPolygon, Polygon


def _decode_arcs(topo: dict) -> list[np.ndarray]:
    arcs = topo["arcs"]
    tf = topo.get("transform")
    out = []
    for arc in arcs:
        a = np.asarray(arc, dtype=float)
        if tf:
            a = np.cumsum(a, axis=0) * tf["scale"] + tf["translate"]
        out.append(a)
    return out


def _ring(arc_ids: list[int], arcs: list[np.ndarray]) -> np.ndarray:
    pts = []
    for i in arc_ids:
        a = arcs[i] if i >= 0 else arcs[~i][::-1]
        pts.append(a if not pts else a[1:])  # consecutive arcs share an endpoint
    return np.concatenate(pts)


def _geometry(g: dict, arcs: list[np.ndarray]):
    if g["type"] == "Polygon":
        rings = [_ring(r, arcs) for r in g["arcs"]]
        return Polygon(rings[0], rings[1:])
    if g["type"] == "MultiPolygon":
        polys = []
        for p in g["arcs"]:
            rings = [_ring(r, arcs) for r in p]
            polys.append(Polygon(rings[0], rings[1:]))
        return MultiPolygon(polys)
    raise ValueError(f"unsupported geometry type {g['type']}")


def load_topology(path: Path) -> dict:
    with open(path) as f:
        return json.load(f)


def decode(topo: dict, object_name: str = "states", crs=None) -> gpd.GeoDataFrame:
    arcs = _decode_arcs(topo)
    obj = topo["objects"][object_name]
    rows, geoms = [], []
    for g in obj["geometries"]:
        rows.append(dict(g.get("properties", {})))
        geoms.append(_geometry(g, arcs))
    return gpd.GeoDataFrame(rows, geometry=geoms, crs=crs or topo.get("crs"))


def read_topojson(path: Path, object_name: str = "states") -> gpd.GeoDataFrame:
    return decode(load_topology(path), object_name)
