"""Render shared/build/preview.png: print geometry, removed parts, fixup zooms."""

from __future__ import annotations

import json
from pathlib import Path

import geopandas as gpd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch, Rectangle
from pyproj import Transformer

from .coloring import COLORS_PATH
from .config import BUILD_DIR, Config
from .topo import read_topojson
from .topology import PARTS_PATH, PRINT_TOPO_PATH, TOPO_PATH

PREVIEW_PATH = BUILD_DIR / "preview.png"
SMALL = {"RI", "DE", "CT", "NJ", "MD", "MA", "VT", "NH"}
RED = "#E0201B"
BRIDGE = "#222222"


def _draw(ax, states, viewer, log, label_small: bool, fontsize: float, real_outline=False):
    states.plot(ax=ax, color=states["hex"], edgecolor="#333333", linewidth=0.4)
    dropped = log[log.action == "dropped"]
    merged = log[log.action.str.startswith("merged")]
    bridges = log[log.action == "bridge"]
    if len(dropped):
        dropped.plot(ax=ax, color=RED, edgecolor=RED, linewidth=0.6)
    if len(merged):
        merged.plot(ax=ax, facecolor="none", edgecolor="black", linewidth=0.9, hatch="////")
    if len(bridges):
        bridges.clip(states.union_all()).plot(ax=ax, facecolor="none", edgecolor=BRIDGE,
                                              linewidth=1.2, hatch="xxx")
    if real_outline:
        viewer.boundary.plot(ax=ax, color="#555555", linewidth=0.6, linestyle=":")
    for _, s in states.iterrows():
        if s.postal in SMALL and not label_small:
            continue
        g = s.geometry
        p = (max(g.geoms, key=lambda q: q.area) if g.geom_type == "MultiPolygon" else g
             ).representative_point()
        ax.annotate(s.postal, (p.x, p.y), ha="center", va="center",
                    fontsize=fontsize, color="#222222", clip_on=True)
    ax.set_axis_off()


def _frame(ax):
    ax.add_patch(Rectangle((0, 0), 1, 1, transform=ax.transAxes, fill=False, lw=0.8, ec="#555555"))


def build(cfg: Config) -> Path:
    states = read_topojson(PRINT_TOPO_PATH)
    viewer = read_topojson(TOPO_PATH)
    colors = json.loads(COLORS_PATH.read_text())
    hexes = [p["hex"] for p in cfg.palette]
    states["hex"] = [hexes[colors["colors"][s]["index"]] for s in states.postal]
    log = gpd.read_file(PARTS_PATH)

    fig = plt.figure(figsize=(22, 11), dpi=150)
    ax = fig.add_axes([0.0, 0.0, 0.69, 0.95])
    _draw(ax, states, viewer, log, label_small=False, fontsize=8)

    # Northeast overview.
    x0, y0, x1, y1 = 1.60e6, 1.85e6, 2.20e6, 2.45e6
    ax.add_patch(Rectangle((x0, y0), x1 - x0, y1 - y0, fill=False, lw=0.8, ec="#555555"))
    ne = fig.add_axes([0.70, 0.51, 0.29, 0.42])
    _draw(ne, states, viewer, log, label_small=True, fontsize=8)
    ne.set_xlim(x0, x1)
    ne.set_ylim(y0, y1)
    ne.set_title("Northeast", fontsize=9)
    _frame(ne)

    # One zoom per fixup.
    to_xy = Transformer.from_crs("EPSG:4326", cfg.crs, always_xy=True)
    r = 35_000
    for i, f in enumerate(cfg.part_fixups[:4]):
        cx, cy = to_xy.transform(*f["at"])
        zx = 0.70 + (i % 2) * 0.147
        zy = 0.255 - (i // 2) * 0.245
        z = fig.add_axes([zx, zy, 0.14, 0.19])
        _draw(z, states, viewer, log, label_small=True, fontsize=7)
        z.set_xlim(cx - r, cx + r)
        z.set_ylim(cy - r, cy + r)
        title = f"{f['state']} {f['action']}" + (f" into {f['into']}" if "into" in f else "")
        z.set_title(f"{title}\n{f.get('note', '')}", fontsize=7)
        _frame(z)

    # Scale bar in print millimetres.
    mm = 100
    L = cfg.mm_to_m(mm)
    bx, by = states.total_bounds[0], states.total_bounds[1] - 1.2e5
    ax.plot([bx, bx + L], [by, by], color="black", lw=2)
    ax.annotate(f"{mm} mm on the print at 1:{cfg.scale_denominator / 1e6:g}M ({L / 1000:.0f} km)",
                (bx, by), xytext=(0, 5), textcoords="offset points", fontsize=8)

    names = colors["palette_names"]
    handles = [Patch(color=hexes[i], label=f"{names[i]} ({colors['counts'][names[i]]})")
               for i in range(4)]
    n = log.action.value_counts()
    handles.append(Patch(color=RED, label=f"dropped from print ({n.get('dropped', 0)}): "
                         f"narrower than {cfg.print['min_feature_mm']:g} mm"))
    if n.get("bridge"):
        handles.append(Patch(facecolor="none", edgecolor=BRIDGE, hatch="xxx",
                             label=f"bridge at base level ({n['bridge']}), "
                                   f"{cfg.print['parts']['bridge_width_mm']:g} mm wide"))
    if (nm := log.action.str.startswith("merged").sum()):
        handles.append(Patch(facecolor="none", edgecolor="black", hatch="////",
                             label=f"part merged into neighbor ({nm})"))
    ax.legend(handles=handles, loc="lower left", fontsize=8, frameon=False,
              bbox_to_anchor=(0.0, 0.06))
    w = (states.total_bounds[2] - states.total_bounds[0]) / cfg.scale_denominator * 1000
    h = (states.total_bounds[3] - states.total_bounds[1]) / cfg.scale_denominator * 1000
    ax.set_title(f"Print geometry: {len(states)} states, {len(states.explode())} pieces, "
                 f"{cfg.crs}, simplified at {cfg.simplify_tolerance_m / 1000:.1f} km; "
                 f"map {w:.0f} x {h:.0f} mm at 1:{cfg.scale_denominator / 1e6:g}M", fontsize=10)
    fig.savefig(PREVIEW_PATH, facecolor="white")
    plt.close(fig)
    print(f"preview: {PREVIEW_PATH}")
    return PREVIEW_PATH
