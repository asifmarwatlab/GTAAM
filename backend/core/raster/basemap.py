"""A basemap picture: a georeferenced colour image (satellite photo, scanned map ...) drawn under the DEM.

It is always a file on this computer - the app never fetches a map from the internet.
Pure functions: no FastAPI, no layer store.
"""
from __future__ import annotations

import math

import numpy as np

from .crs import metres_per_degree
from ._deps import require_rasterio


def basemap_facts(path) -> dict:
    """Size, place and coordinate system of the image (reads no pixels)."""
    rasterio = require_rasterio()
    try:
        src = rasterio.open(str(path))
    except Exception as exc:
        raise ValueError(f"Could not open that file as an image: {exc}") from exc
    with src:
        if src.crs is None:
            raise ValueError("This image has no coordinate system, so it cannot be placed under the DEM. "
                             "Use a georeferenced image such as a GeoTIFF.")
        t = src.transform
        if t.b or t.d:
            raise ValueError("This image is rotated. Re-save it north-up (for example with gdalwarp) and add it again.")
        b = src.bounds
        pw, ph = abs(t.a), abs(t.e)
        if src.crs.is_geographic:
            m_lon, m_lat = metres_per_degree((b.bottom + b.top) / 2)
            size_m = (pw * m_lon, ph * m_lat)
        else:
            size_m = (pw, ph)
        return {"width": src.width, "height": src.height, "bounds": [b.left, b.bottom, b.right, b.top],
                "crs": src.crs.to_string(), "pixel_size": [pw, ph], "pixel_size_m": list(size_m),
                "bands": src.count}


def read_basemap_rgba(path, max_pixels: int = 4_000_000) -> np.ndarray:
    """The image as an 8-bit RGBA array (rows, columns, 4). Big images are shrunk to about max_pixels.

    One band is shown as grey; three or more bands as red, green, blue (the first three).
    Pixels the file marks as empty (nodata or a transparent alpha band) get alpha 0.
    Anything that is not 8-bit is stretched from its 2nd to its 98th percentile.
    """
    rasterio = require_rasterio()
    from rasterio.enums import Resampling
    try:
        src = rasterio.open(str(path))
    except Exception as exc:
        raise ValueError(f"Could not open that file as an image: {exc}") from exc
    with src:
        h, w = src.height, src.width
        if h * w > max_pixels:
            k = math.sqrt(max_pixels / (h * w))
            h, w = max(1, int(h * k)), max(1, int(w * k))
        bands = [1] if src.count < 3 else [1, 2, 3]
        data = src.read(bands, out_shape=(len(bands), h, w), resampling=Resampling.average)
        valid = src.dataset_mask(out_shape=(h, w), resampling=Resampling.nearest) > 0
    if data.dtype != np.uint8:
        f = data.astype(np.float64)
        sample = f[:, valid] if valid.any() else f.reshape(len(bands), -1)
        lo, hi = np.percentile(sample, [2, 98])
        data = np.clip((f - lo) / ((hi - lo) or 1.0), 0, 1) * 255
        data = data.round().astype(np.uint8)
    if len(bands) == 1:
        data = np.repeat(data, 3, axis=0)
    rgba = np.empty((h, w, 4), dtype=np.uint8)
    rgba[..., :3] = np.moveaxis(data, 0, -1)
    rgba[..., 3] = np.where(valid, 255, 0)
    return rgba
