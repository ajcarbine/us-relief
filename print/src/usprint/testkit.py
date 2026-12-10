"""Test-print kit: small interlocking border coupons, to choose the relief and clearance.

`uv run print-test-kit` reads [[print.test_kit]] from shared/config.toml and
writes, to print/out/test_kit/:
  <set>_<ex>x_c<clearance>_<STATE>_<color>.stl   one piece per state per variant
  manifest.json                                   size, height, volume, fit checks
  preview.png                                     3D render of every piece
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import shapely
from pyproj import Transformer
from shapely.geometry import box

from usrelief.config import REPO_ROOT, Config
from usrelief.coloring import COLORS_PATH
from usrelief.elevation import Grid
from usrelief.topo import read_topojson
from usrelief.topology import PRINT_TOPO_PATH

from .piece import Heights, build_piece, edge_check, write_stl

OUT_DIR = REPO_ROOT / "print" / "out" / "test_kit"
PLA_G_PER_CM3 = 1.24


def _fmt(v: float) -> str:
    return f"{v:g}"


def coupon_footprints(kit: dict, states, cfg: Config) -> dict:
    """Square window (project metres) clipped by each listed state."""
    x, y = Transformer.from_crs("EPSG:4326", cfg.crs, always_xy=True).transform(*kit["center"])
    half = cfg.mm_to_m(float(kit["size_mm"])) / 2
    window = box(x - half, y - half, x + half, y + half)
    geom = dict(zip(states.postal, states.geometry))
    out = {}
    for pc in kit["states"]:
        fp = shapely.intersection(geom[pc], window)
        if fp.is_empty:
            raise ValueError(f"test kit {kit['name']}: {pc} is not in the window")
        out[pc] = fp
    return out


def build(cfg: Config, out_dir: Path = OUT_DIR, only: str | None = None) -> list[dict]:
    states = read_topojson(PRINT_TOPO_PATH)
    colors = json.loads(COLORS_PATH.read_text())["colors"]
    grid = Grid.load()
    bed = cfg.print["bed_usable_mm"]
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.stl"):
        old.unlink()

    records, pieces = [], []
    for kit in cfg.print["test_kit"]:
        if only and kit["name"] != only:
            continue
        fps = coupon_footprints(kit, states, cfg)
        for ex in kit["exaggerations"]:
            heights = Heights(cfg, grid, ex)
            for cl in kit["clearances_mm"]:
                variant = []
                for pc, fp in fps.items():
                    color = colors[pc]["name"]
                    name = f"{kit['name']}_{_fmt(ex)}x_c{_fmt(cl)}_{pc}_{color}"
                    piece = build_piece(name, fp, cfg, heights, cl,
                                        label=[pc, f"{_fmt(ex)}x c{_fmt(cl)}"])
                    verts, tris = piece.mesh
                    path = out_dir / f"{name}.stl"
                    write_stl(path, verts, tris, header=f"us-relief {name}")
                    sx, sy, sz = piece.size_mm
                    check = edge_check(tris)
                    rec = {
                        "file": path.name, "set": kit["name"], "state": pc,
                        "color": color, "filament": cfg.palette[colors[pc]["index"]]["filament"],
                        "exaggeration": ex, "clearance_mm": cl,
                        "footprint_mm": [round(sx, 1), round(sy, 1)], "height_mm": round(sz, 2),
                        "volume_cm3": round(piece.volume_mm3 / 1000, 2),
                        "solid_pla_g": round(piece.volume_mm3 / 1000 * PLA_G_PER_CM3, 1),
                        "triangles": int(len(tris)), "watertight": check["watertight"],
                        "fits_bed": sx <= bed[0] and sy <= bed[1] and sz <= cfg.print["max_height_mm"],
                    }
                    records.append(rec)
                    variant.append(piece)
                    pieces.append((piece, cfg.palette[colors[pc]["index"]]["hex"], rec))
                    print(f"  {path.name}: {sx:.1f} x {sy:.1f} x {sz:.1f} mm, "
                          f"{rec['volume_cm3']} cm3, {len(tris)} tris, "
                          f"{'watertight' if check['watertight'] else 'NOT WATERTIGHT'}")
                gap = min(a.footprint_mm.distance(b.footprint_mm)
                          for i, a in enumerate(variant) for b in variant[i + 1:])
                for r in records[-len(variant):]:
                    r["gap_to_neighbor_mm"] = round(gap, 3)

    (out_dir / "manifest.json").write_text(json.dumps({
        "scale": f"1:{cfg.scale_denominator:,.0f}",
        "base_thickness_mm": cfg.print["base_thickness_mm"],
        "mesh_step_mm": cfg.print["mesh_step_mm"],
        "relief": "linear (see issue #7)",
        "pieces": records,
    }, indent=1))
    render_preview(pieces, out_dir / "preview.png")
    return records


def render_preview(pieces, path: Path) -> None:
    """Oblique 3D render of each variant's pieces, assembled as they would fit."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import to_rgb
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection

    groups: dict = {}
    for piece, hexc, rec in pieces:
        groups.setdefault((rec["set"], rec["exaggeration"], rec["clearance_mm"]), []).append((piece, hexc))
    n = len(groups)
    cols = min(3, n)
    rows = -(-n // cols)
    fig = plt.figure(figsize=(5.5 * cols, 4.6 * rows), dpi=110)
    light = np.array([-0.5, 0.6, 0.8])
    light /= np.linalg.norm(light)
    for k, ((kset, ex, cl), items) in enumerate(groups.items()):
        ax = fig.add_subplot(rows, cols, k + 1, projection="3d")
        zmax = 0.0
        for piece, hexc in items:
            v, t = piece.mesh
            v = v + [piece.offset_mm[0], piece.offset_mm[1], 0]  # back to map position
            tri = v[t]
            nrm = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
            nrm /= np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-12)
            # Terrain only: walls, the bottom and the label pocket confuse matplotlib's
            # painter's-algorithm depth sorting. Walls are drawn below as outlines.
            up = nrm[:, 2] > 0.05
            tri, nrm = tri[up], nrm[up]
            shade = 0.35 + 0.65 * np.clip(nrm @ light, 0, 1)
            fc = np.clip(np.outer(shade, to_rgb(hexc)), 0, 1)
            ax.add_collection3d(Poly3DCollection(tri, facecolors=fc, edgecolors="none"))
            for poly in getattr(piece.footprint_mm, "geoms", [piece.footprint_mm]):
                ox, oy = np.asarray(poly.exterior.coords).T
                ax.plot(ox, oy, 0, color="#333333", lw=0.6)
            zmax = max(zmax, float(v[:, 2].max()))
        allv = np.vstack([p.mesh[0] + [p.offset_mm[0], p.offset_mm[1], 0] for p, _ in items])
        lo, hi = allv.min(0), allv.max(0)
        ax.set_xlim(lo[0], hi[0]); ax.set_ylim(lo[1], hi[1]); ax.set_zlim(0, hi[2])
        ax.set_box_aspect((hi[0] - lo[0], hi[1] - lo[1], hi[2]))  # true proportions
        ax.view_init(elev=28, azim=-60)
        ax.set_axis_off()
        ax.set_title(f"{kset}: {_fmt(ex)}x, clearance {_fmt(cl)} mm, max {zmax:.1f} mm", fontsize=10)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)
    print(f"preview: {path}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--set", help="build only this [[print.test_kit]] set")
    args = ap.parse_args()
    cfg = Config.load()
    recs = build(cfg, only=args.set)
    bad = [r["file"] for r in recs if not (r["watertight"] and r["fits_bed"])]
    print(f"{len(recs)} pieces in {OUT_DIR.relative_to(REPO_ROOT)}"
          + (f"; PROBLEMS: {bad}" if bad else ""))
    if bad:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
