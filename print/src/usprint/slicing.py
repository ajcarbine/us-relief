"""Slice STL pieces to G-code with OrcaSlicer's command line, one plate per color.

`uv run slice-test-kit` groups the test kit (print/out/test_kit/manifest.json) by
set and filament color, so each plate is one spool on the single-extruder printer
and the quick fit tests can be printed before the long relief ones. Writes to
print/out/test_kit/gcode/:
  <set>_<color>.gcode   ready to print
  <set>_<color>.3mf     the same plate as an OrcaSlicer project, to inspect or tweak
  slices.json         print time, filament, objects per plate
Presets come from [print.slicer] in shared/config.toml (see `profiles`).
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import shutil
import subprocess
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path

from usrelief.config import DATA_DIR, REPO_ROOT, Config

from .testkit import OUT_DIR as KIT_DIR

PROFILE_URL = "https://raw.githubusercontent.com/OrcaSlicer/OrcaSlicer/{version}/resources/profiles/{path}"
VENDORS = ("Elegoo", "OrcaFilamentLibrary")
KINDS = ("machine", "process", "filament")


# -- presets ---------------------------------------------------------------------------

class Profiles:
    """OrcaSlicer system presets, fetched once per version into shared/data/orca/."""

    def __init__(self, version: str):
        self.version = version
        self.cache = DATA_DIR / "orca" / version
        self.index: dict[str, str] = {}
        for vendor in VENDORS:
            v = self._get(f"{vendor}.json")
            for key in ("machine_list", "process_list", "filament_list"):
                for item in v.get(key, []):
                    self.index.setdefault(item["name"], f"{vendor}/{item['sub_path']}")

    def _get(self, path: str) -> dict:
        dest = self.cache / path
        if not dest.exists():
            url = PROFILE_URL.format(version=self.version, path=urllib.parse.quote(path))
            req = urllib.request.Request(url, headers={"User-Agent": "us-relief/0.1"})
            with urllib.request.urlopen(req, timeout=60) as r:
                data = r.read()
            json.loads(data)  # refuse to cache anything that is not JSON
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        return json.loads(dest.read_text())

    def resolve(self, name: str) -> dict:
        """The preset with its `inherits` chain flattened (child keys win)."""
        if name not in self.index:
            raise KeyError(f"OrcaSlicer {self.version} has no preset named {name!r}")
        d = self._get(self.index[name])
        out = self.resolve(d["inherits"]) if d.get("inherits") else {}
        out.update(d)
        out.pop("inherits", None)
        return out


def write_presets(cfg: Config, dest: Path) -> dict[str, Path]:
    s = cfg.print["slicer"]
    prof = Profiles(s["version"])
    presets = {k: prof.resolve(s[k]) for k in KINDS}
    for key, value in s.get("overrides", {}).items():
        owners = [k for k in KINDS if key in presets[k]]
        if not owners:
            raise KeyError(f"slicer override {key!r} is not a setting of any preset")
        for k in owners:
            presets[k][key] = value
    paths = {}
    dest.mkdir(parents=True, exist_ok=True)
    for k, d in presets.items():
        d.update({"from": "User", "instantiation": "true"})
        paths[k] = dest / f"{k}.json"
        paths[k].write_text(json.dumps(d, indent=1))
    return paths


# -- slicing ---------------------------------------------------------------------------

def find_orca() -> str:
    candidates = [os.environ.get("ORCA_SLICER"), shutil.which("orca-slicer"),
                  *sorted(glob.glob(str(Path.home() / "Applications" / "OrcaSlicer*.AppImage")), reverse=True),
                  "/Applications/OrcaSlicer.app/Contents/MacOS/OrcaSlicer"]
    for c in candidates:
        if c and Path(c).exists() and os.access(c, os.X_OK):
            return c
    raise SystemExit("OrcaSlicer not found: set ORCA_SLICER to its executable")


def slice_plate(orca: str, presets: dict[str, Path], stls: list[Path], gcode: Path, project: Path) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        cmd = [orca, "--load-settings", f"{presets['machine']};{presets['process']}",
               "--load-filaments", str(presets["filament"]),
               "--arrange", "1", "--orient", "0", "--slice", "0", "--export-statistics",
               "--export-3mf", project.name, "--outputdir", tmp, *map(str, stls)]  # 3mf path is relative to outputdir
        run = subprocess.run(cmd, capture_output=True, text=True, timeout=1800, cwd=tmp)  # it logs to cwd
        result_path = Path(tmp) / "result.json"
        result = json.loads(result_path.read_text()) if result_path.exists() else {}
        plates = sorted(Path(tmp).glob("plate_*.gcode"))
        if run.returncode != 0 or len(plates) != 1:
            raise RuntimeError(f"OrcaSlicer failed ({run.returncode}, {len(plates)} plates) for {gcode.name}:\n"
                               f"{result.get('error_string', '')}\n{run.stdout[-2000:]}{run.stderr[-2000:]}")
        shutil.move(plates[0], gcode)
        shutil.move(Path(tmp) / project.name, project)
        stats = json.loads((Path(tmp) / "plate_1.statistics.json").read_text())
    header = {}
    with open(gcode) as f:
        for line in f:
            for key in ("estimated printing time (normal mode)", "total filament used [g]",
                        "filament used [m]", "max_z_height", "total layer number"):
                if line.startswith(f"; {key}"):
                    header[key] = line.split("=", 1)[-1].split(":", 1)[-1].strip()
    return {"gcode": gcode.name, "project": project.name, "objects": len(stats.get("objects", [])),
            "pieces": [p.name for p in stls], "warnings": result.get("warnings", []), **header}


def slice_kit(cfg: Config, kit_dir: Path = KIT_DIR) -> list[dict]:
    manifest = kit_dir / "manifest.json"
    if not manifest.exists():
        raise SystemExit(f"{manifest} missing: run `uv run print-test-kit` first")
    pieces = json.loads(manifest.read_text())["pieces"]
    out = kit_dir / "gcode"
    if out.exists():
        shutil.rmtree(out)
    presets = write_presets(cfg, out / "presets")
    orca = find_orca()
    groups: dict[tuple[str, str], list[Path]] = {}
    for p in pieces:
        groups.setdefault((p["set"], p["color"]), []).append(kit_dir / p["file"])
    plates = []
    for (kset, color), stls in groups.items():
        name = f"{kset}_{color}"
        print(f"slicing {name}: {len(stls)} pieces")
        info = slice_plate(orca, presets, stls, out / f"{name}.gcode", out / f"{name}.3mf")
        if info["objects"] != len(stls):
            raise RuntimeError(f"{name}: {info['objects']} of {len(stls)} pieces made it onto the plate")
        info["set"], info["color"] = kset, color
        info["filament"] = next(p["filament"] for p in pieces if p["color"] == color)
        plates.append(info)
        print(f"  {info['gcode']}: {info.get('estimated printing time (normal mode)')}, "
              f"{info.get('total filament used [g]')} g")
    (out / "slices.json").write_text(json.dumps({"slicer": cfg.print["slicer"], "plates": plates}, indent=1))
    return plates


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.parse_args()
    plates = slice_kit(Config.load())
    print(f"{len(plates)} plates in {(KIT_DIR / 'gcode').relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    main()
