"""Move a raster to another coordinate system (needs rasterio)."""
from __future__ import annotations

import math

import numpy as np

from ._deps import require_rasterio
from .model import Raster

METHODS = ("nearest", "bilinear", "cubic")
GRIDS = ("arcmap", "gdal")


def arcmap_grid(crs, width: int, height: int, bounds, dst_crs):
    """The output grid ArcMap's Project Raster picks when the user leaves the cell size empty.

    Cell size = square root of (area of the projected bounding box / number of input cells), so the output keeps
    about as many cells as the input. The grid starts at the top-left corner of the projected bounding box and the
    row and column counts are rounded up. Checked against ArcMap 10.8 on AW3D30 N033E073 -> UTM 43N: cell size
    28.606114 m, 3304 x 3924 cells, same top-left corner.
    Returns (affine transform, width, height)."""
    from rasterio.transform import Affine
    from rasterio.warp import transform_bounds

    left, bottom, right, top = transform_bounds(crs, dst_crs, *bounds, densify_pts=21)
    size = math.sqrt((right - left) * (top - bottom) / (width * height))
    cols = max(1, math.ceil((right - left) / size - 1e-9))
    rows = max(1, math.ceil((top - bottom) / size - 1e-9))
    return Affine(size, 0.0, left, 0.0, -size, top), cols, rows


def reproject(raster: Raster, epsg: int, method: str = "bilinear", grid: str = "arcmap") -> Raster:
    require_rasterio()
    from rasterio.transform import Affine
    from rasterio.warp import Resampling, calculate_default_transform
    from rasterio.warp import reproject as warp

    if method not in METHODS:
        raise ValueError(f"method must be one of {METHODS}")
    if grid not in GRIDS:
        raise ValueError(f"grid must be one of {GRIDS}")
    if not raster.crs:
        raise ValueError("This raster has no coordinate system, so it cannot be reprojected.")
    dst_crs = f"EPSG:{epsg}"
    if grid == "arcmap":
        t, w, h = arcmap_grid(raster.crs, raster.width, raster.height, raster.bounds, dst_crs)
    else:                                                    # GDAL's own default (cell size from the diagonal)
        t, w, h = calculate_default_transform(raster.crs, dst_crs, raster.width, raster.height,
                                              *raster.bounds)
    dst = np.full((h, w), np.nan, dtype=np.float32)
    warp(source=raster.data, destination=dst, src_transform=Affine(*raster.transform),
         src_crs=raster.crs, dst_transform=t, dst_crs=dst_crs,
         resampling=Resampling[method], src_nodata=np.nan, dst_nodata=np.nan)
    return Raster(dst, (t.a, t.b, t.c, t.d, t.e, t.f), dst_crs, raster.nodata)
