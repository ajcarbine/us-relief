"""Build shared/build/states.topojson (viewer) and print_states.topojson (print).

Both start from the same simplification: load the Census states, keep the
included ones, project, merge features per config (DC -> MD), and simplify all
states together on a shared-arc topology so neighbors keep identical borders.

states.topojson is that result: the real geography, every island included.

print_states.topojson derives from it by whole-part edits only: parts narrower
than print.min_feature_mm are dropped (islands) or handled by an explicit fixup
in config (drop, merge into a neighbor, or bridge to the state's mainland).
Because those edits reuse the simplified coordinates, print borders are the
viewer's borders, and neighbors still match exactly.
"""

from __future__ import annotations

import json
from pathlib import Path

import geopandas as gpd
import numpy as np
import shapely
import topojson as tp
from pyproj import Transformer
from shapely.geometry import LineString, MultiPolygon, Point, Polygon
from shapely.ops import unary_union

from .config import BUILD_DIR, Config
from .topo import decode

TOPO_PATH = BUILD_DIR / "states.topojson"
PRINT_TOPO_PATH = BUILD_DIR / "print_states.topojson"
PARTS_PATH = BUILD_DIR / "print_parts.geojson"
PARTS_JSON = BUILD_DIR / "print_parts.json"

TOUCH_ALONG_LINE = "F***1****"
FIXUP_MATCH_M = 5_000.0


class FixupError(ValueError):
    pass


def load_raw(cfg: Config) -> gpd.GeoDataFrame:
    """Included states plus merge sources, projected, unsimplified."""
    gdf = gpd.read_file(f"zip://{cfg.boundary_zip}")
    wanted = set(cfg.included) | set(cfg.merge)
    missing = wanted - set(gdf.STUSPS)
    if missing:
        raise ValueError(f"not in boundary file: {sorted(missing)}")
    gdf = gdf[gdf.STUSPS.isin(wanted)].to_crs(cfg.crs)
    gdf = gdf.rename(columns={"STUSPS": "postal", "NAME": "name", "STATEFP": "fips"})
    return gdf[["postal", "name", "fips", "geometry"]].reset_index(drop=True)


def apply_merges(gdf: gpd.GeoDataFrame, merge: dict[str, str]) -> gpd.GeoDataFrame:
    gdf = gdf.set_index("postal")
    for src, dst in merge.items():
        gdf.loc[dst, "geometry"] = unary_union([gdf.loc[dst, "geometry"], gdf.loc[src, "geometry"]])
        gdf = gdf.drop(src)
    return gdf.reset_index().sort_values("postal").reset_index(drop=True)


def part_width(geoms, tolerance: float = 50.0) -> np.ndarray:
    """Diameter of the largest inscribed circle: the widest a part gets."""
    return 2.0 * shapely.length(shapely.maximum_inscribed_circle(geoms, tolerance=tolerance))


def to_topology(states: gpd.GeoDataFrame, tolerance: float | None) -> dict:
    topo = tp.Topology(
        states[["postal", "name", "fips", "geometry"]],
        object_name="states",
        prequantize=False,
        topology=True,
        toposimplify=tolerance if tolerance else False,
        simplify_algorithm="dp",
        prevent_oversimplify=True,
    )
    return json.loads(topo.to_json())


# -- print geometry ------------------------------------------------------------

def _polys(g) -> list[Polygon]:
    if g is None or g.is_empty:
        return []
    return list(g.geoms) if isinstance(g, MultiPolygon) else [g]


def _bridge_strip(part: Polygon, target: Polygon, width: float, avoid, clearance: float) -> Polygon:
    """Straight strip across the shortest gap from part to target.

    Extended half a width into both shapes so it meets ragged coasts, then
    clipped back from every other state by the fit clearance.
    """
    c = np.asarray(shapely.shortest_line(part, target).coords)
    d = c[1] - c[0]
    gap = float(np.hypot(*d))
    u = d / gap if gap else np.array([1.0, 0.0])
    strip = LineString([c[0] - u * width / 2, c[1] + u * width / 2]).buffer(
        width / 2, cap_style="flat")
    if avoid is not None and not avoid.is_empty:
        strip = strip.difference(avoid.buffer(clearance))
    return strip


def _fill_new_holes(new, old) -> Polygon | MultiPolygon:
    """Drop interior rings that the union created (water pockets under a strip)."""
    old_holes = {tuple(map(tuple, r.coords)) for p in _polys(old) for r in p.interiors}
    out = []
    for p in _polys(new):
        keep = [r for r in p.interiors if tuple(map(tuple, r.coords)) in old_holes]
        out.append(Polygon(p.exterior, keep))
    return out[0] if len(out) == 1 else MultiPolygon(out)


def make_print_geometry(viewer: gpd.GeoDataFrame, cfg: Config):
    """Apply the min-feature rule and config fixups. Returns (states, log)."""
    to_xy = Transformer.from_crs("EPSG:4326", cfg.crs, always_xy=True)
    geom = dict(zip(viewer.postal, viewer.geometry))
    min_w = cfg.min_feature_m

    parts = viewer[["postal", "geometry"]].explode(index_parts=False).reset_index(drop=True)
    parts["width_m"] = part_width(parts.geometry.values)
    narrow = parts[parts.width_m < min_w].copy()
    # "Borders a state" means a wide part of it. Narrow parts touching only each
    # other (Smith Island, split by the MD-VA line) are an island group.
    wide = parts[parts.width_m >= min_w].dissolve(by="postal").geometry.to_dict()
    narrow["borders"] = [
        [pc for pc, g in wide.items()
         if pc != p.postal and shapely.relate_pattern(p.geometry, g, TOUCH_ALONG_LINE)]
        for p in narrow.itertuples()
    ]

    # Match each fixup to one narrow part of its state.
    action_of: dict[int, dict] = {}
    for f in cfg.part_fixups:
        pt = Point(to_xy.transform(*f["at"]))
        cands = narrow[narrow.postal == f["state"]]
        dist = cands.distance(pt) if len(cands) else []
        if not len(cands) or dist.min() > FIXUP_MATCH_M:
            raise FixupError(f"fixup matches no part narrower than {cfg.print['min_feature_mm']} mm "
                             f"within {FIXUP_MATCH_M / 1000:g} km: {f}")
        idx = int(dist.idxmin())
        if idx in action_of:
            raise FixupError(f"two fixups match the same part: {action_of[idx]} and {f}")
        if f["action"] == "merge" and f["into"] not in narrow.loc[idx, "borders"]:
            raise FixupError(f"{f['state']} part does not border {f['into']}: {f}")
        action_of[idx] = f

    unhandled = [p for p in narrow.itertuples() if p.borders and p.Index not in action_of]
    if unhandled:
        to_ll = Transformer.from_crs(cfg.crs, "EPSG:4326", always_xy=True)
        lines = []
        for p in unhandled:
            r = p.geometry.representative_point()
            lon, lat = to_ll.transform(r.x, r.y)
            lines.append(f"  {p.postal} at [{lon:.3f}, {lat:.3f}], {p.width_m / cfg.scale_denominator * 1000:.2f} mm "
                         f"wide, borders {', '.join(p.borders)}")
        raise FixupError("narrow parts bordering another state need a fixup in "
                         "[print.parts] of config.toml:\n" + "\n".join(lines))

    # Whole-part edits: drop, merge.
    keep: dict[str, list] = {pc: [] for pc in geom}
    log = []
    for p in parts.itertuples():
        f = action_of.get(p.Index)
        if p.width_m >= min_w or (f and f["action"] == "bridge"):
            keep[p.postal].append(p.geometry)
        elif f and f["action"] == "merge":
            keep[f["into"]].append(p.geometry)
            log.append({"postal": p.postal, "action": f"merged into {f['into']}",
                        "note": f.get("note", ""), "width_m": p.width_m, "geometry": p.geometry})
        else:
            log.append({"postal": p.postal, "action": "dropped",
                        "note": f.get("note", "") if f else "island narrower than min feature",
                        "width_m": p.width_m, "geometry": p.geometry})
    new = {pc: unary_union(gs) for pc, gs in keep.items()}

    # Bridges.
    clearance = cfg.mm_to_m(cfg.print["fit_clearance_mm"])
    for idx, f in action_of.items():
        if f["action"] != "bridge":
            continue
        pc, part = f["state"], parts.loc[idx, "geometry"]
        mine = [q for q in _polys(new[pc]) if not q.contains(part.representative_point())]
        wide = [q for q in mine if part_width([q])[0] >= min_w]
        if not wide:
            raise FixupError(f"{pc} has no wide part to bridge to: {f}")
        target = min(wide, key=part.distance)
        others = unary_union([g for k, g in new.items() if k != pc])
        strip = _bridge_strip(part, target, cfg.bridge_width_m, others, clearance)
        joined = unary_union([part, target, strip])
        host = next((q for q in _polys(joined) if q.intersects(part) and q.intersects(target)), None)
        if host is None:
            raise FixupError(f"bridge for {pc} does not connect after clipping: {f}")
        old = new[pc]
        new[pc] = _fill_new_holes(unary_union([old, strip]), old)
        log.append({"postal": pc, "action": "bridge", "note": f.get("note", ""),
                    "width_m": cfg.bridge_width_m, "gap_m": part.distance(target),
                    "geometry": strip})

    states = viewer.drop(columns="geometry").copy()
    states["geometry"] = [new[pc] for pc in states.postal]
    states = gpd.GeoDataFrame(states, geometry="geometry", crs=viewer.crs)
    return states, gpd.GeoDataFrame(log, geometry="geometry", crs=viewer.crs)


# -- build -----------------------------------------------------------------------

def _write_topo(topo: dict, path: Path, cfg: Config, **meta) -> None:
    topo["crs"] = cfg.crs
    topo["meta"] = {
        "source": cfg.boundary_url,
        "units": "metres",
        "scale_denominator": cfg.scale_denominator,
        "simplify_tolerance_m": cfg.simplify_tolerance_m,
        "merged": cfg.merge,
        **meta,
    }
    path.write_text(json.dumps(topo, separators=(",", ":")))


def build(cfg: Config) -> tuple[Path, Path]:
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    raw = apply_merges(load_raw(cfg), cfg.merge)

    vtopo = to_topology(raw, cfg.simplify_tolerance_m)
    viewer = decode(vtopo, crs=cfg.crs)
    _write_topo(vtopo, TOPO_PATH, cfg, purpose="viewer: real geography, all parts")

    pstates, log = make_print_geometry(viewer, cfg)
    ptopo = to_topology(pstates, None)
    _write_topo(ptopo, PRINT_TOPO_PATH, cfg, purpose="print",
                min_feature_m=cfg.min_feature_m, bridge_width_m=cfg.bridge_width_m)

    to_ll = Transformer.from_crs(cfg.crs, "EPSG:4326", always_xy=True)
    log["area_km2"] = log.area / 1e6
    log["width_mm"] = log.width_m / cfg.scale_denominator * 1000
    pts = log.geometry.representative_point()
    lon, lat = to_ll.transform(pts.x.values, pts.y.values)
    log["lon"], log["lat"] = np.round(lon, 3), np.round(lat, 3)
    log = log.sort_values(["action", "postal", "area_km2"], ascending=[True, True, False])
    log.to_file(PARTS_PATH, driver="GeoJSON")
    PARTS_JSON.write_text(json.dumps(
        log.drop(columns="geometry").round({"width_m": 0, "gap_m": 0, "area_km2": 1, "width_mm": 2})
        .replace({np.nan: None}).to_dict(orient="records"), indent=1))

    counts = log.action.str.split().str[0].value_counts().to_dict()
    nv = sum(len(a) for a in vtopo["arcs"])
    print(f"states.topojson: {len(viewer)} states, {len(viewer.explode())} parts, {nv} vertices "
          f"(tolerance {cfg.simplify_tolerance_m:.0f} m)")
    print(f"print_states.topojson: {len(pstates.explode())} parts; " +
          ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    return TOPO_PATH, PRINT_TOPO_PATH
