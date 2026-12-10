"""Build one printable piece: a flat-bottomed relief solid over a footprint.

Coordinates on the print are millimetres = project metres / scale * 1000, with no
offset, so the heightfield grid (every `mesh_step_mm`) is the same for every
piece. Neighbours therefore sample identical heights along a shared border.

A piece is the intersection of two closed solids (manifold3d, so the result is
always a watertight 2-manifold):
  - a heightfield block over the footprint's bounding box: the terrain on top,
    a flat bottom at z = 0 and vertical sides;
  - the footprint, inset by half the fit clearance and extruded straight up.
The label is cut into the bottom, mirrored so it reads correctly from below.
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import manifold3d as m3d
import numpy as np
import shapely
from matplotlib.font_manager import FontProperties
from matplotlib.textpath import TextPath
from scipy.ndimage import uniform_filter
from shapely import affinity
from shapely.geometry import MultiPolygon, Polygon
from shapely.geometry.polygon import orient

from usrelief.config import Config
from usrelief.elevation import Grid
from usrelief.relief import relief_mm

FONT = FontProperties(family="DejaVu Sans", weight="bold")
LABEL_MARGIN_MM = 1.5


@dataclass
class Piece:
    name: str
    solid: m3d.Manifold
    footprint_mm: Polygon | MultiPolygon   # inset footprint in map millimetres
    offset_mm: tuple[float, float]         # map mm -> bed mm: subtract this

    @property
    def mesh(self) -> tuple[np.ndarray, np.ndarray]:
        mesh = self.solid.to_mesh()
        return np.asarray(mesh.vert_properties)[:, :3], np.asarray(mesh.tri_verts)

    @property
    def size_mm(self) -> tuple[float, float, float]:
        lo, hi = np.split(np.asarray(self.solid.bounding_box()), 2)
        return tuple(float(v) for v in hi - lo)

    @property
    def volume_mm3(self) -> float:
        return float(self.solid.volume())


class Heights:
    """Top-surface height (mm, base included) at map-millimetre points."""

    def __init__(self, cfg: Config, grid: Grid, exaggeration: float | None = None):
        self.cfg, self.grid, self.ex = cfg, grid, exaggeration
        self.base = float(cfg.print["base_thickness_mm"])
        step_m = cfg.mm_to_m(float(cfg.print["mesh_step_mm"]))
        self.z = _smoothed(grid, max(1, round(step_m / grid.res)))

    def __call__(self, x_mm, y_mm) -> np.ndarray:
        k = self.cfg.scale_denominator / 1000.0
        h = self.grid.sample(np.asarray(x_mm) * k, np.asarray(y_mm) * k, z=self.z)
        if np.isnan(h).any():
            raise ValueError("piece extends past the elevation grid")
        return self.base + relief_mm(h, self.cfg, self.ex)


_SMOOTH: dict = {}


def _smoothed(grid: Grid, size: int) -> np.ndarray:
    """Box-average the grid over about one mesh step, so nodes are not point samples."""
    key = (id(grid), size)
    if key not in _SMOOTH:
        _SMOOTH[key] = grid.z if size <= 1 else uniform_filter(grid.z, size=size, mode="nearest")
    return _SMOOTH[key]


# -- geometry ----------------------------------------------------------------------

def to_mm(geom_m, cfg: Config):
    f = 1000.0 / cfg.scale_denominator
    return affinity.scale(geom_m, f, f, origin=(0, 0))


def _polys(g) -> list[Polygon]:
    return [p for p in getattr(g, "geoms", [g]) if not p.is_empty]


def cross_section(geom) -> m3d.CrossSection:
    contours = []
    for p in _polys(geom):
        p = orient(p, sign=1.0)  # exterior CCW, holes CW: Positive fill rule
        contours.append(np.asarray(p.exterior.coords)[:-1])
        contours += [np.asarray(r.coords)[:-1] for r in p.interiors]
    return m3d.CrossSection(contours)


def heightfield_block(x0: float, y0: float, nx: int, ny: int, step: float, heights) -> m3d.Manifold:
    """Closed solid: terrain on top over an (nx x ny)-node grid, flat bottom at z=0."""
    xs = x0 + np.arange(nx) * step
    ys = y0 + np.arange(ny) * step
    X, Y = np.meshgrid(xs, ys)
    Z = heights(X, Y)
    if Z.min() <= 0:
        raise ValueError(f"terrain reaches z={Z.min():.2f} mm; base too thin")
    top = np.column_stack([X.ravel(), Y.ravel(), Z.ravel()])
    idx = np.arange(nx * ny).reshape(ny, nx)

    # Top: two triangles per cell, CCW from above, always split on the same diagonal.
    a, b = idx[:-1, :-1].ravel(), idx[:-1, 1:].ravel()
    c, d = idx[1:, 1:].ravel(), idx[1:, :-1].ravel()
    tris = [np.column_stack([a, b, c]), np.column_stack([a, c, d])]

    # Boundary ring of the top, CCW from above, and one bottom vertex under each.
    ring = np.r_[idx[0, :], idx[1:, -1], idx[-1, -2::-1], idx[-2:0:-1, 0]]
    n_top, n_ring = len(top), len(ring)
    bottom = top[ring].copy()
    bottom[:, 2] = 0.0
    bot = n_top + np.arange(n_ring)
    t_next, b_next = np.roll(ring, -1), np.roll(bot, -1)
    # Side walls: outward-facing quads (ring[i], bot[i], bot[i+1], ring[i+1]).
    tris += [np.column_stack([ring, bot, b_next]), np.column_stack([ring, b_next, t_next])]
    # Bottom: the ring polygon, triangulated, facing down.
    bt = m3d.triangulate([bottom[:, :2]])
    tris.append(bot[np.asarray(bt)][:, ::-1])

    verts = np.vstack([top, bottom]).astype(np.float32)
    mesh = m3d.Mesh(vert_properties=verts, tri_verts=np.vstack(tris).astype(np.uint32))
    return m3d.Manifold(mesh)


def label_section(lines: list[str], footprint, max_height: float) -> m3d.CrossSection | None:
    """Text that fits inside the footprint, centred on its widest point, mirrored in x."""
    inner = footprint.buffer(-LABEL_MARGIN_MM)
    if inner.is_empty:
        return None
    centre = shapely.maximum_inscribed_circle(inner, tolerance=0.05).coords[0]
    size = max_height / (1 + 0.55 * (len(lines) - 1))
    while size >= 2.5:
        text = _text(lines, size)
        minx, miny, maxx, maxy = text.bounds
        text = affinity.translate(text, centre[0] - (minx + maxx) / 2, centre[1] - (miny + maxy) / 2)
        text = affinity.scale(text, -1, 1, origin=centre)
        if inner.contains(text.envelope):
            return cross_section(text)
        size *= 0.9
    return None


def _text(lines: list[str], size: float):
    """Lines of text as shapely polygons (even-odd fill), first line full size."""
    shapes, y = [], 0.0
    for i, line in enumerate(lines):
        s = size if i == 0 else size * 0.45
        y -= s if i else 0
        path = TextPath((0, 0), line, size=s, prop=FONT)
        rings = [Polygon(p) for p in path.to_polygons() if len(p) >= 3]
        glyphs = Polygon()
        for r in rings:
            glyphs = glyphs.symmetric_difference(r.buffer(0))
        w = glyphs.bounds[2] - glyphs.bounds[0]
        shapes.append(affinity.translate(glyphs, -glyphs.bounds[0] - w / 2, y))
        y -= s * 0.25
    return shapely.union_all(shapes)


def build_piece(name: str, footprint_m, cfg: Config, heights: Heights,
                clearance_mm: float | None = None, label: list[str] | None = None) -> Piece:
    """footprint_m: shapely (Multi)Polygon in project metres, before clearance."""
    clearance = float(cfg.print["fit_clearance_mm"] if clearance_mm is None else clearance_mm)
    step = float(cfg.print["mesh_step_mm"])
    fp = to_mm(footprint_m, cfg)
    if clearance > 0:
        fp = fp.buffer(-clearance / 2, join_style="mitre")
    if fp.is_empty:
        raise ValueError(f"{name}: footprint vanishes after clearance")

    minx, miny, maxx, maxy = fp.bounds
    i0, j0 = math.floor(minx / step) - 1, math.floor(miny / step) - 1
    i1, j1 = math.ceil(maxx / step) + 1, math.ceil(maxy / step) + 1
    block = heightfield_block(i0 * step, j0 * step, i1 - i0 + 1, j1 - j0 + 1, step, heights)

    top = float(np.asarray(block.bounding_box())[5]) + 1.0
    solid = block ^ cross_section(fp).extrude(top)

    if label:
        depth = float(cfg.print["label_depth_mm"])
        text = label_section(label, fp, float(cfg.print["label_max_height_mm"]))
        if text is None:
            print(f"  {name}: no room for a label")
        else:
            solid = solid - text.extrude(depth + 0.01).translate((0, 0, -0.01))

    if solid.status() != m3d.Error.NoError or solid.is_empty():
        raise RuntimeError(f"{name}: mesh boolean failed ({solid.status()})")
    lo = np.asarray(solid.bounding_box())[:2]
    solid = solid.translate((-lo[0], -lo[1], 0.0))
    return Piece(name, solid, fp, (float(lo[0]), float(lo[1])))


# -- output ------------------------------------------------------------------------

def write_stl(path: Path, verts: np.ndarray, tris: np.ndarray, header: str = "") -> None:
    v = verts[tris].astype(np.float32)                      # (n, 3, 3)
    n = np.cross(v[:, 1] - v[:, 0], v[:, 2] - v[:, 0])
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
    rec = np.zeros(len(tris), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("attr", "<u2")])
    rec["n"], rec["v"] = n, v
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.write(header.encode()[:80].ljust(80, b"\0"))
        f.write(struct.pack("<I", len(tris)))
        f.write(rec.tobytes())


def read_stl(path: Path) -> tuple[np.ndarray, np.ndarray]:
    """Binary STL -> (unique verts, tris)."""
    data = Path(path).read_bytes()
    n = struct.unpack("<I", data[80:84])[0]
    rec = np.frombuffer(data[84:84 + 50 * n],
                        dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("attr", "<u2")])
    verts, inv = np.unique(rec["v"].reshape(-1, 3), axis=0, return_inverse=True)
    return verts, inv.reshape(-1, 3)


def edge_check(tris: np.ndarray) -> dict:
    """Watertight 2-manifold: every directed edge appears once, and its reverse once."""
    e = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]])
    directed = {tuple(x) for x in e.tolist()}
    dup = len(e) - len(directed)
    unmatched = sum(1 for (a, b) in directed if (b, a) not in directed)
    return {"edges": len(e), "duplicate_directed": dup, "unmatched": unmatched,
            "watertight": dup == 0 and unmatched == 0}
