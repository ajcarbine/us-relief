"""Build every shared output: fetch, topology, adjacency, coloring, preview."""

from __future__ import annotations

from . import adjacency, coloring, fetch, preview, topology
from .config import Config


def main() -> None:
    cfg = Config.load()
    fetch.fetch(cfg)
    topology.build(cfg)
    adjacency.build()
    coloring.build(cfg)
    preview.build(cfg)


if __name__ == "__main__":
    main()
