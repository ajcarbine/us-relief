"""Elevation (metres) -> relief height on the print (mm above the base).

Linear for now: h * exaggeration / scale. The nonlinear model in #7 replaces
`relief_mm`; every caller goes through it so prints and the viewer agree.
"""

from __future__ import annotations

import numpy as np

from .config import Config


def relief_mm(h_m, cfg: Config, exaggeration: float | None = None) -> np.ndarray:
    ex = float(cfg.raw["scale"]["vertical_exaggeration"] if exaggeration is None else exaggeration)
    h = np.maximum(np.asarray(h_m, dtype=float), float(cfg.raw["elevation"]["floor_m"]))
    return h * ex / cfg.scale_denominator * 1000.0
