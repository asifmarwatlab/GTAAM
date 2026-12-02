"""rasterio is imported lazily so the rest of core works without it."""


def require_rasterio():
    try:
        import rasterio
    except ImportError as exc:  # pragma: no cover
        raise ImportError(f"rasterio could not be loaded ({exc}). Install it with: pip install rasterio") from exc
    return rasterio
