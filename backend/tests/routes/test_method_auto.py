"""Slope / Aspect method 'auto': geodesic on a degree DEM, planar on a projected one."""
import numpy as np

from schemas.analysis_schemas import AspectRequest, SlopeRequest
from services import analysis_service as svc
from shared.layer_store import add_raster_layer, get_raster_layer
from tests.conftest import make_hill


def _data(res):
    return get_raster_layer(res["layer"]["id"]).raster.data


def test_default_method_is_auto():
    assert SlopeRequest(layer_id="x").method == "auto"
    assert AspectRequest(layer_id="x").method == "auto"


def test_auto_is_geodesic_on_a_degree_dem(client):
    lid = add_raster_layer(make_hill(geographic=True), "deg").id
    auto, geo, planar = (_data(svc.slope(lid, "degrees", m)) for m in ("auto", "geodesic", "planar"))
    assert np.array_equal(auto, geo, equal_nan=True)
    assert not np.array_equal(auto, planar, equal_nan=True)
    a_auto, a_geo = (_data(svc.aspect(lid, True, m)) for m in ("auto", "geodesic"))
    assert np.array_equal(a_auto, a_geo, equal_nan=True)


def test_auto_is_planar_on_a_projected_dem(client):
    lid = add_raster_layer(make_hill(geographic=False), "utm").id
    assert np.array_equal(_data(svc.slope(lid, "degrees", "auto")), _data(svc.slope(lid, "degrees", "planar")), equal_nan=True)
    assert np.array_equal(_data(svc.aspect(lid, True, "auto")), _data(svc.aspect(lid, True, "planar")), equal_nan=True)


def test_explicit_method_is_respected_on_a_degree_dem(client):
    lid = add_raster_layer(make_hill(geographic=True), "deg").id
    res = svc.slope(lid, "degrees", "planar")
    assert "geodesic" not in res["layer"]["name"]
