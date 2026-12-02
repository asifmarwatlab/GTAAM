from __future__ import annotations

from ..http import clean
from .base import Endpoints


class FileApi(Endpoints):
    """File tab: Project, Add Data, Export, Workspace."""

    # ---- Project ----
    def project_info(self) -> dict:
        return self._h.get("/file/project")

    def new_project(self, name: str = "Untitled project") -> dict:
        return self._h.post("/file/project/new", json={"name": name})

    def open_project(self, path: str) -> dict:
        """Returns the project info plus `missing_layers` (files that could not be found)."""
        return self._h.post("/file/project/open", json={"path": path})

    def save_project(self, path: str | None = None, gui: dict | None = None,
                     name: str | None = None) -> dict:
        """Save over the current file (or to `path`). Tool results are stored in a
        `<project>_data` folder beside it. `gui` = the window's own state (kept in the file)."""
        return self._h.post("/file/project/save", json={"path": path, "gui": gui, "name": name})

    def save_project_as(self, path: str, gui: dict | None = None, name: str | None = None) -> dict:
        return self._h.post("/file/project/save-as", json={"path": path, "gui": gui, "name": name})

    # ---- Project Settings (saved inside the project file) ----
    def project_settings(self) -> dict:
        """{"analyze_in_utm": False, "utm_zone": "auto", "resampling": "bilinear"}"""
        return self._h.get("/file/project/settings")

    def update_project_settings(self, **changes) -> dict:
        """Change only the fields given, e.g. update_project_settings(analyze_in_utm=True, slope_unit="percent").
        Fields: analyze_in_utm, utm_zone ("auto"/"43N"), resampling, distance_unit, area_unit, height_unit,
        slope_unit, slope_method, hillshade_azimuth, hillshade_altitude, contour_interval,
        decimal_places, scale_bar, coordinate_format, author, auto_save_minutes, preview_resolution,
        memory_limit_mb. See docs/PROJECT_SETTINGS.md for the allowed values."""
        return self._h.put("/file/project/settings", json=clean(changes))

    def utm_preview(self, layer_id: str, zone: str | None = None) -> dict:
        """Which UTM zone 'Analyze in UTM' would use for a layer: {"applies", "zone", "epsg", "reason"}.
        `zone` previews one that is not saved yet ("auto" or "43N")."""
        return self._h.get("/file/project/settings/utm-preview", params=clean({"layer_id": layer_id, "zone": zone}))

    # ---- Add Data ----
    def add_raster(self, path: str, name: str | None = None) -> dict:
        """Load a DEM. Returns the layer info (use its "id" for every other call)."""
        return self._h.post("/file/add-data/raster", json=clean({"path": path, "name": name}))

    def add_vector(self, path: str, name: str | None = None, layer: str | None = None) -> dict:
        return self._h.post("/file/add-data/vector", json=clean({"path": path, "name": name, "layer": layer}))

    def vector_layers(self, path: str) -> dict:
        """Layer names inside a GeoPackage / geodatabase / DXF ({"layers": []} for single-layer files)."""
        return self._h.get("/file/add-data/vector-layers", params={"path": path})

    def add_basemap(self, path: str, name: str | None = None) -> dict:
        """A georeferenced image file (GeoTIFF ...) drawn under the DEM. Files only: the app is offline."""
        return self._h.post("/file/add-data/basemap", json=clean({"path": path, "name": name}))

    def basemap_image(self, layer_id: str, max_pixels: int | None = None) -> bytes:
        """The basemap as a colour PNG (transparent where the file has no data)."""
        return self._h.get(f"/file/export/basemap-image/{layer_id}", expect="bytes",
                           params={"max_pixels": max_pixels})

    def layers(self) -> list[dict]:
        """All layers, top of the drawing order first (feeds the Layers panel)."""
        return self._h.get("/file/add-data/layers")

    def reorder_layers(self, layer_ids: list[str]) -> list[dict]:
        return self._h.put("/file/add-data/layers/order", json={"layer_ids": layer_ids})

    def update_layer(self, layer_id: str, *, name: str | None = None, visible: bool | None = None,
                     opacity: float | None = None) -> dict:
        return self._h.patch(f"/file/add-data/layers/{layer_id}",
                             json=clean({"name": name, "visible": visible, "opacity": opacity}))

    def remove_layer(self, layer_id: str) -> dict:
        return self._h.delete(f"/file/add-data/layers/{layer_id}")

    def layer_geojson(self, layer_id: str, crs: str | None = None) -> dict:
        """The lines/features of a vector layer (e.g. contours, seamline)."""
        return self._h.get(f"/file/add-data/layers/{layer_id}/geojson",
                           params={"crs": crs} if crs else None)

    def layer_shapes(self, layer_id: str, raster: str | None = None, width: int | None = None,
                     height: int | None = None, fit_width: int = 768, fit_height: int = 512) -> dict:
        """Shapes of a vector layer in drawing cells (lined up with a raster's picture, or fitted)."""
        params = {"fit_width": fit_width, "fit_height": fit_height}
        if raster:
            params.update(raster=raster, width=width, height=height)
        return self._h.get(f"/file/add-data/layers/{layer_id}/shapes", params=params)

    def layer_attributes(self, layer_id: str, offset: int = 0, limit: int = 500, sort: str | None = None,
                         descending: bool = False, fields: list[str] | None = None) -> dict:
        """Attribute table rows of a vector layer (one page, optionally sorted)."""
        params = {"offset": offset, "limit": limit, "descending": descending}
        if sort:
            params["sort"] = sort
        if fields:
            params["fields"] = ",".join(fields)
        return self._h.get(f"/file/add-data/layers/{layer_id}/attributes", params=params)

    def identify(self, layer_id: str, x: float, y: float, tolerance: float, crs: str = "EPSG:4326") -> dict:
        """The top-most feature under a point and its attributes."""
        return self._h.post(f"/file/add-data/layers/{layer_id}/identify",
                            json={"x": x, "y": y, "tolerance": tolerance, "crs": crs})

    def layer_display(self, layer_id: str, bins: int = 30) -> dict:
        """Ramp, statistics and histogram needed to draw a raster layer."""
        return self._h.get(f"/file/add-data/layers/{layer_id}/display", params={"bins": bins})

    def pixel_value(self, layer_id: str, row: int, col: int) -> dict:
        """A raster cell's value and centre coordinates."""
        return self._h.get(f"/file/add-data/layers/{layer_id}/pixel", params={"row": row, "col": col})

    # ---- Export ----
    def map_image(self, layer_id: str, ramp: str = "terrain", vmin: float | None = None,
                  vmax: float | None = None, max_pixels: int | None = None) -> bytes:
        """PNG bytes. In Qt: QPixmap.loadFromData(png)."""
        return self._h.get(f"/file/export/map-image/{layer_id}", expect="bytes",
                           params={"ramp": ramp, "vmin": vmin, "vmax": vmax, "max_pixels": max_pixels})

    def export_elevations(self, layer_id: str, path: str, fmt: str = "geotiff",
                          nodata: float | None = None) -> dict:
        """fmt: "geotiff" | "ascii" | "xyz"."""
        return self._h.post("/file/export/elevations",
                            json={"layer_id": layer_id, "path": path, "format": fmt, "nodata": nodata})

    def export_vector(self, layer_id: str, path: str, fmt: str = "geojson") -> dict:
        """fmt: "geojson" | "shapefile" | "gpkg" | "csv" (points only)."""
        return self._h.post("/file/export/vector", json={"layer_id": layer_id, "path": path, "format": fmt})

    def statistics(self, layer_id: str, fmt: str = "json"):
        """fmt="json" -> dict, fmt="csv" -> str."""
        return self._h.get(f"/file/export/statistics/{layer_id}", params={"format": fmt},
                           expect="text" if fmt == "csv" else "json")

    # ---- Workspace ----
    def reset_workspace(self) -> dict:
        return self._h.post("/file/workspace/reset")

    def set_fullscreen(self, enabled: bool) -> dict:
        return self._h.put("/file/workspace/fullscreen", json={"enabled": enabled})

    def exit_app(self) -> dict:
        """Ask whether there are unsaved changes: {"unsaved_changes": bool, ...}."""
        return self._h.post("/file/workspace/exit")
