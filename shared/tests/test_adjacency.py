import geopandas as gpd
from shapely.geometry import box

from usrelief.adjacency import adjacency


def test_four_corners_point_contact_not_adjacent(pairs):
    assert ("AZ", "CO") not in pairs
    assert ("NM", "UT") not in pairs


def test_four_corners_edges_adjacent(pairs):
    assert ("AZ", "NM") in pairs
    assert ("AZ", "UT") in pairs
    assert ("CO", "UT") in pairs
    assert ("CO", "NM") in pairs


def test_known_pairs(pairs):
    for p in [("MI", "WI"), ("MI", "OH"), ("IN", "MI"), ("KY", "MO"), ("MA", "RI"),
              ("DE", "NJ"), ("MD", "VA"), ("ID", "WA")]:
        assert p in pairs, p
    # Borders that exist only across open water are not shared borders on a
    # shoreline-clipped map.
    for p in [("IL", "MI"), ("MI", "MN"), ("NY", "RI")]:
        assert p not in pairs, p


def test_symmetric_and_sorted(adj):
    nb = adj["neighbors"]
    for a, bs in nb.items():
        for b in bs:
            assert a in nb[b]
    assert all(p["a"] < p["b"] and p["shared_km"] > 0 for p in adj["pairs"])
    assert len(adj["pairs"]) == sum(len(v) for v in nb.values()) // 2


def test_every_state_has_a_neighbor(adj):
    assert all(adj["neighbors"].values())


def test_same_pairs_in_both_files(adj):
    assert not any(adj["missing_from"].values()), adj["missing_from"]


def test_rule_on_synthetic_grid():
    # 2x2 grid of unit squares: diagonal cells meet at one point only.
    g = gpd.GeoDataFrame({"postal": ["SW", "SE", "NW", "NE"]},
                         geometry=[box(0, 0, 1, 1), box(1, 0, 2, 1), box(0, 1, 1, 2), box(1, 1, 2, 2)])
    assert set(adjacency(g)) == {("SE", "SW"), ("NW", "SW"), ("NE", "SE"), ("NE", "NW")}
