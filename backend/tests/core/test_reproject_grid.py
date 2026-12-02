"""The default output grid of a reprojection copies ArcMap 10.8's Project Raster rule."""
import numpy as np
import pytest

pytest.importorskip("rasterio")

from core.raster.model import Raster
from core.raster.reproject import arcmap_grid, reproject


def degree_tile(n=3600):
    """A one-degree tile at 33-34 N, 73-74 E with n x n cells (like AW3D30 N033E073)."""
    step = 1.0 / n
    return Raster(np.full((n, n), 500.0, dtype=np.float32), (step, 0, 73.0, 0, -step, 34.0), "EPSG:4326", None)


def test_grid_matches_arcmap_proje3():
    """ArcMap gave 28.6061140093 m, 3304 x 3924 cells, top-left (313152.777, 3763959.140)."""
    t, w, h = arcmap_grid("EPSG:4326", 3600, 3600, (73.0, 33.0, 74.0, 34.0), "EPSG:32643")
    assert t.a == pytest.approx(28.6061140093, abs=1e-6) and t.e == pytest.approx(-28.6061140093, abs=1e-6)
    assert (w, h) == (3304, 3924)
    assert t.c == pytest.approx(313152.777, abs=0.01) and t.f == pytest.approx(3763959.140, abs=0.01)


def test_default_reproject_uses_arcmap_grid_and_gdal_is_still_available():
    r = degree_tile(180)
    a = reproject(r, 32643, "bilinear")
    g = reproject(r, 32643, "bilinear", grid="gdal")
    assert a.crs == "EPSG:32643" and a.transform[0] == pytest.approx(-a.transform[4])
    assert (a.width * a.height) == pytest.approx(180 * 180, rel=0.02)           # cell count is kept
    assert (a.width, a.height) != (g.width, g.height) or a.transform[0] != g.transform[0]
    with pytest.raises(ValueError):
        reproject(r, 32643, "bilinear", grid="nope")
