"""Load shared/config.toml and expose derived values."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

SHARED_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = SHARED_DIR.parent
DATA_DIR = SHARED_DIR / "data"
BUILD_DIR = SHARED_DIR / "build"
CONFIG_PATH = SHARED_DIR / "config.toml"


@dataclass(frozen=True)
class Config:
    raw: dict

    @classmethod
    def load(cls, path: Path = CONFIG_PATH) -> "Config":
        with open(path, "rb") as f:
            return cls(tomllib.load(f))

    # -- regions -----------------------------------------------------------
    @property
    def included(self) -> list[str]:
        return list(self.raw["regions"]["included"])

    @property
    def merge(self) -> dict[str, str]:
        return dict(self.raw["regions"].get("merge", {}))

    @property
    def crs(self) -> str:
        return self.raw["projections"]["lower48"]

    # -- boundaries --------------------------------------------------------
    @property
    def boundary_year(self) -> int:
        return int(self.raw["boundaries"]["year"])

    @property
    def boundary_resolution(self) -> str:
        return self.raw["boundaries"]["resolution"]

    @property
    def boundary_stem(self) -> str:
        return f"cb_{self.boundary_year}_us_state_{self.boundary_resolution}"

    @property
    def boundary_url(self) -> str:
        return (
            f"https://www2.census.gov/geo/tiger/GENZ{self.boundary_year}/shp/"
            f"{self.boundary_stem}.zip"
        )

    @property
    def boundary_zip(self) -> Path:
        return DATA_DIR / f"{self.boundary_stem}.zip"

    # -- scale and print ---------------------------------------------------
    @property
    def scale_denominator(self) -> float:
        return float(self.raw["scale"]["denominator"])

    @property
    def print(self) -> dict:
        return self.raw["print"]

    def mm_to_m(self, mm: float) -> float:
        """Print millimetres to ground metres at the configured scale."""
        return mm / 1000.0 * self.scale_denominator

    @property
    def part_fixups(self) -> list[dict]:
        fixes = list(self.print.get("parts", {}).get("fixups", []))
        for f in fixes:
            if f.get("action") not in ("drop", "merge", "bridge"):
                raise ValueError(f"unknown part fixup action: {f}")
            if f["action"] == "merge" and "into" not in f:
                raise ValueError(f"merge fixup needs `into`: {f}")
        return fixes

    @property
    def bridge_width_m(self) -> float:
        return self.mm_to_m(self.print.get("parts", {}).get("bridge_width_mm", 1.5))

    @property
    def min_feature_m(self) -> float:
        return self.mm_to_m(self.print["min_feature_mm"])

    @property
    def simplify_tolerance_m(self) -> float:
        frac = float(self.raw["simplify"]["tolerance_fraction"])
        return self.mm_to_m(self.print["min_feature_mm"] * frac)

    @cached_property
    def palette(self) -> list[dict]:
        pal = list(self.raw["palette"])
        if len(pal) != 4:
            raise ValueError(f"palette must have 4 entries, has {len(pal)}")
        return pal
