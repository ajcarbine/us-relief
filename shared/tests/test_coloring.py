import itertools

import pytest

from usrelief.coloring import NoColoring, balanced_coloring, color_graph, validate


def test_build_coloring_valid(adj, colors):
    c = {s: v["index"] for s, v in colors["colors"].items()}
    validate(adj["neighbors"], c, 4)


def test_build_coloring_balanced(colors):
    counts = list(colors["counts"].values())
    assert len(counts) == 4
    assert max(counts) - min(counts) <= 1


def _graph(edges):
    g = {}
    for a, b in edges:
        g.setdefault(a, []).append(b)
        g.setdefault(b, []).append(a)
    return g


def test_crown_graph_beats_greedy():
    # Crown graph: bipartite, but greedy in order u1, v1, u2, v2... uses n colors.
    n = 6
    g = _graph((f"u{i}", f"v{j}") for i in range(n) for j in range(n) if i != j)
    c = color_graph(g, k=2)
    validate(g, c, 2)


def test_odd_wheel_needs_four():
    rim = [f"r{i}" for i in range(5)]
    g = _graph([(rim[i], rim[(i + 1) % 5]) for i in range(5)] + [("hub", r) for r in rim])
    with pytest.raises(NoColoring):
        color_graph(g, k=3)
    validate(g, color_graph(g, k=4), 4)


def test_k5_not_four_colorable():
    g = _graph(itertools.combinations("abcde", 2))
    with pytest.raises(NoColoring):
        balanced_coloring(g, 4)


def test_balance_cap_loosens_when_needed():
    # A star with 7 leaves: leaves must share colors, so a cap of 2 per color fails.
    g = _graph(("hub", f"l{i}") for i in range(7))
    c = balanced_coloring(g, 4)
    validate(g, c, 4)
