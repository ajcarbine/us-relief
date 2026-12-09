"""Build shared/build/colors.json: a balanced proper 4-coloring.

DSatur ordering with backtracking. Balance is enforced as a hard cap on each
color class: ceil(n / k) first, loosened by one only if no coloring fits.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from .adjacency import ADJ_PATH, load_neighbors
from .config import BUILD_DIR, Config

COLORS_PATH = BUILD_DIR / "colors.json"


class NoColoring(Exception):
    pass


def color_graph(
    neighbors: dict[str, list[str]], k: int = 4, cap: int | None = None,
    max_steps: int = 2_000_000,
) -> dict[str, int]:
    """Proper k-coloring with at most `cap` nodes per color (None = no cap).

    Raises NoColoring if none exists (or the step budget runs out).
    """
    nodes = sorted(neighbors)
    adj = {v: set(neighbors[v]) for v in nodes}
    for v in nodes:
        for u in adj[v]:
            if v not in adj.get(u, ()):
                raise ValueError(f"adjacency not symmetric: {v}-{u}")
    cap = len(nodes) if cap is None else cap
    color: dict[str, int] = {}
    counts = [0] * k
    steps = 0

    def pick() -> str:
        # DSatur: most distinct neighbor colors, then most uncolored neighbors.
        def key(v):
            sat = len({color[u] for u in adj[v] if u in color})
            deg = sum(1 for u in adj[v] if u not in color)
            return (-sat, -deg, v)
        return min((v for v in nodes if v not in color), key=key)

    def solve() -> bool:
        nonlocal steps
        if len(color) == len(nodes):
            return True
        steps += 1
        if steps > max_steps:
            raise NoColoring(f"step budget {max_steps} exhausted")
        v = pick()
        used = {color[u] for u in adj[v] if u in color}
        # Symmetry breaking: never open more than one fresh color at a time.
        fresh_ok = True
        for c in sorted(range(k), key=lambda c: (counts[c], c)):
            if c in used or counts[c] >= cap:
                continue
            if counts[c] == 0:
                if not fresh_ok:
                    continue
                fresh_ok = False
            color[v] = c
            counts[c] += 1
            if solve():
                return True
            del color[v]
            counts[c] -= 1
        return False

    if not solve():
        raise NoColoring(f"no {k}-coloring with at most {cap} per color")
    return color


def balanced_coloring(neighbors: dict[str, list[str]], k: int = 4) -> dict[str, int]:
    n = len(neighbors)
    for cap in range(math.ceil(n / k), n + 1):
        try:
            return color_graph(neighbors, k, cap)
        except NoColoring:
            continue
    raise NoColoring(f"graph is not {k}-colorable")


def validate(neighbors: dict[str, list[str]], color: dict[str, int], k: int = 4) -> None:
    assert set(color) == set(neighbors), "coloring does not cover every state"
    assert all(0 <= c < k for c in color.values()), "color index out of range"
    bad = [(a, b) for a in neighbors for b in neighbors[a] if a < b and color[a] == color[b]]
    if bad:
        raise AssertionError(f"neighbors share a color: {bad}")


def build(cfg: Config, adj_path: Path = ADJ_PATH) -> Path:
    neighbors = load_neighbors(adj_path)
    color = balanced_coloring(neighbors, 4)
    validate(neighbors, color, 4)
    names = [p["name"] for p in cfg.palette]
    counts = [sum(1 for c in color.values() if c == i) for i in range(4)]
    out = {
        "palette_names": names,
        "counts": dict(zip(names, counts)),
        "colors": {s: {"index": c, "name": names[c]} for s, c in sorted(color.items())},
    }
    COLORS_PATH.write_text(json.dumps(out, indent=1))
    print("colors.json: " + ", ".join(f"{n} {c}" for n, c in zip(names, counts)))
    return COLORS_PATH
