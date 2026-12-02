"""Add Basemap through the API: a local georeferenced picture, never a web address."""
import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

API = "/api/v1"


@pytest.fixture
def photo(tmp_path):
    p = tmp_path / "photo.tif"
    data = np.zeros((3, 30, 50), np.uint8)
    data[0] = 180
    with rasterio.open(p, "w", driver="GTiff", height=30, width=50, count=3, dtype="uint8",
                       crs="EPSG:4326", transform=from_origin(72.85, 33.77, 0.0002, 0.0002)) as d:
        d.write(data)
    return str(p)


def test_add_basemap_and_get_its_picture(client, photo):
    r = client.post(f"{API}/file/add-data/basemap", json={"path": photo})
    assert r.status_code == 201
    info = r.json()
    assert info["kind"] == "basemap" and info["name"] == "photo"
    assert (info["width"], info["height"], info["crs"]) == (50, 30, "EPSG:4326")
    assert info["bounds"] == pytest.approx([72.85, 33.764, 72.86, 33.77])
    img = client.get(f"{API}/file/export/basemap-image/{info['id']}?max_pixels=800")
    assert img.status_code == 200 and img.content[:4] == b"\x89PNG"
    assert info["id"] in [l["id"] for l in client.get(f"{API}/file/add-data/layers").json()]


@pytest.mark.parametrize("address", ["https://tile.openstreetmap.org/{z}/{x}/{y}.png", "http://x/y.tif", "ftp://x/y.tif"])
def test_web_addresses_are_refused_because_the_app_is_offline(client, address):
    r = client.post(f"{API}/file/add-data/basemap", json={"path": address})
    assert r.status_code == 400 and "offline" in r.text.lower()


def test_missing_file_is_404(client, tmp_path):
    assert client.post(f"{API}/file/add-data/basemap", json={"path": str(tmp_path / "nope.tif")}).status_code == 404


def test_a_raster_is_not_a_basemap_picture(client, layer_id):
    assert client.get(f"{API}/file/export/basemap-image/{layer_id}").status_code == 400


def test_basemap_is_saved_and_reopened_with_the_project(client, photo, tmp_path):
    client.post(f"{API}/file/project/new", json={"name": "P"})
    lid = client.post(f"{API}/file/add-data/basemap", json={"path": photo, "name": "Islamabad photo"}).json()["id"]
    path = str(tmp_path / "bm.gtm")
    assert client.post(f"{API}/file/project/save-as", json={"path": path}).json()["saved_layers"] == 1
    client.post(f"{API}/file/project/new", json={"name": "Other"})
    opened = client.post(f"{API}/file/project/open", json={"path": path}).json()
    assert opened["missing_layers"] == []
    got = {l["id"]: l for l in client.get(f"{API}/file/add-data/layers").json()}
    assert got[lid]["kind"] == "basemap" and got[lid]["name"] == "Islamabad photo" and got[lid]["width"] == 50
