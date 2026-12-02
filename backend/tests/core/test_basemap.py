"""Basemap: a georeferenced colour picture on this computer, drawn under the DEM."""
import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from core.raster.basemap import basemap_facts, read_basemap_rgba


def _tif(path, data, crs="EPSG:4326", transform=None, nodata=None):
    data = np.asarray(data)
    if data.ndim == 2:
        data = data[None]
    transform = transform or from_origin(73.0, 33.8, 0.001, 0.001)
    with rasterio.open(path, "w", driver="GTiff", height=data.shape[1], width=data.shape[2], count=data.shape[0],
                       dtype=data.dtype, crs=crs, transform=transform, nodata=nodata) as dst:
        dst.write(data)
    return str(path)


def _rgb(h=40, w=60):
    a = np.zeros((3, h, w), np.uint8)
    a[0], a[1], a[2] = 200, 100, 50
    return a


def test_facts_give_place_and_ground_size(tmp_path):
    f = basemap_facts(_tif(tmp_path / "a.tif", _rgb()))
    assert (f["width"], f["height"], f["crs"]) == (60, 40, "EPSG:4326")
    assert f["bounds"] == pytest.approx([73.0, 33.76, 73.06, 33.8])
    assert f["pixel_size_m"][1] == pytest.approx(0.001 * 111_000, rel=0.01)     # about 111 m per 0.001 deg north-south
    assert f["pixel_size_m"][0] < f["pixel_size_m"][1]                          # east-west is shorter at 33.8 N


def test_rgb_is_kept_and_fully_opaque(tmp_path):
    rgba = read_basemap_rgba(_tif(tmp_path / "a.tif", _rgb()))
    assert rgba.shape == (40, 60, 4)
    assert tuple(rgba[5, 5]) == (200, 100, 50, 255)


def test_one_band_is_shown_as_grey(tmp_path):
    rgba = read_basemap_rgba(_tif(tmp_path / "g.tif", np.full((10, 10), 77, np.uint8)))
    assert tuple(rgba[0, 0]) == (77, 77, 77, 255)


def test_empty_pixels_are_transparent(tmp_path):
    a = _rgb(10, 10)
    a[:, :, :4] = 0                       # the first four columns are empty
    rgba = read_basemap_rgba(_tif(tmp_path / "n.tif", a, nodata=0))
    assert (rgba[:, :4, 3] == 0).all() and (rgba[:, 4:, 3] == 255).all()


def test_big_images_are_shrunk(tmp_path):
    rgba = read_basemap_rgba(_tif(tmp_path / "b.tif", _rgb(200, 300)), max_pixels=6000)
    assert rgba.shape[0] * rgba.shape[1] <= 6000 and rgba.shape[1] > rgba.shape[0]


def test_16_bit_is_stretched_to_8_bit(tmp_path):
    a = np.tile(np.linspace(1000, 3000, 50).astype(np.uint16), (50, 1))
    rgba = read_basemap_rgba(_tif(tmp_path / "s.tif", a))
    assert rgba[0, 0, 0] < 10 and rgba[0, -1, 0] > 245


def test_image_without_coordinate_system_is_refused(tmp_path):
    with rasterio.open(tmp_path / "p.tif", "w", driver="GTiff", height=5, width=5, count=1, dtype="uint8") as d:
        d.write(np.zeros((1, 5, 5), np.uint8))
    with pytest.raises(ValueError, match="coordinate system"):
        basemap_facts(tmp_path / "p.tif")


def test_rotated_image_is_refused(tmp_path):
    from affine import Affine
    p = _tif(tmp_path / "r.tif", _rgb(), transform=Affine(0.001, 0.0002, 73.0, 0.0002, -0.001, 33.8))
    with pytest.raises(ValueError, match="rotated"):
        basemap_facts(p)
