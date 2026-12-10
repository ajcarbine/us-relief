"""Piece geometry: watertight solids, flat bottoms, clearance, matching borders."""

import numpy as np
import pytest
import shapely
from shapely.geometry import box

from usprint.piece import (build_piece, edge_check, heightfield_block, read_stl,
                           to_mm, write_stl)
from usrelief.config import Config
from usrelief.elevation import decode_terrarium, lonlat_to_px
from usrelief.relief import relief_mm

BASE = 4.0


class Slope:
    """Synthetic heights in mm: a tilted plane over the base."""
    def __call__(self, x, y):
        return BASE + 0.05 * np.asarray(x) + 0.02 * np.asarray(y) + 3.0


@pytest.fixture(scope="module")
def cfg():
    return Config.load()


def m(mm, cfg):
    """Print mm -> project metres."""
    return mm * cfg.scale_denominator / 1000.0


def test_heightfield_block_is_closed_with_exact_volume():
    step, nx, ny = 0.5, 21, 11
    block = heightfield_block(0.0, 0.0, nx, ny, step, Slope())
    v, t = (np.asarray(a) for a in (block.to_mesh().vert_properties, block.to_mesh().tri_verts))
    assert edge_check(t)["watertight"]
    w, h = (nx - 1) * step, (ny - 1) * step
    # Plane: volume = area * mean height over the rectangle.
    assert block.volume() == pytest.approx(w * h * (BASE + 3 + 0.05 * w / 2 + 0.02 * h / 2), rel=1e-5)


def test_piece_flat_bottom_clearance_and_volume(cfg):
    fp = box(0, 0, m(20, cfg), m(10, cfg))
    p = build_piece("t", fp, cfg, Slope(), clearance_mm=0.2)
    v, t = p.mesh
    assert edge_check(t)["watertight"]
    assert v[:, 2].min() == pytest.approx(0.0, abs=1e-6)
    sx, sy, _ = p.size_mm
    assert (sx, sy) == (pytest.approx(19.8, abs=1e-3), pytest.approx(9.8, abs=1e-3))
    # Every vertex on z=0 lies on the bottom face: nothing else touches the bed.
    bottom = np.all(np.abs(v[t][:, :, 2]) < 1e-6, axis=1)
    tri = v[t][bottom][:, :, :2]
    e1, e2 = tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]
    area = 0.5 * np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]).sum()
    assert area == pytest.approx(19.8 * 9.8, rel=1e-4)


def test_label_is_cut_into_bottom(cfg):
    fp = box(0, 0, m(40, cfg), m(40, cfg))
    plain = build_piece("a", fp, cfg, Slope(), clearance_mm=0.0)
    labelled = build_piece("b", fp, cfg, Slope(), clearance_mm=0.0, label=["CO", "20x"])
    removed = plain.volume_mm3 - labelled.volume_mm3
    assert 0 < removed < 40 * 40 * cfg.print["label_depth_mm"]
    assert edge_check(labelled.mesh[1])["watertight"]


def test_neighbors_gap_and_matching_border_heights(cfg):
    """Two pieces split along a wiggly line: gap equals clearance, heights agree."""
    full = box(0, 0, m(30, cfg), m(20, cfg))
    line = shapely.LineString([(m(15, cfg), -1), (m(12, cfg), m(7, cfg)),
                               (m(18, cfg), m(13, cfg)), (m(15, cfg), m(20, cfg) + 1)])
    a, b = shapely.ops.split(full, line).geoms
    pa = build_piece("a", a, cfg, Slope(), clearance_mm=0.3)
    pb = build_piece("b", b, cfg, Slope(), clearance_mm=0.3)
    assert pa.footprint_mm.distance(pb.footprint_mm) == pytest.approx(0.3, abs=1e-6)
    assert not pa.footprint_mm.intersects(pb.footprint_mm)
    # Top vertices of facing walls, back in map position, sit on the same surface.
    line_mm = to_mm(line, cfg)
    for p in (pa, pb):
        v = p.mesh[0] + [*p.offset_mm, 0]
        top = v[v[:, 2] > 1.0]
        near = top[shapely.distance(shapely.points(top[:, :2]), line_mm) < 0.5]
        assert len(near)
        assert np.allclose(near[:, 2], Slope()(near[:, 0], near[:, 1]), atol=1e-3)


def test_stl_round_trip(tmp_path, cfg):
    p = build_piece("t", box(0, 0, m(10, cfg), m(10, cfg)), cfg, Slope())
    v, t = p.mesh
    write_stl(tmp_path / "t.stl", v, t)
    v2, t2 = read_stl(tmp_path / "t.stl")
    assert len(t2) == len(t) and edge_check(t2)["watertight"]


def test_relief_linear_with_floor(cfg):
    k = 20 / cfg.scale_denominator * 1000
    assert relief_mm(1000.0, cfg, 20) == pytest.approx(1000 * k)
    assert relief_mm(-5000.0, cfg, 20) == pytest.approx(cfg.raw["elevation"]["floor_m"] * k)


def test_terrarium_and_mercator():
    assert decode_terrarium(np.array([[[128, 0, 0]]]))[0, 0] == 0.0
    assert decode_terrarium(np.array([[[128, 100, 128]]]))[0, 0] == 100.5
    x, y = lonlat_to_px(0.0, 0.0, 0)
    assert (float(x), float(y)) == (pytest.approx(128), pytest.approx(128))
