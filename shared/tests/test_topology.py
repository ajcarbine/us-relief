"""states.topojson and print_states.topojson: right states, valid, and
neighbors share identical borders. Tests taking `states` run on both files."""

from collections import Counter

import numpy as np
import shapely
from shapely.ops import unary_union

from pyproj import Transformer
from shapely.geometry import Point

from usrelief import topology
from usrelief.adjacency import adjacency


def segments(geom):
    """Undirected boundary segments as exact coordinate tuples."""
    out = []
    polys = geom.geoms if geom.geom_type == "MultiPolygon" else [geom]
    for p in polys:
        for ring in [p.exterior, *p.interiors]:
            c = np.asarray(ring.coords)
            for a, b in zip(map(tuple, c[:-1]), map(tuple, c[1:])):
                out.append((a, b) if a < b else (b, a))
    return out


def seg_length(segs):
    return sum(np.hypot(b[0] - a[0], b[1] - a[1]) for a, b in segs)


def test_included_states(states, cfg):
    expected = set(cfg.included) - set(cfg.merge)
    assert set(states.postal) == expected
    assert states.crs.to_string() == cfg.crs


def test_geometries_valid(states):
    assert states.geometry.is_valid.all()
    assert not states.geometry.is_empty.any()


def test_no_overlaps(states):
    g = states.geometry.values
    tree = shapely.STRtree(g)
    for i, j in zip(*tree.query(g, predicate="intersects")):
        if i < j:
            assert shapely.intersection(g[i], g[j]).area < 1.0, (
                states.postal[i], states.postal[j])


def test_shared_borders_identical(states, pairs):
    """Every border segment is used by one state (coast, Canada, Mexico) or two
    (a shared border), with exactly the same coordinates on both sides."""
    segs = {s: segments(g) for s, g in zip(states.postal, states.geometry)}
    count = Counter(seg for v in segs.values() for seg in set(v))
    assert max(count.values()) <= 2, "segment used by 3+ states"

    # Segments used once must all lie on the outer boundary of the whole map.
    # If two neighbors' borders differed by even one vertex, their segments would
    # each be used once yet sit inside the union.
    once = [s for s, n in count.items() if n == 1]
    outer = unary_union(states.geometry.values).boundary.length
    assert abs(seg_length(once) - outer) < 1e-3 * outer

    # Each neighbor pair's shared border is made of exactly-matching segments
    # whose total length equals the length shapely finds for the pair.
    geom = dict(zip(states.postal, states.geometry))
    for a, b in pairs:
        shared = set(segs[a]) & set(segs[b])
        assert shared, f"{a}-{b} share no identical segments"
        L = geom[a].boundary.intersection(geom[b].boundary).length
        assert abs(seg_length(shared) - L) < 1.0, (a, b, seg_length(shared), L)


def test_no_internal_gaps(states):
    """No slivers of empty space between states (holes in the union)."""
    u = unary_union(states.geometry.values)
    polys = u.geoms if u.geom_type == "MultiPolygon" else [u]
    holes = [shapely.Polygon(r).area for p in polys for r in p.interiors]
    # Real holes are lakes enclosed by several states; none should be tiny.
    assert all(h > 1e6 for h in holes), sorted(holes)[:5]


def test_print_parts_not_narrower_than_min_feature(print_states, cfg):
    parts = print_states.explode(index_parts=False)
    w = topology.part_width(parts.geometry.values)
    narrow = parts[w < cfg.min_feature_m]
    assert narrow.empty, list(zip(narrow.postal, w[w < cfg.min_feature_m]))


def test_simplification_preserves_adjacency(viewer_states, print_states, cfg):
    """Neighbor pairs before simplification equal those after, in both files."""
    raw = topology.apply_merges(topology.load_raw(cfg), cfg.merge)
    expected = set(adjacency(raw))
    assert set(adjacency(viewer_states)) == expected
    assert set(adjacency(print_states)) == expected


# -- print fixups ------------------------------------------------------------

def _owner(states, cfg, lon, lat):
    """(postal, polygon) of the state part containing a lon/lat, or (None, None)."""
    x, y = Transformer.from_crs("EPSG:4326", cfg.crs, always_xy=True).transform(lon, lat)
    pt = Point(x, y)
    for pc, g in zip(states.postal, states.geometry):
        for q in getattr(g, "geoms", [g]):
            if q.buffer(500).contains(pt):  # 500 m: simplified coasts move a little
                return pc, q
    return None, None


def test_viewer_keeps_real_geography(viewer_states, cfg):
    assert _owner(viewer_states, cfg, -89.52, 36.52)[0] == "KY"     # Kentucky Bend
    assert _owner(viewer_states, cfg, -74.15, 40.58)[0] == "NY"     # Staten Island
    assert _owner(viewer_states, cfg, -70.62, 41.39)[0] == "MA"     # Martha's Vineyard


def test_print_fixups(print_states, cfg):
    assert _owner(print_states, cfg, -89.52, 36.52)[0] == "TN"      # Kentucky Bend merged
    assert _owner(print_states, cfg, -70.62, 41.39)[0] is None      # island dropped
    for f in cfg.part_fixups:
        if f["action"] == "drop":
            pc, _ = _owner(print_states, cfg, *f["at"])
            assert pc != f["state"], f


def test_bridged_parts_join_mainland(print_states, cfg):
    # Each bridged island lies in the same polygon as a mainland city.
    for island, city, st in [((-74.15, 40.58), (-73.95, 40.65), "NY"),    # Staten Is., Brooklyn
                             ((-71.31, 41.49), (-71.41, 41.82), "RI")]:   # Newport, Providence
        pc, q = _owner(print_states, cfg, *island)
        assert pc == st
        assert _owner(print_states, cfg, *city)[1] is q


def test_bridges_keep_clear_of_neighbors(print_states, print_log, cfg):
    clearance = cfg.mm_to_m(cfg.print["fit_clearance_mm"])
    geom = dict(zip(print_states.postal, print_states.geometry))
    for b in print_log[print_log.action == "bridge"].itertuples():
        others = unary_union([g for pc, g in geom.items() if pc != b.postal])
        assert b.geometry.distance(others) >= 0.99 * clearance, b.postal


def test_unhandled_bordering_part_stops_build(viewer_states, cfg):
    import copy

    import pytest

    from usrelief.config import Config

    raw = copy.deepcopy(cfg.raw)
    raw["print"]["parts"]["fixups"] = [
        f for f in raw["print"]["parts"]["fixups"] if f["state"] != "KY"]
    with pytest.raises(topology.FixupError, match="KY at"):
        topology.make_print_geometry(viewer_states, Config(raw))
