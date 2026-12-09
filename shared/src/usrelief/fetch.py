"""Download the Census Cartographic Boundary state file into shared/data/.

Re-runnable: skips the download when a valid zip is already present.
"""

from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from .config import DATA_DIR, Config


def is_valid_zip(path: Path, stem: str) -> bool:
    if not path.exists():
        return False
    try:
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
            return z.testzip() is None and all(
                f"{stem}.{ext}" in names for ext in ("shp", "shx", "dbf", "prj")
            )
    except zipfile.BadZipFile:
        return False


def fetch(cfg: Config, force: bool = False) -> Path:
    dest = cfg.boundary_zip
    if not force and is_valid_zip(dest, cfg.boundary_stem):
        print(f"already have {dest.relative_to(DATA_DIR.parent.parent)}")
        return dest
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    print(f"downloading {cfg.boundary_url}")
    req = urllib.request.Request(cfg.boundary_url, headers={"User-Agent": "us-relief/0.1"})
    with tempfile.NamedTemporaryFile(dir=DATA_DIR, suffix=".part", delete=False) as tmp:
        tmp_path = Path(tmp.name)
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                shutil.copyfileobj(resp, tmp)
        except BaseException:
            tmp_path.unlink(missing_ok=True)
            raise
    if not is_valid_zip(tmp_path, cfg.boundary_stem):
        tmp_path.unlink(missing_ok=True)
        sys.exit(f"downloaded file is not a valid {cfg.boundary_stem} archive")
    tmp_path.replace(dest)
    print(f"saved {dest} ({dest.stat().st_size / 1e6:.1f} MB)")
    return dest


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--force", action="store_true", help="re-download even if present")
    args = ap.parse_args()
    fetch(Config.load(), force=args.force)


if __name__ == "__main__":
    main()
