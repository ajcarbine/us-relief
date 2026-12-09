from shapely.geometry import shape

from usrelief.viewer_data import states_geojson, viewer_config


def test_viewer_states_match_shared(cfg, colors, viewer_states):
    gj = states_geojson(cfg)
    feats = {f["properties"]["postal"]: f for f in gj["features"]}
    assert sorted(feats) == sorted(cfg.included)
    for postal, f in feats.items():
        p = f["properties"]
        idx = colors["colors"][postal]["index"]
        assert p["color_index"] == idx
        assert p["color"] == cfg.palette[idx]["hex"]
        # Real geography: same number of parts as states.topojson (islands kept).
        src = viewer_states.set_index("postal").geometry[postal]
        assert len(getattr(shape(f["geometry"]), "geoms", [0])) == len(getattr(src, "geoms", [0]))


def test_viewer_states_are_lower48_lonlat(cfg):
    for f in states_geojson(cfg)["features"]:
        minx, miny, maxx, maxy = shape(f["geometry"]).bounds
        assert -125.5 < minx and maxx < -66.5 and 24 < miny and maxy < 49.5, f["properties"]["postal"]


def test_viewer_config_comes_from_toml(cfg):
    vc = viewer_config(cfg)
    assert vc["vertical_exaggeration"] == cfg.raw["scale"]["vertical_exaggeration"]
    assert [p["hex"] for p in vc["palette"]] == [p["hex"] for p in cfg.palette]
    assert vc["included"] == cfg.included
