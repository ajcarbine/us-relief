import json

import pytest

from usrelief.adjacency import ADJ_PATH
from usrelief.coloring import COLORS_PATH
from usrelief.config import Config
from usrelief.topo import read_topojson
from usrelief.topology import PARTS_PATH, PRINT_TOPO_PATH, TOPO_PATH


def _need(path):
    if not path.exists():
        pytest.fail(f"{path} missing: run `uv run build-shared` first", pytrace=False)
    return path


@pytest.fixture(scope="session")
def cfg():
    return Config.load()


@pytest.fixture(scope="session")
def viewer_states():
    return read_topojson(_need(TOPO_PATH))


@pytest.fixture(scope="session")
def print_states():
    return read_topojson(_need(PRINT_TOPO_PATH))


@pytest.fixture(scope="session", params=["viewer", "print"])
def states(request, viewer_states, print_states):
    """Runs a test once per geometry file."""
    return viewer_states if request.param == "viewer" else print_states


@pytest.fixture(scope="session")
def print_log():
    import geopandas as gpd
    return gpd.read_file(_need(PARTS_PATH))


@pytest.fixture(scope="session")
def adj():
    return json.loads(_need(ADJ_PATH).read_text())


@pytest.fixture(scope="session")
def pairs(adj):
    return {(p["a"], p["b"]) for p in adj["pairs"]}


@pytest.fixture(scope="session")
def colors():
    return json.loads(_need(COLORS_PATH).read_text())
