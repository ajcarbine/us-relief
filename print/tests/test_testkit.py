"""The test-print kit, built from real data into a temp dir."""

import json

import pytest

from usprint import testkit
from usprint.piece import edge_check, read_stl
from usrelief.config import Config
from usrelief.elevation import GRID_PATH


@pytest.fixture(scope="module")
def kit(tmp_path_factory):
    if not GRID_PATH.exists():
        pytest.fail(f"{GRID_PATH} missing: run `uv run fetch-elevation` first", pytrace=False)
    out = tmp_path_factory.mktemp("kit")
    cfg = Config.load()
    return cfg, out, testkit.build(cfg, out_dir=out)


def test_every_piece_watertight_and_fits(kit):
    cfg, out, recs = kit
    assert recs
    for r in recs:
        v, t = read_stl(out / r["file"])
        assert edge_check(t)["watertight"], r["file"]
        assert v[:, 2].min() == pytest.approx(0, abs=1e-5)
        assert r["fits_bed"]


def test_gap_equals_clearance_and_names(kit):
    cfg, out, recs = kit
    colors = json.loads(testkit.COLORS_PATH.read_text())["colors"]
    for r in recs:
        assert r["gap_to_neighbor_mm"] == pytest.approx(r["clearance_mm"], abs=1e-3)
        assert r["file"].endswith(f"_{r['state']}_{colors[r['state']]['name']}.stl")
    assert (out / "manifest.json").exists() and (out / "preview.png").exists()
