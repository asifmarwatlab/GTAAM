"""Length of every line in a vector layer, compared with ArcMap 10.8 Polyline.getLength("GEODESIC", "METERS")
on test_lines.shp (WGS 84)."""
import pytest

from shared.layer_store import add_raster_layer, add_vector_layer
from tests.conftest import make_hill

ARCMAP = {"short": 5722.69, "long": 115754.26, "bends": 110497.63}


def _line(name, coords):
    return {"type": "Feature", "properties": {"NAME": name},
            "geometry": {"type": "LineString", "coordinates": coords}}


def _test_lines():
    return {"type": "FeatureCollection", "features": [
        _line("short", [(73.2, 33.3), (73.25, 33.33)]),
        _line("long", [(73.1, 33.1), (73.9, 33.9)]),
        _line("bends", [(73.1, 33.2), (73.3, 33.5), (73.5, 33.3), (73.8, 33.6)]),
    ]}


def test_layer_lengths_match_arcmap(client):
    layer = add_vector_layer(_test_lines(), "test_lines")
    body = client.get(f"/api/v1/analysis/measure/vector-lengths/{layer.id}").json()
    assert body["method"] == "geodesic" and body["unit"] == "m"
    for name, row in zip(ARCMAP, body["features"]):
        assert row["length"] == pytest.approx(ARCMAP[name], abs=0.01)
    assert body["total"] == pytest.approx(sum(ARCMAP.values()), abs=0.03)


def test_layer_lengths_in_kilometres(client):
    layer = add_vector_layer(_test_lines(), "test_lines")
    body = client.get(f"/api/v1/analysis/measure/vector-lengths/{layer.id}?units=kilometres").json()
    assert body["unit"] == "km"
    assert body["features"][1]["length"] == pytest.approx(115.75426, abs=1e-5)


def test_multiline_adds_its_parts_and_points_have_no_length(client):
    data = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {}, "geometry": {"type": "MultiLineString", "coordinates": [
            [(73.2, 33.3), (73.25, 33.33)], [(73.1, 33.1), (73.9, 33.9)]]}},
        {"type": "Feature", "properties": {}, "geometry": {"type": "Point", "coordinates": (73.2, 33.3)}},
    ]}
    body = client.get(f"/api/v1/analysis/measure/vector-lengths/{add_vector_layer(data, 'm').id}").json()
    assert body["features"][0]["length"] == pytest.approx(5722.69 + 115754.26, abs=0.02)
    assert body["features"][1]["length"] == 0


def test_tool_layer_on_a_projected_dem_is_measured_flat(client):
    dem = add_raster_layer(make_hill(geographic=False), "utm")
    data = {"type": "FeatureCollection", "features": [_line("a", [(0, 0), (30, 40)])]}
    layer = add_vector_layer(data, "contours", derived_from=dem.id, tool="contours")
    body = client.get(f"/api/v1/analysis/measure/vector-lengths/{layer.id}").json()
    assert body["method"] == "planar"
    assert body["features"][0]["length"] == pytest.approx(50.0)


def test_a_raster_is_not_a_line_layer(client):
    dem = add_raster_layer(make_hill(geographic=False), "utm")
    assert client.get(f"/api/v1/analysis/measure/vector-lengths/{dem.id}").status_code == 400
