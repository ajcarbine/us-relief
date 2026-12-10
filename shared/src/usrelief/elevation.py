"""Elevation for the print pipeline: Terrarium tiles -> an EPSG:5070 grid.

`uv run fetch-elevation` downloads the web-mercator tiles covering the included
states into shared/data/terrarium/ (skipping tiles already there), then
resamples them bilinearly to a regular grid in the project CRS and saves
shared/build/elevation.npz. Re-runnable; --force re-downloads.
"""

from __future__ import annotations

import argparse
import io
import json
import math
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image
from pyproj import Transformer
from scipy.ndimage import map_coordinates

from .config import BUILD_DIR, DATA_DIR, Config
from .topo import read_topojson
from .topology import TOPO_PATH

TILE_DIR = DATA_DIR / "terrarium"
GRID_PATH = BUILD_DIR / "elevation.npz"
TILE_PX = 256


@dataclass(frozen=True)
class Grid:
    """Elevation in metres on a regular grid. z[0, 0] is the cell centred at (x0, y0);
    columns go east, rows go south, both every `res` metres."""

    z: np.ndarray
    x0: float
    y0: float
    res: float
    crs: str

    def sample(self, x, y, z: np.ndarray | None = None) -> np.ndarray:
        """Bilinear sample at project coordinates (metres). NaN outside the grid."""
        x, y = np.broadcast_arrays(np.asarray(x, float), np.asarray(y, float))
        cols = ((x - self.x0) / self.res).ravel()
        rows = ((self.y0 - y) / self.res).ravel()
        out = map_coordinates(self.z if z is None else z, [rows, cols], order=1,
                              mode="constant", cval=np.nan)
        return out.reshape(x.shape)

    @classmethod
    def load(cls, path: Path = GRID_PATH) -> "Grid":
        if not path.exists():
            raise FileNotFoundError(f"{path} missing: run `uv run fetch-elevation` first")
        d = np.load(path)
        return cls(d["z"], float(d["x0"]), float(d["y0"]), float(d["res"]), str(d["crs"]))


# -- tiles -------------------------------------------------------------------------

def lonlat_to_px(lon, lat, zoom: int):
    """Global web-mercator pixel coordinates (pixel edges at integers)."""
    n = TILE_PX * 2 ** zoom
    lat = np.radians(np.clip(lat, -85.0511, 85.0511))
    x = (np.asarray(lon) + 180.0) / 360.0 * n
    y = (1.0 - np.log(np.tan(lat) + 1.0 / np.cos(lat)) / math.pi) / 2.0 * n
    return x, y


def decode_terrarium(rgb: np.ndarray) -> np.ndarray:
    rgb = rgb.astype(np.float32)
    return rgb[..., 0] * 256.0 + rgb[..., 1] + rgb[..., 2] / 256.0 - 32768.0


def _valid_png(path: Path) -> bool:
    try:
        with Image.open(path) as im:
            im.verify()
        return True
    except Exception:
        return False


def fetch_tile(url: str, dest: Path, force: bool = False, tries: int = 4) -> Path:
    if not force and dest.exists() and _valid_png(dest):
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "us-relief/0.1"})
    for i in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = resp.read()
            Image.open(io.BytesIO(data)).verify()
            tmp = dest.with_suffix(".part")
            tmp.write_bytes(data)
            tmp.replace(dest)
            return dest
        except (urllib.error.URLError, OSError, ValueError):
            if i == tries - 1:
                raise
            time.sleep(2 ** i)
    return dest


def mosaic(cfg: Config, bounds_ll, force: bool = False):
    """Fetch and stitch the tiles covering a lon/lat box. Returns (z, px0, py0)."""
    e = cfg.raw["elevation"]
    zoom = int(e["zoom"])
    lon0, lat0, lon1, lat1 = bounds_ll
    px0, py1 = lonlat_to_px(lon0, lat0, zoom)
    px1, py0 = lonlat_to_px(lon1, lat1, zoom)
    tx = range(int(px0 // TILE_PX), int(px1 // TILE_PX) + 1)
    ty = range(int(py0 // TILE_PX), int(py1 // TILE_PX) + 1)
    out = np.empty((len(ty) * TILE_PX, len(tx) * TILE_PX), np.float32)
    total, done = len(tx) * len(ty), 0
    for j, y in enumerate(ty):
        for i, x in enumerate(tx):
            path = fetch_tile(e["tiles"].format(z=zoom, x=x, y=y),
                              TILE_DIR / str(zoom) / str(x) / f"{y}.png", force)
            with Image.open(path) as im:
                out[j * TILE_PX:(j + 1) * TILE_PX, i * TILE_PX:(i + 1) * TILE_PX] = \
                    decode_terrarium(np.asarray(im.convert("RGB")))
            done += 1
            if done % 50 == 0 or done == total:
                print(f"  tiles {done}/{total}")
    return out, tx.start * TILE_PX, ty.start * TILE_PX


# -- grid --------------------------------------------------------------------------

def build_grid(cfg: Config, force: bool = False) -> Path:
    e = cfg.raw["elevation"]
    zoom, res, margin = int(e["zoom"]), float(e["grid_m"]), float(e["margin_km"]) * 1000
    states = read_topojson(TOPO_PATH)
    minx, miny, maxx, maxy = states.total_bounds
    x0 = math.floor((minx - margin) / res) * res + res / 2
    y0 = math.ceil((maxy + margin) / res) * res - res / 2
    nx = int(math.ceil((maxx + margin - x0) / res)) + 1
    ny = int(math.ceil((y0 - (miny - margin)) / res)) + 1

    meta = {"tiles": e["tiles"], "zoom": zoom, "res": res, "x0": x0, "y0": y0,
            "nx": nx, "ny": ny, "crs": cfg.crs}
    if not force and GRID_PATH.exists():
        with np.load(GRID_PATH) as d:
            if "meta" in d and json.loads(str(d["meta"])) == meta:
                print(f"already have {GRID_PATH.relative_to(BUILD_DIR.parent.parent)}")
                return GRID_PATH

    to_ll = Transformer.from_crs(cfg.crs, "EPSG:4326", always_xy=True)
    edge_x = np.r_[np.linspace(x0, x0 + (nx - 1) * res, 200), np.full(200, x0),
                   np.full(200, x0 + (nx - 1) * res), np.linspace(x0, x0 + (nx - 1) * res, 200)]
    edge_y = np.r_[np.full(200, y0), np.linspace(y0, y0 - (ny - 1) * res, 200),
                   np.linspace(y0, y0 - (ny - 1) * res, 200), np.full(200, y0 - (ny - 1) * res)]
    lon, lat = to_ll.transform(edge_x, edge_y)
    print(f"elevation: zoom {zoom} tiles for lon {lon.min():.1f}..{lon.max():.1f}, "
          f"lat {lat.min():.1f}..{lat.max():.1f}")
    mos, mx0, my0 = mosaic(cfg, (lon.min() - 0.1, lat.min() - 0.1, lon.max() + 0.1, lat.max() + 0.1), force)

    print(f"  resampling to {nx} x {ny} grid at {res:g} m")
    z = np.empty((ny, nx), np.float32)
    xs = x0 + np.arange(nx) * res
    for r0 in range(0, ny, 256):
        rows = np.arange(r0, min(ny, r0 + 256))
        gx, gy = np.meshgrid(xs, y0 - rows * res)
        lo, la = to_ll.transform(gx.ravel(), gy.ravel())
        px, py = lonlat_to_px(lo, la, zoom)
        z[rows] = map_coordinates(mos, [py - 0.5 - my0, px - 0.5 - mx0], order=1,
                                  mode="nearest").reshape(len(rows), nx)
    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(GRID_PATH, z=z, x0=x0, y0=y0, res=res, crs=cfg.crs, meta=json.dumps(meta))
    print(f"saved {GRID_PATH} ({GRID_PATH.stat().st_size / 1e6:.1f} MB), "
          f"elevation {np.nanmin(z):.0f}..{np.nanmax(z):.0f} m")
    return GRID_PATH


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--force", action="store_true", help="re-download tiles and rebuild the grid")
    args = ap.parse_args()
    cfg = Config.load()
    if not TOPO_PATH.exists():
        raise SystemExit(f"{TOPO_PATH} missing: run `uv run build-shared` first")
    build_grid(cfg, force=args.force)


if __name__ == "__main__":
    main()
