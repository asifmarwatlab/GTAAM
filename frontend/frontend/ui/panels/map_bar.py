from __future__ import annotations
from collections import OrderedDict
import numpy as np
from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QBrush, QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPolygonF,
    QTransform,
)
from PyQt6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QMenu, QPushButton, QToolButton,
    QVBoxLayout, QWidget,
)

from ui.panels import map_geometry
from ui.panels.icon_generator import icon, pixmap
from ui.panels.layer_statistics import LAYER_MIME, SampleWorkspace, _project_defaults, fmt, to_dms

PX_METERS = 0.000264583      

# ----------------------------------------------------------------------------
# canvas
# ----------------------------------------------------------------------------
# One colour per Elevation Profile line; the profile graph uses the same colours.
PROFILE_COLORS = ["#1f6f9a", "#e07b00", "#2e9e5b", "#b5379b", "#d6453d", "#6c5ce7", "#0f9fa6", "#8a6d1f"]
MEASURE_COLOR = "#e07b00"


class MapCanvas(QWidget):
    pixelMoved = pyqtSignal(float, float)     
    viewChanged = pyqtSignal()
    regionsChanged = pyqtSignal()
    measureChanged = pyqtSignal(list, bool)   # points so far (cells), line finished?
    measureShapeRemoved = pyqtSignal(int)     # a finished line was opened again: its id
    shapeClicked = pyqtSignal(int)            # Ctrl+click on a kept profile line: its position (0, 1, 2 ...)
    measuresCleared = pyqtSignal()            # all the kept lines were dropped (a new one started with "keep" off)
    modeChanged = pyqtSignal(str)
    hintChanged = pyqtSignal(str)             
    statusMessage = pyqtSignal(str)

    MIN_SCALE, MAX_SCALE = 0.0005, 80.0

    def __init__(self, ws: SampleWorkspace) -> None:
        super().__init__()
        self.ws = ws
        self.scale = 1.0
        self.ox = 0.0
        self.oy = 0.0
        self.mode = "explore"                 # explore | draw | select
        self.draft: list[tuple[float, float]] = []
        self.measure_done = False             # a measured line is finished and stays on the map
        self.measure_kind = "line"            # line (Distance) or polygon (Area)
        self.measure_shapes: list[dict] = []  # finished measurements that stay on the map: {kind, pts, label}
        self.keep_measure = True              # every finished line or area stays on the map while the tool is active
        self.color_shapes = False             # Elevation Profile: each line gets its own colour
        self._shape_counter = 0               # every kept shape gets the next number (1, 2, 3 ...)
        self.selected_shape_pos: int | None = None   # the profile line whose numbers are shown (drawn thicker)
        self._hints_shown: set[str] = set()    # measure instructions are shown the first time only
        self._zoom_start = None               # corner of the zoom box being dragged (screen position)
        self._zoom_end = None
        self.swipe_frac = 0.5                 # Swipe tool: divider position as a fraction of the width
        self._swipe_drag = False
        self._swipe_name = ""
        self.hover: tuple[float, float] | None = None
        self.selected_region = -1
        self.preview: str | None = None        # None | "edit" | "mosaic"
        self.selected_layer_id: str | None = None
        self._press: QPointF | None = None
        self._dragged = False
        self._dbl = False
        self._imgs: dict = {}
        self._paths: list | None = None
        self._fitted = False
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(320, 240)
        self._update_cursor()

    # ----- view maths -------------------------------------------------------
    def to_cell(self, x: float, y: float) -> tuple[float, float]:
        return (x - self.ox) / self.scale, (y - self.oy) / self.scale

    def to_screen(self, cx: float, cy: float) -> QPointF:
        return QPointF(cx * self.scale + self.ox, cy * self.scale + self.oy)

    def ground_cell(self) -> float:
        """Metres on the ground covered by one map cell (the backend supplies the real size)."""
        lyr = self.ws.reference_raster()          # the canvas counts in cells of this raster
        if lyr is None or not (lyr.pixel_size_m and lyr.source_width):
            lyr = next((l for l in self.ws.layers if l.id == self.selected_layer_id), None)
        if lyr is None or not (lyr.pixel_size_m and lyr.rgba is not None and lyr.source_width):
            lyr = next((l for l in self.ws.rasters()
                        if l.pixel_size_m and l.rgba is not None and l.source_width), None)
        if lyr is None:
            return self.ws.CELL                     # sample data: fixed cell size
        return lyr.pixel_size_m[0] * lyr.source_width / lyr.rgba.shape[1]

    def meters_per_pixel(self) -> float:
        return self.ground_cell() / self.scale

    def scale_denominator(self) -> float:
        return self.meters_per_pixel() / PX_METERS

    def fit(self, extent: tuple[float, float, float, float] | None = None) -> None:
        x0, y0, x1, y1 = extent or self.ws.extent_cells()
        w, h = max(self.width(), 1), max(self.height(), 1)
        ew, eh = max(x1 - x0, 1), max(y1 - y0, 1)
        self.scale = max(self.MIN_SCALE, min(self.MAX_SCALE, min(w / ew, h / eh) * 0.9))
        self.ox = w / 2 - (x0 + ew / 2) * self.scale
        self.oy = h / 2 - (y0 + eh / 2) * self.scale
        self._fitted = True
        self.update()
        self.viewChanged.emit()

    def view_extent(self) -> tuple[float, float, float, float]:
        """The part of the map on screen, in canvas cells (x0, y0, x1, y1). This is what a bookmark keeps."""
        x0, y0 = self.to_cell(0, 0)
        x1, y1 = self.to_cell(max(self.width(), 1), max(self.height(), 1))
        return x0, y0, x1, y1

    def zoom_to_extent(self, extent) -> None:
        """Show exactly this area (canvas cells), centred, with no extra margin."""
        x0, y0, x1, y1 = extent
        w, h = max(self.width(), 1), max(self.height(), 1)
        ew, eh = max(x1 - x0, 1e-9), max(y1 - y0, 1e-9)
        self.scale = max(self.MIN_SCALE, min(self.MAX_SCALE, min(w / ew, h / eh)))
        self.ox = w / 2 - (x0 + ew / 2) * self.scale
        self.oy = h / 2 - (y0 + eh / 2) * self.scale
        self._fitted = True
        self.update()
        self.viewChanged.emit()

    def zoom_by(self, factor: float, anchor: QPointF | None = None) -> None:
        a = anchor or QPointF(self.width() / 2, self.height() / 2)
        cx, cy = self.to_cell(a.x(), a.y())
        self.scale = max(self.MIN_SCALE, min(self.MAX_SCALE, self.scale * factor))
        self.ox = a.x() - cx * self.scale
        self.oy = a.y() - cy * self.scale
        self.update()
        self.viewChanged.emit()

    def set_scale_denominator(self, denom: float) -> None:
        a = QPointF(self.width() / 2, self.height() / 2)
        cx, cy = self.to_cell(a.x(), a.y())
        self.scale = max(self.MIN_SCALE, min(self.MAX_SCALE, self.ground_cell() / (denom * PX_METERS)))
        self.ox = a.x() - cx * self.scale
        self.oy = a.y() - cy * self.scale
        self.update()
        self.viewChanged.emit()

    def zoom_to_layer(self, lid: str) -> None:
        lyr = self.ws.layer(lid)
        if lyr.group in ("raster", "basemap"):
            shape = lyr.data.shape if lyr.data is not None else (
                lyr.rgba.shape[:2] if lyr.rgba is not None else None
            )
            t = self.ws.placement(lyr)
            if shape is not None and t is not None:
                self.fit(map_geometry.canvas_box(t, (shape[1], shape[0])))
            elif shape is not None:
                self.fit((lyr.col0, 0, lyr.col0 + shape[1], shape[0]))
            else:
                self.fit()
        elif lid == "regions" and self.ws.regions:
            pts = [p for poly in self.ws.regions for p in poly]
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            self.fit((min(xs) - 20, min(ys) - 20, max(xs) + 20, max(ys) + 20))
        elif lyr.shapes:
            x0, y0, x1, y1 = lyr.shapes["view"]
            self.fit((x0, y0, x1, y1))
        elif lyr.group == "vector" and lyr.vector_lines:
            self.fit((0, 0, lyr.source_width or 1, lyr.source_height or 1))
        else:
            self.fit()

    # ----- modes ------------------------------------------------------------
    def set_mode(self, mode: str) -> None:
        if mode not in ("draw", "measure") or mode != self.mode:
            self.draft.clear()
            self.measure_done = False
            self.measure_shapes.clear()
        hints = {
            "draw": "Click to add vertices · Double-click to finish · Esc to cancel",
            "measure": "Click points along the line · Double-click to finish · Right-click removes the last point · Esc to cancel",
            "zoom_in": "Drag a box around the area to zoom in to it · Click to zoom in · Esc to stop",
            "zoom_out": "Drag a box to zoom out (the view shrinks into the box) · Click to zoom out · Esc to stop",
            "swipe": "Drag the line left or right to compare the top layer with the layers below it · Esc to stop",
        }
        if self.measure_kind == "polygon":
            hints["measure"] = ("Click the corners of the area · Double-click to finish · "
                               "Right-click removes the last point · Esc to cancel")
        elif self.color_shapes:
            hints["measure"] = ("Click points along the line · Double-click to finish · Right-click removes the last point · "
                               "Ctrl+click a line to see its numbers · Esc to cancel")
        text = hints.get(mode, "")
        if mode == "measure":           # the measure instructions only appear the first time each tool is used
            key = f"measure-{self.measure_kind}"
            if key in self._hints_shown:
                text = ""
            else:
                self._hints_shown.add(key)
        self.hintChanged.emit(text)
        self.mode = mode
        self._update_cursor()
        self.modeChanged.emit(mode)
        self.update()

    def start_measure(self, kind: str, keep: bool = True, colored: bool = False) -> None:
        """Distance ("line") or Area ("polygon"): start a fresh measuring session on the map.
        keep=True: every finished line or area stays on the map while the tool is active."""
        self.measure_kind = kind
        self.keep_measure = keep
        self.color_shapes = colored
        self._shape_counter = 0
        self.selected_shape_pos = None
        self.draft.clear()
        self.measure_shapes.clear()
        self.measure_done = False
        self.set_mode("measure")
        self.update()

    def _update_cursor(self) -> None:
        self.setCursor({"explore": Qt.CursorShape.OpenHandCursor,
                        "draw": Qt.CursorShape.CrossCursor,
                        "measure": Qt.CursorShape.CrossCursor,
                        "zoom_in": Qt.CursorShape.CrossCursor,
                        "zoom_out": Qt.CursorShape.CrossCursor,
                        "swipe": Qt.CursorShape.OpenHandCursor,
                        "select": Qt.CursorShape.PointingHandCursor}[self.mode])

    def set_preview(self, kind: str | None) -> None:
        self.preview = kind
        self.update()

    def _hit_shape(self, pos: QPointF, reach: float = 9.0) -> int | None:
        """The kept line nearest to a screen position (within a few pixels), or None."""
        best, best_d = None, reach
        for i, shape in enumerate(self.measure_shapes):
            pts = [self.to_screen(x, y) for x, y in shape["pts"]]
            for a, b in zip(pts, pts[1:]):
                dx, dy = b.x() - a.x(), b.y() - a.y()
                L2 = dx * dx + dy * dy
                t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((pos.x() - a.x()) * dx + (pos.y() - a.y()) * dy) / L2))
                d = ((pos.x() - (a.x() + t * dx)) ** 2 + (pos.y() - (a.y() + t * dy)) ** 2) ** 0.5
                if d < best_d:
                    best, best_d = i, d
        return best

    def _draft_color(self) -> str:
        """Colour of the line being drawn (or just finished): its own colour for Elevation Profile."""
        if not self.color_shapes:
            return MEASURE_COLOR
        n = len(self.measure_shapes) - 1 if self.measure_done else len(self.measure_shapes)
        return PROFILE_COLORS[max(n, 0) % len(PROFILE_COLORS)]

    def _draw_measure_label(self, p: QPainter, spts, is_area: bool, text: str, color: str = MEASURE_COLOR) -> None:
        """A small tag with the result, at the middle of a line or the centre of an area."""
        if not text or len(spts) < 2:
            return
        if is_area and len(spts) >= 3:
            c = QPolygonF(spts).boundingRect().center()
        else:
            a, b = spts[len(spts) // 2 - 1], spts[len(spts) // 2]
            c = QPointF((a.x() + b.x()) / 2, (a.y() + b.y()) / 2)
        f = QFont(self.font())
        f.setPointSizeF(9.5)
        f.setBold(True)
        p.setFont(f)
        w = p.fontMetrics().horizontalAdvance(text) + 16
        box = QRectF(c.x() - w / 2, c.y() - 28, w, 22)
        p.setPen(QPen(QColor(color), 1.4))
        p.setBrush(QColor(255, 255, 255, 235))
        p.drawRoundedRect(box, 6, 6)
        p.setPen(QColor("#1b2530"))
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)

    def set_measure_label(self, text: str) -> None:
        """Result text (for example "42.5 km") written on the shape that was just finished."""
        if self.measure_done and self.measure_shapes:
            self.measure_shapes[-1]["label"] = text
            self.update()

    def set_shape_label(self, sid: int, text: str) -> None:
        for shape in self.measure_shapes:
            if shape.get("id") == sid:
                shape["label"] = text
                self.update()
                return

    def remove_measure_shape(self, sid: int) -> None:
        """The user discarded one kept line or area (the x on its card)."""
        for i, shape in enumerate(self.measure_shapes):
            if shape.get("id") == sid:
                was_current = self.measure_done and i == len(self.measure_shapes) - 1
                del self.measure_shapes[i]
                if was_current:                        # it is also the line shown as "just finished"
                    self.draft.clear()
                    self.measure_done = False
                    self.update()
                    self.measureChanged.emit([], False)
                self.update()
                return

    def clear_measure_shapes(self) -> None:
        """Discard every kept line or area."""
        had_current = self.measure_done
        self.measure_shapes.clear()
        if had_current:
            self.draft.clear()
            self.measure_done = False
            self.measureChanged.emit([], False)
        self.update()

    def cancel_draw(self) -> None:
        self.measure_shapes.clear()
        if self.draft:
            self.draft.clear()
            self.update()
            self.statusMessage.emit("Drawing cancelled")
        self._zoom_start = self._zoom_end = None
        if self.mode in ("draw", "measure", "zoom_in", "zoom_out", "swipe"):
            self.set_mode("explore")
        self.update()

    def finish_polygon(self) -> None:
        if len(self.draft) >= 3:
            self.ws.regions.append(list(self.draft))
            self.selected_region = len(self.ws.regions) - 1
            self.statusMessage.emit(f"Editing region {len(self.ws.regions)} added")
            self.regionsChanged.emit()
        else:
            self.statusMessage.emit("A region needs at least three vertices")
        self.draft.clear()
        self.set_mode("explore")

    def finish_measure(self) -> None:
        """Double-click / Enter: the line is finished and stays on the map; the tool stays active."""
        area = self.measure_kind == "polygon"
        if self.measure_done:                           # already finished: a second double-click or Enter does nothing
            return
        if len(self.draft) >= (3 if area else 2):
            color = self._draft_color()                 # before measure_done changes which line is "current"
            self.measure_done = True
            if self.keep_measure:                       # it stays on the map when the next one is started
                self._shape_counter += 1
                self.measure_shapes.append({"id": self._shape_counter, "kind": self.measure_kind,
                                            "pts": list(self.draft), "label": "", "color": color})
            self.update()
            self.measureChanged.emit(list(self.draft), True)
        else:
            self.statusMessage.emit("An area needs at least three points" if area else "A line needs at least two points")

    def finish_drawing(self) -> None:
        if self.mode == "measure":
            self.finish_measure()
        else:
            self.finish_polygon()

    def delete_selected(self) -> bool:
        if 0 <= self.selected_region < len(self.ws.regions):
            del self.ws.regions[self.selected_region]
            self.selected_region = -1
            self.regionsChanged.emit()
            self.update()
            return True
        return False

    def clear_regions(self) -> None:
        self.ws.regions.clear()
        self.selected_region = -1
        self.regionsChanged.emit()
        self.update()

    def invalidate(self) -> None:
        self._imgs.clear()
        self._paths = None
        self.update()

    def _swipe_x(self) -> float:
        """Screen x of the Swipe divider."""
        return max(0.0, min(float(self.width()), self.swipe_frac * self.width()))

    # ----- painting ---------------------------------------------------------
    def _image(self, lyr) -> QImage:
        key = (lyr.id, id(lyr.rgba))
        img = self._imgs.get(key)
        if img is None:
            arr = np.ascontiguousarray(lyr.rgba)
            h, w = arr.shape[:2]
            img = QImage(arr.data, w, h, w * 4, QImage.Format.Format_RGBA8888).copy()
            self._imgs[key] = img
        return img

    def _contour_paths(self) -> list:
        if self._paths is None:
            self._paths = []
            for level, lines in self.ws.contours:
                path = QPainterPath()
                for ln in lines:
                    path.moveTo(float(ln[0][0]), float(ln[0][1]))
                    for x, y in ln[1:]:
                        path.lineTo(float(x), float(y))
                self._paths.append((level, path))
        return self._paths

    def paintEvent(self, _e) -> None:
        if not self._fitted and self.width() > 50:
            self.fit()
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#f1f3f5"))
        ws, s = self.ws, self.scale
        vis = {l.id: l for l in ws.layers if l.visible}

        # reference grid (basemap) - 500 m lines in screen space
        if "basemap" in vis:
            p.setOpacity(vis["basemap"].opacity / 100)
            step = 50 * s
            if step > 10:
                p.setPen(QPen(QColor("#c8d7e0"), 1))
                x = self.ox % step
                while x < self.width():
                    p.drawLine(QPointF(x, 0), QPointF(x, self.height()))
                    x += step
                y = self.oy % step
                while y < self.height():
                    p.drawLine(QPointF(0, y), QPointF(self.width(), y))
                    y += step
            p.setOpacity(1)

        p.save()
        p.translate(self.ox, self.oy)
        p.scale(s, s)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, s < 2.5)

        for lyr in ws.basemaps():                # basemaps: pictures under every other layer
            if not lyr.visible:
                continue
            p.setOpacity(lyr.opacity / 100)
            h, w = lyr.rgba.shape[:2]
            place = ws.placement(lyr)
            if place is None:
                p.drawImage(QRectF(lyr.col0, 0, w, h), self._image(lyr))
            else:
                p.save()
                p.setTransform(QTransform(*place[:2], *place[2:4], *place[4:]), True)
                p.drawImage(QRectF(0, 0, w, h), self._image(lyr))
                p.restore()
        p.setOpacity(1)

        raster_order = ("east", "slope", "dem", "hillshade")
        rasters = [vis[lid] for lid in raster_order if lid in vis]
        rasters.extend(
            lyr for lyr in self.ws.rasters()
            if lyr.visible and lyr.id not in raster_order
        )
        selected = next(
            (lyr for lyr in rasters
             if lyr.id == self.selected_layer_id and lyr.user_added),
            None,
        )
        if selected is not None:
            rasters = [lyr for lyr in rasters if lyr.id != selected.id]
            rasters.append(selected)
        # Swipe: the top raster is shown only to the right of the divider
        swiped = rasters[-1] if (self.mode == "swipe" and len(rasters) > 1) else None
        self._swipe_name = swiped.name if swiped is not None else ""
        for lyr in rasters:
            if lyr.rgba is None:
                continue
            p.setOpacity(lyr.opacity / 100)
            if lyr.id == "hillshade" and ("dem" in vis or "slope" in vis):
                p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
            h, w = lyr.rgba.shape[:2]
            if lyr is swiped:
                p.save()
                p.setClipRect(QRectF((self._swipe_x() - self.ox) / s, -1e7, 1e7, 2e7))
            place = self.ws.placement(lyr)
            if place is None:
                p.drawImage(QRectF(lyr.col0, 0, w, h), self._image(lyr))
            else:                                    # a raster in another coordinate system: draw it where it really is
                p.save()
                p.setTransform(QTransform(*place[:2], *place[2:4], *place[4:]), True)
                p.drawImage(QRectF(0, 0, w, h), self._image(lyr))
                p.restore()
            if lyr is swiped:
                p.restore()
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        p.setOpacity(1)

        # raster outline
        p.setBrush(Qt.BrushStyle.NoBrush)
        pen = QPen(QColor(36, 69, 87, 120), 1)
        pen.setCosmetic(True)
        p.setPen(pen)
        for lid in ("dem", "east"):
            if lid in vis:
                l = vis[lid]
                p.drawRect(QRectF(l.col0, 0, l.data.shape[1], l.data.shape[0]))

        if "contours" in vis:
            p.setOpacity(vis["contours"].opacity / 100)
            for level, path in self._contour_paths():
                major = int(level) % 1000 == 0
                pen = QPen(QColor("#5c3d27" if major else "#7d5c43"), 1.5 if major else 0.8)
                pen.setCosmetic(True)
                p.setPen(pen)
                p.drawPath(path)
            p.setOpacity(1)

        for lyr in self.ws.layers:
            if not lyr.visible or lyr.group != "vector" or not lyr.vector_lines:
                continue
            p.setOpacity(lyr.opacity / 100)
            p.save()
            self._follow_source(p, lyr)
            for level, points in lyr.vector_lines:
                path = QPainterPath()
                path.moveTo(float(points[0, 0]), float(points[0, 1]))
                for x, y in points[1:]:
                    path.lineTo(float(x), float(y))
                major = int(level) % 1000 == 0
                pen = QPen(QColor("#5c3d27" if major else "#7d5c43"),
                           1.5 if major else 0.8)
                pen.setCosmetic(True)
                p.setPen(pen)
                p.drawPath(path)
            p.restore()
        p.setOpacity(1)

        # mosaic preview: highlight the overlap between Upper_Indus_DEM and DEM_East
        if self.preview == "mosaic":
            east = ws.layer("east")
            r = QRectF(east.col0, 0, ws.WIDTH - east.col0, ws.HEIGHT)
            p.setBrush(QBrush(QColor(224, 123, 0, 120), Qt.BrushStyle.BDiagPattern))
            pen = QPen(QColor("#e07b00"), 2, Qt.PenStyle.DashLine)
            pen.setCosmetic(True)
            p.setPen(pen)
            p.drawRect(r)
        # vector files: the backend sends shapes already in drawing cells
        for lyr in reversed(self.ws.layers):             # top of the Layers list draws on top
            if lyr.visible and lyr.shapes:
                p.save()
                self._follow_source(p, lyr)
                self._draw_shapes(p, lyr)
                p.restore()
        p.setOpacity(1)
        p.restore()

        # editing regions (vector layer)
        if "regions" in vis:
            p.setOpacity(vis["regions"].opacity / 100)
            for i, poly in enumerate(ws.regions):
                pts = QPolygonF([self.to_screen(x, y) for x, y in poly])
                sel = i == self.selected_region
                col = QColor("#e07b00") if sel else QColor("#1f6f9a")
                fill = QColor(col)
                fill.setAlpha(70 if sel else 42)
                brush = QBrush(fill)
                if self.preview == "edit":
                    brush = QBrush(QColor(224, 123, 0, 140), Qt.BrushStyle.BDiagPattern)
                p.setBrush(brush)
                p.setPen(QPen(col, 2.2 if sel else 1.8))
                p.drawPolygon(pts)
                p.setBrush(QColor("#ffffff"))
                for pt in pts:
                    p.drawRect(QRectF(pt.x() - 3, pt.y() - 3, 6, 6))
                c = pts.boundingRect().center()
                f = QFont(self.font())
                f.setPointSizeF(9.5)
                f.setBold(True)
                p.setFont(f)
                p.setPen(QColor("#12384f"))
                p.drawText(QPointF(c.x() - 24, c.y() + 4), f"Region {i + 1}")
            p.setOpacity(1)

        # finished measurements (the one just finished is drawn below as the current line)
        saved = self.measure_shapes[:-1] if self.measure_done else self.measure_shapes
        for pos, shape in enumerate(saved):
            spts = [self.to_screen(x, y) for x, y in shape["pts"]]
            if len(spts) < 2:
                continue
            is_area = shape["kind"] == "polygon"
            if is_area and len(spts) >= 3:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(224, 123, 0, 55))
                p.drawPolygon(QPolygonF(spts))
            sc = shape.get("color", MEASURE_COLOR)
            chosen = pos == self.selected_shape_pos
            p.setBrush(Qt.BrushStyle.NoBrush)
            if chosen:                                   # the profile whose numbers are shown: a white halo and a thicker line
                p.setPen(QPen(QColor(255, 255, 255, 220), 6.5))
                for a, b in zip(spts, spts[1:]):
                    p.drawLine(a, b)
            p.setPen(QPen(QColor(sc), 3.6 if chosen else 2))
            for a, b in zip(spts, spts[1:]):
                p.drawLine(a, b)
            if is_area and len(spts) >= 3:
                p.drawLine(spts[-1], spts[0])
            p.setBrush(QColor("#ffffff"))
            for pt in spts:
                p.drawEllipse(pt, 4, 4)
            self._draw_measure_label(p, spts, is_area, shape["label"], sc)
        if self.measure_done and self.measure_shapes and self.draft:
            self._draw_measure_label(p, [self.to_screen(x, y) for x, y in self.draft],
                                     self.measure_kind == "polygon", self.measure_shapes[-1]["label"],
                                     self.measure_shapes[-1].get("color", MEASURE_COLOR))

        # polygon being drawn
        if self.draft:
            dcol = QColor(self._draft_color())
            pts = [self.to_screen(x, y) for x, y in self.draft]
            area_mode = self.mode == "measure" and self.measure_kind == "polygon"
            if area_mode and len(pts) >= 3:                 # Area: shade the shape being measured
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(dcol.red(), dcol.green(), dcol.blue(), 55))
                p.drawPolygon(QPolygonF(pts))
            dpos = len(self.measure_shapes) - 1 if self.measure_done else len(self.measure_shapes)
            chosen = self.color_shapes and dpos == self.selected_shape_pos
            p.setBrush(Qt.BrushStyle.NoBrush)
            if chosen:
                p.setPen(QPen(QColor(255, 255, 255, 220), 6.5))
                for a, b in zip(pts, pts[1:]):
                    p.drawLine(a, b)
            p.setPen(QPen(dcol, 3.6 if chosen else 2))
            for a, b in zip(pts, pts[1:]):
                p.drawLine(a, b)
            if area_mode and len(pts) >= 3:
                p.drawLine(pts[-1], pts[0])               # closing edge
            if self.hover is not None and not self.measure_done:
                dash = QPen(dcol, 1.5, Qt.PenStyle.DashLine)
                p.setPen(dash)
                p.drawLine(pts[-1], self.to_screen(*self.hover))
            p.setPen(QPen(dcol, 2))
            p.setBrush(QColor("#ffffff"))
            for pt in pts:
                p.drawEllipse(pt, 4, 4)

        # zoom box being dragged
        if self._zoom_start is not None and self._zoom_end is not None:
            p.setPen(QPen(QColor("#1f6f9a"), 1.5, Qt.PenStyle.DashLine))
            p.setBrush(QColor(31, 111, 154, 40))
            p.drawRect(QRectF(self._zoom_start, self._zoom_end).normalized())

        # swipe divider with its handle and the two side labels
        if self.mode == "swipe":
            x, mid = self._swipe_x(), self.height() / 2
            p.setOpacity(1)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor("#ffffff"), 5))
            p.drawLine(QPointF(x, 0), QPointF(x, self.height()))
            p.setPen(QPen(QColor("#1f6f9a"), 2))
            p.drawLine(QPointF(x, 0), QPointF(x, self.height()))
            p.setBrush(QColor("#ffffff"))
            p.drawEllipse(QPointF(x, mid), 16, 16)
            p.drawText(QRectF(x - 16, mid - 16, 32, 32), Qt.AlignmentFlag.AlignCenter, "↔")
            fm = p.fontMetrics()
            for text, right in (("Layers below", False), (self._swipe_name, True)):
                if not text:
                    continue
                tw = fm.horizontalAdvance(text) + 16
                tx = x + 10 if right else x - 10 - tw
                if tx < 4 or tx + tw > self.width() - 4:
                    continue
                p.setBrush(QColor(255, 255, 255, 225))
                p.setPen(QPen(QColor("#1f6f9a"), 1))
                p.drawRoundedRect(QRectF(tx, 10, tw, 24), 4, 4)
                p.setPen(QColor("#12384f"))
                p.drawText(QRectF(tx, 10, tw, 24), Qt.AlignmentFlag.AlignCenter, text)
        p.end()

    def _follow_source(self, p: QPainter, lyr) -> None:
        """Move the painter so a layer's shapes sit on the raster they were made from."""
        src = next((l for l in self.ws.layers if l.id == lyr.vec_raster), None) if lyr.vec_raster else None
        t = self.ws.placement(src) if src is not None else None
        if t is not None:
            p.setTransform(QTransform(*t[:2], *t[2:4], *t[4:]), True)

    @staticmethod
    def _draw_shapes(p: QPainter, lyr) -> None:
        col = QColor(lyr.vec_color)
        fill = QColor(col)
        fill.setAlpha(70)
        pen = QPen(col, 1.4)
        pen.setCosmetic(True)
        p.setOpacity(lyr.opacity / 100)
        for f in lyr.shapes["features"]:
            if f["polys"]:
                path = QPainterPath()
                path.setFillRule(Qt.FillRule.OddEvenFill)
                for poly in f["polys"]:            # each polygon is a list of rings (outer, then holes)
                    for ring in poly:
                        if not ring:
                            continue
                        path.moveTo(*ring[0])
                        for pt in ring[1:]:
                            path.lineTo(*pt)
                        path.closeSubpath()
                p.setPen(pen)
                p.setBrush(QBrush(fill))
                p.drawPath(path)
            for line in f["lines"]:
                path = QPainterPath()
                path.moveTo(*line[0])
                for pt in line[1:]:
                    path.lineTo(*pt)
                p.setPen(pen)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(path)
            if f["pts"]:
                dot = QPen(col, 8)
                dot.setCosmetic(True)
                dot.setCapStyle(Qt.PenCapStyle.RoundCap)
                p.setPen(dot)
                for x, y in f["pts"]:
                    p.drawPoint(QPointF(x, y))

    # ----- interaction ------------------------------------------------------
    def resizeEvent(self, e) -> None:
        if self._fitted:
            self.viewChanged.emit()
        super().resizeEvent(e)

    def wheelEvent(self, e) -> None:
        delta = e.angleDelta().y()
        if delta:
            self.zoom_by(1.0016 ** delta, e.position())
        e.accept()

    def mousePressEvent(self, e) -> None:
        self.setFocus()
        if (self.mode == "swipe" and e.button() == Qt.MouseButton.LeftButton
                and abs(e.position().x() - self._swipe_x()) <= 16):
            self._swipe_drag = True                       # grab the Swipe divider
            return
        if e.button() in (Qt.MouseButton.LeftButton, Qt.MouseButton.MiddleButton):
            self._press = e.position()
            self._dragged = False
            self._last = e.position()
            if e.button() == Qt.MouseButton.LeftButton and self.mode in ("zoom_in", "zoom_out"):
                self._zoom_start = self._zoom_end = e.position()
        elif e.button() == Qt.MouseButton.RightButton and self.mode in ("draw", "measure") and self.draft:
            if self.measure_done:
                self.measure_done = False
                if self.measure_shapes:                 # the finished line is being edited again
                    gone = self.measure_shapes.pop()
                    self.measureShapeRemoved.emit(gone.get("id", 0))
            self.draft.pop()
            self.update()
            if self.mode == "measure":
                self.measureChanged.emit(list(self.draft), False)

    def mouseMoveEvent(self, e) -> None:
        pos = e.position()
        cx, cy = self.to_cell(pos.x(), pos.y())
        self.hover = (cx, cy)
        self.pixelMoved.emit(cx, cy)
        if self.mode == "swipe":
            if self._swipe_drag:
                self.swipe_frac = max(0.02, min(0.98, pos.x() / max(self.width(), 1)))
                self.update()
                return
            near = abs(pos.x() - self._swipe_x()) <= 16
            self.setCursor(Qt.CursorShape.SplitHCursor if near else Qt.CursorShape.OpenHandCursor)
        if self._zoom_start is not None and e.buttons() & Qt.MouseButton.LeftButton:
            self._zoom_end = pos                      # dragging the zoom box: no panning
            self._last = pos
            self.update()
            return
        if self._press is not None and e.buttons() & (Qt.MouseButton.LeftButton | Qt.MouseButton.MiddleButton):
            if not self._dragged and (pos - self._press).manhattanLength() > 4:
                self._dragged = True
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
            if self._dragged:
                d = pos - self._last
                self.ox += d.x()
                self.oy += d.y()
                self.update()
                self.viewChanged.emit()
        self._last = pos
        if self.draft:
            self.update()

    def _finish_zoom_box(self, end: QPointF) -> None:
        """Zoom In: the dragged box fills the view. Zoom Out: the view shrinks into the box.
        A plain click zooms in or out by 2 around the click."""
        a, b = self._zoom_start, end
        self._zoom_start = self._zoom_end = None
        zoom_in = self.mode == "zoom_in"
        dx, dy = abs(b.x() - a.x()), abs(b.y() - a.y())
        if max(dx, dy) < 8:
            self.zoom_by(2.0 if zoom_in else 0.5, b)
            self.update()
            return
        w, h = max(self.width(), 1), max(self.height(), 1)
        mid = QPointF((a.x() + b.x()) / 2, (a.y() + b.y()) / 2)
        mx, my = self.to_cell(mid.x(), mid.y())                 # the centre of the box on the map
        factor = min(w / max(dx, 1), h / max(dy, 1)) if zoom_in else min(max(dx, 1) / w, max(dy, 1) / h)
        self.scale = max(self.MIN_SCALE, min(self.MAX_SCALE, self.scale * factor))
        self.ox = w / 2 - mx * self.scale                       # box centre goes to the view centre
        self.oy = h / 2 - my * self.scale
        self.update()
        self.viewChanged.emit()

    def mouseReleaseEvent(self, e) -> None:
        if self._swipe_drag and e.button() == Qt.MouseButton.LeftButton:
            self._swipe_drag = False
            return
        if self._zoom_start is not None and e.button() == Qt.MouseButton.LeftButton:
            self._press = None
            self._dragged = False
            self._finish_zoom_box(e.position())
            return
        if e.button() != Qt.MouseButton.LeftButton or self._press is None:
            self._press = None
            return
        was_drag = self._dragged
        self._press = None
        self._dragged = False
        self._update_cursor()
        if was_drag:
            return
        if self._dbl:
            self._dbl = False
            return
        cx, cy = self.to_cell(e.position().x(), e.position().y())
        if self.mode == "measure" and self.color_shapes and (e.modifiers() & Qt.KeyboardModifier.ControlModifier):
            hit = self._hit_shape(e.position())               # Ctrl+click on a kept profile line: show its numbers
            if hit is not None:
                self.shapeClicked.emit(hit)
                return
        if self.mode in ("draw", "measure"):
            if self.mode == "measure" and self.measure_done:      # a new line starts
                self.draft.clear()
                self.measure_done = False
                if not self.keep_measure and self.measure_shapes:  # "keep earlier results" is off: drop the old ones
                    self.measure_shapes.clear()
                    self.measuresCleared.emit()
            self.draft.append((cx, cy))
            self.update()
            if self.mode == "measure":
                self.measureChanged.emit(list(self.draft), False)
        elif self.mode == "select":
            hit = -1
            for i in range(len(self.ws.regions) - 1, -1, -1):
                poly = QPolygonF([QPointF(x, y) for x, y in self.ws.regions[i]])
                if poly.containsPoint(QPointF(cx, cy), Qt.FillRule.OddEvenFill):
                    hit = i
                    break
            self.selected_region = hit
            self.statusMessage.emit(f"Region {hit + 1} selected" if hit >= 0 else "No region selected")
            self.update()

    def mouseDoubleClickEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton and self.mode in ("draw", "measure"):
            self._dbl = True
            self.finish_drawing()

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_Escape:
            self.cancel_draw()
        elif e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.mode in ("draw", "measure"):
            self.finish_drawing()
        elif e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self.mode == "select":
            self.delete_selected()
        elif e.key() in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self.zoom_by(1.4)
        elif e.key() == Qt.Key.Key_Minus:
            self.zoom_by(1 / 1.4)
        else:
            super().keyPressEvent(e)


# ----------------------------------------------------------------------------
# overlay widgets
# ----------------------------------------------------------------------------
class NorthArrow(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(40, 56)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setBrush(QColor(255, 255, 255, 215))
        p.setPen(QPen(QColor("#c4d4de"), 1))
        p.drawRoundedRect(QRectF(0.5, 0.5, 39, 55), 8, 8)
        f = QFont(self.font())
        f.setBold(True)
        f.setPointSizeF(10)
        p.setFont(f)
        p.setPen(QColor("#244557"))
        p.drawText(QRectF(0, 3, 40, 16), Qt.AlignmentFlag.AlignCenter, "N")
        right = QPolygonF([QPointF(20, 20), QPointF(30, 50), QPointF(20, 44)])
        left = QPolygonF([QPointF(20, 20), QPointF(20, 44), QPointF(10, 50)])
        p.setBrush(QColor("#244557"))
        p.setPen(QPen(QColor("#244557"), 1))
        p.drawPolygon(right)
        p.setBrush(QColor("#ffffff"))
        p.drawPolygon(left)


class ScaleBar(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.bar_px, self.text = 93, "500 m"
        self.setFixedHeight(38)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._resize()

    def _resize(self) -> None:
        self.setFixedWidth(self.bar_px + 28)

    def set_scale(self, bar_px: int, text: str) -> None:
        self.bar_px, self.text = bar_px, text
        self._resize()
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setBrush(QColor(255, 255, 255, 225))
        p.setPen(QPen(QColor("#c4d4de"), 1))
        p.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1), 7, 7)
        p.setPen(QPen(QColor("#244557"), 2))
        y, x0 = 26, 14
        p.drawLine(x0, y, x0 + self.bar_px, y)
        p.drawLine(x0, y - 5, x0, y)
        p.drawLine(x0 + self.bar_px, y - 5, x0 + self.bar_px, y)
        f = QFont(self.font())
        f.setPointSizeF(9)
        f.setBold(True)
        p.setFont(f)
        p.drawText(QRectF(x0, 3, self.bar_px, 16), Qt.AlignmentFlag.AlignLeft, self.text)


class MapSurface(QWidget):

    def __init__(self, canvas: MapCanvas) -> None:
        super().__init__()
        self.canvas = canvas
        canvas.setParent(self)

        # layer label (top-left)
        self.label_box = QFrame(self)
        self.label_box.setObjectName("mapLabel")
        ll = QHBoxLayout(self.label_box)
        ll.setContentsMargins(10, 6, 10, 6)
        ll.setSpacing(7)
        dot = QLabel()
        dot.setObjectName("greenDot")
        dot.setFixedSize(8, 8)
        self.label = QLabel("Upper_Indus_DEM.tif")
        self.label.setObjectName("mapLabelText")
        chip = QLabel("SAMPLE")
        chip.setObjectName("sampleChip")
        ll.addWidget(dot)
        ll.addWidget(self.label)
        ll.addWidget(chip)
        self.label_box.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.label_box.hide()

        # navigation (top-right)
        self.nav = QFrame(self)
        self.nav.setObjectName("mapNav")
        nl = QVBoxLayout(self.nav)
        nl.setContentsMargins(3, 3, 3, 3)
        nl.setSpacing(2)
        self.zoom_in = self._nav_btn("plus", "Zoom in")
        self.zoom_out = self._nav_btn("minus", "Zoom out")
        self.full_extent = self._nav_btn("fullscreen", "Full extent")
        div = QFrame()
        div.setObjectName("navDivider")
        div.setFixedHeight(1)
        nl.addWidget(self.zoom_in)
        nl.addWidget(self.zoom_out)
        nl.addWidget(div)
        nl.addWidget(self.full_extent)

        self.north = NorthArrow()
        self.north.setParent(self)
        self.scale_bar = ScaleBar()
        self.scale_bar.setParent(self)
        self.label_box.hide()

        self.annotation = QLabel("", self)
        self.annotation.setObjectName("mapAnnotation")
        self.annotation.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.annotation.hide()

        self.hint = QLabel("", self)
        self.hint.setObjectName("drawHint")
        self.hint.hide()

        self.banner = QFrame(self)
        self.banner.setObjectName("previewBanner")
        bl = QHBoxLayout(self.banner)
        bl.setContentsMargins(12, 6, 8, 6)
        bl.setSpacing(8)
        bdot = QLabel()
        bdot.setObjectName("amberDot")
        bdot.setFixedSize(9, 9)
        self.banner_text = QLabel("Modification preview")
        self.banner_text.setObjectName("bannerText")
        self.discard = QPushButton("Discard")
        self.discard.setObjectName("discardButton")
        self.discard.setCursor(Qt.CursorShape.PointingHandCursor)
        bl.addWidget(bdot)
        bl.addWidget(self.banner_text)
        bl.addWidget(self.discard)
        self.banner.hide()

        # pixel inspector (bottom-right)
        self.inspector = QFrame(self)
        self.inspector.setObjectName("pixelInspector")
        self.inspector.setFixedWidth(262)
        g = QGridLayout(self.inspector)
        g.setContentsMargins(12, 10, 12, 10)
        g.setHorizontalSpacing(8)
        g.setVerticalSpacing(5)
        head = QHBoxLayout()
        hi = QLabel()
        hi.setPixmap(pixmap("crosshair", "#1f6f9a", 18))
        ht = QLabel("PIXEL INSPECTOR")
        ht.setObjectName("inspectorHead")
        self.live_label = QLabel("NO DATA")
        self.live_label.setObjectName("liveLabel")
        head.addWidget(hi)
        head.addWidget(ht)
        head.addStretch(1)
        head.addWidget(self.live_label)
        g.addLayout(head, 0, 0, 1, 3)
        self.easting_name, self.easting, self.easting_unit = self._coord_row(
            g, 1, "X", "—"
        )
        self.northing_name, self.northing, self.northing_unit = self._coord_row(
            g, 2, "Y", "—"
        )
        self.ptype = QLabel("—")
        self.ptype.setObjectName("pixelType")
        self.pvalue = QLabel("—")
        self.pvalue.setObjectName("pixelValue")
        self.punit = QLabel("—")
        self.punit.setObjectName("pixelUnit")
        g.addWidget(self.ptype, 3, 0)
        g.addWidget(self.pvalue, 3, 1, Qt.AlignmentFlag.AlignRight)
        g.addWidget(self.punit, 3, 2)
        self.pcell = QLabel("—")
        self.pcell.setObjectName("pixelMeta")
        self.band = QLabel("—")
        self.band.setObjectName("pixelMeta")
        g.addWidget(self.pcell, 4, 0, 1, 2)
        g.addWidget(self.band, 4, 2, Qt.AlignmentFlag.AlignRight)
        g.setColumnStretch(1, 1)
        self.inspector.adjustSize()

    @staticmethod
    def _nav_btn(name: str, tip: str) -> QToolButton:
        b = QToolButton()
        b.setObjectName("navButton")
        b.setIcon(icon(name, "#244557", 20))
        b.setToolTip(tip)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setFixedSize(34, 34)
        return b

    @staticmethod
    def _coord_row(
        g: QGridLayout, row: int, name: str, val: str
    ) -> tuple[QLabel, QLabel, QLabel]:
        a = QLabel(name)
        a.setObjectName("coordName")
        b = QLabel(val)
        b.setObjectName("coordValue")
        b.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        c = QLabel("")
        c.setObjectName("coordUnit")
        g.addWidget(a, row, 0)
        g.addWidget(b, row, 1)
        g.addWidget(c, row, 2)
        return a, b, c

    def resizeEvent(self, e) -> None:
        self._layout_overlays()
        super().resizeEvent(e)

    def _layout_overlays(self) -> None:
        w, h = self.width(), self.height()
        self.canvas.setGeometry(0, 0, w, h)
        self.label_box.adjustSize()
        self.label_box.move(14, 14)
        self.nav.adjustSize()
        self.nav.move(w - self.nav.width() - 14, 14)
        self.north.move(w - self.north.width() - 14, 14 + self.nav.height() + 12)
        self.scale_bar.move(14, h - self.scale_bar.height() - 14)
        self.annotation.adjustSize()
        self.annotation.move(14, h - self.scale_bar.height() - self.annotation.height() - 26)
        self.inspector.adjustSize()
        self.inspector.move(w - self.inspector.width() - 14, h - self.inspector.height() - 14)
        for box in (self.hint, self.banner):
            box.adjustSize()
            box.move((w - box.width()) // 2, 14)

    def reposition(self) -> None:
        self._layout_overlays()

    def raise_overlays(self) -> None:
        for wdg in (self.label_box, self.nav, self.north, self.scale_bar, self.annotation,
                    self.hint, self.banner, self.inspector):
            wdg.raise_()


# ----------------------------------------------------------------------------
# whole centre section
# ----------------------------------------------------------------------------
class _NoDot:
    """Stands in for the old unsaved-changes dot, which the tab bar no longer shows."""
    def setVisible(self, _on: bool) -> None:
        pass


class MapTab(QFrame):
    """One map canvas tab: icon, name and a close button (only when more than one tab)."""
    clicked = pyqtSignal()
    closeRequested = pyqtSignal()
    renameRequested = pyqtSignal()
    layerDropped = pyqtSignal(str)

    def __init__(self, name: str) -> None:
        super().__init__()
        self.setAcceptDrops(True)
        self.setObjectName("mapTab")
        self.setProperty("active", False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 0, 6, 0)
        lay.setSpacing(7)
        self.text = QLabel(name)
        self.text.setObjectName("mapTabText")
        self.close_btn = QToolButton()
        self.close_btn.setObjectName("mapTabClose")
        self.close_btn.setText("\u00d7")
        self.close_btn.setToolTip("Close this map canvas")
        self.close_btn.clicked.connect(self.closeRequested)
        lay.addWidget(self.text)
        lay.addWidget(self.close_btn)

    def set_active(self, on: bool) -> None:
        self.setProperty("active", on)
        self.style().unpolish(self)
        self.style().polish(self)

    def set_closable(self, on: bool) -> None:
        self.close_btn.setVisible(on)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.renameRequested.emit()

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasFormat(LAYER_MIME):
            e.acceptProposedAction()

    def dragMoveEvent(self, e) -> None:
        if e.mimeData().hasFormat(LAYER_MIME):
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        if e.mimeData().hasFormat(LAYER_MIME):
            self.layerDropped.emit(bytes(e.mimeData().data(LAYER_MIME)).decode("utf-8"))
            e.acceptProposedAction()


class MapSection(QFrame):
    layersToggled = pyqtSignal()
    statisticsToggled = pyqtSignal()
    discardPreview = pyqtSignal()
    pixelSampleRequested = pyqtSignal(str, int, int)
    canvasAdded = pyqtSignal(str, str)            # id, name
    canvasSwitched = pyqtSignal(str)              # id of the canvas now shown
    canvasClosed = pyqtSignal(str)
    canvasRenamed = pyqtSignal(str, str)          # id, new name
    layerDropped = pyqtSignal(str, str)           # layer id, canvas id

    SCALE_PRESETS = [5000, 10000, 20000, 50000, 100000, 250000]

    def __init__(self, ws: SampleWorkspace) -> None:
        super().__init__()
        self.ws = ws
        self.setObjectName("mapSection")
        self.canvas = MapCanvas(ws)
        self.surface = MapSurface(self.canvas)

        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        # tab bar
        bar = QFrame()
        bar.setObjectName("mapTabbar")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(10, 0, 10, 0)
        bl.setSpacing(10)
        self.project_name = "Untitled"       # shown in the window title, not on the tabs
        self.tab_box = QHBoxLayout()
        self.tab_box.setSpacing(6)
        bl.addLayout(self.tab_box)
        self.btn_add_tab = QToolButton()
        self.btn_add_tab.setObjectName("mapTabAdd")
        self.btn_add_tab.setText("+")
        self.btn_add_tab.setToolTip("New map canvas")
        self.btn_add_tab.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_add_tab.clicked.connect(self.new_canvas)
        bl.addWidget(self.btn_add_tab)
        self.tab_dot = _NoDot()            # unsaved changes show as * in the window title
        self._tabs: list[MapTab] = []
        self._tab_views: dict[MapTab, tuple[float, float, float]] = {}
        self._current_tab: MapTab | None = None
        self._next_canvas_number = 1
        self._add_tab()                      # Map Canvas 1 (id "canvas-1", same as the workspace)
        bl.addStretch(1)
        self.btn_layers = self._pane_button("layers", "Layers", "Show or hide layers")
        self.btn_stats = self._pane_button("stats", "Statistics", "Show or hide layer statistics")
        self.btn_layers.clicked.connect(self.layersToggled)
        self.btn_stats.clicked.connect(self.statisticsToggled)
        bl.addWidget(self.btn_layers)
        bl.addWidget(self.btn_stats)
        v.addWidget(bar)
        v.addWidget(self.surface, 1)

        # footer
        foot = QFrame()
        foot.setObjectName("mapFooter")
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(10, 0, 12, 0)
        fl.setSpacing(14)
        self.scale_btn = QToolButton()
        self.scale_btn.setObjectName("scaleButton")
        self.scale_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.scale_btn.setToolTip("Map scale")
        menu = QMenu(self.scale_btn)
        for d in self.SCALE_PRESETS:
            menu.addAction(f"1 : {d:,}", lambda dd=d: self.canvas.set_scale_denominator(dd))
        menu.addSeparator()
        menu.addAction("Full extent", lambda: self.canvas.fit())
        self.scale_btn.setMenu(menu)
        fl.addWidget(self.scale_btn)
        self.tool_label = QLabel("Explore")
        self.tool_label.setObjectName("footerTool")
        self.tool_label.hide()
        fl.addStretch(1)
        dot = QLabel()
        dot.setObjectName("greenDot")
        dot.setFixedSize(8, 8)
        fl.addWidget(dot)
        crs = QLabel(ws.CRS_NAME)
        crs.setObjectName("footerCrs")
        self.crs_label = crs
        fl.addWidget(crs)
        v.addWidget(foot)

        # wiring
        s = self.surface
        s.zoom_in.clicked.connect(lambda: self.canvas.zoom_by(1.5))
        s.zoom_out.clicked.connect(lambda: self.canvas.zoom_by(1 / 1.5))
        s.full_extent.clicked.connect(lambda: self.canvas.fit())
        s.discard.clicked.connect(self.discardPreview)
        self.canvas.viewChanged.connect(self.update_scale)
        self.canvas.hintChanged.connect(self.show_hint)
        self.canvas.regionsChanged.connect(self.update_annotation)
        self.canvas.modeChanged.connect(self._mode_changed)
        self.canvas.pixelMoved.connect(self._pixel_moved)
        self.selected_layer_id: str | None = None
        self._pixel_sample_timer = QTimer(self, singleShot=True)
        self._pixel_sample_timer.setInterval(16)
        self._pixel_sample_timer.timeout.connect(self._request_pixel_sample)
        self._pending_pixel_sample: tuple[str, int, int] | None = None
        self._last_pixel_cell: tuple[str, int, int] | None = None
        self._pixel_cache: OrderedDict[tuple[str, int, int], dict] = OrderedDict()
        self.update_scale()
        self.update_annotation()
        self.clear_pixel()
        s.raise_overlays()

    @staticmethod
    def _pane_button(ic: str, text: str, tip: str) -> QToolButton:
        b = QToolButton()
        b.setObjectName("paneButton")
        b.setText(text)
        b.setIcon(icon(ic, "#244557", 18))
        b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        b.setCheckable(True)
        b.setChecked(True)
        b.setToolTip(tip)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        return b

    # ----- slots ------------------------------------------------------------
    def _mode_changed(self, mode: str) -> None:
        self.tool_label.setText({"explore": "Explore", "draw": "Draw editing region",
                                 "measure": "Measure area" if self.canvas.measure_kind == "polygon" else "Measure distance",
                                 "zoom_in": "Zoom in", "zoom_out": "Zoom out", "swipe": "Swipe",
                                 "select": "Select region"}[mode])

    def _pixel_moved(self, cx: float, cy: float) -> None:
        if self.selected_layer_id is None:
            self.clear_pixel()
            return
        lyr = self.ws.layer(self.selected_layer_id)
        if lyr.user_added and lyr.data is None and lyr.rgba is not None and lyr.group != "basemap":
            display_height, display_width = lyr.rgba.shape[:2]
            place = self.ws.placement(lyr)
            if place is not None:                    # pointer is in canvas cells; find the pixel of this picture under it
                hit = map_geometry.to_layer_pixel(place, cx, cy)
                if hit is None:
                    self.clear_pixel()
                    return
                cx, cy = hit
            if not (0 <= cx < display_width and 0 <= cy < display_height):
                self._pending_pixel_sample = None
                self._pixel_sample_timer.stop()
                self._last_pixel_cell = None
                self.clear_pixel()
                return
            row = min(
                lyr.source_height - 1,
                int(cy * lyr.source_height / display_height),
            )
            col = min(
                lyr.source_width - 1,
                int(cx * lyr.source_width / display_width),
            )
            key = (lyr.id, row, col)
            cached = self._pixel_cache.get(key)
            if cached is not None:
                self._pixel_sample_timer.stop()
                self._pending_pixel_sample = None
                self.update_backend_pixel(lyr.id, cached)
                return
            if key != self._last_pixel_cell:
                self._last_pixel_cell = key
                self._pending_pixel_sample = key
                self.surface.live_label.setText("LOADING")
                self._pixel_sample_timer.start()
            return
        if lyr.data is None:                        # vector / basemap -> show DEM values
            lyr = next((layer for layer in self.ws.layers if layer.id == "dem"), None)
            if lyr is None or lyr.data is None:
                self.clear_pixel()
                return
        self.update_pixel(self.ws.sample(lyr, cx, cy))

    def _request_pixel_sample(self) -> None:
        if self._pending_pixel_sample is not None:
            self.pixelSampleRequested.emit(*self._pending_pixel_sample)

    def is_pixel_sample_current(self, layer_id: str, row: int, col: int) -> bool:
        return self._last_pixel_cell == (layer_id, row, col)

    def cache_pixel_sample(
        self, layer_id: str, row: int, col: int, info: dict
    ) -> None:
        key = (layer_id, row, col)
        self._pixel_cache[key] = info
        self._pixel_cache.move_to_end(key)
        if len(self._pixel_cache) > 2048:
            self._pixel_cache.popitem(last=False)

    def refresh_pixel(self) -> None:
        hv = getattr(self.canvas, "hover", None)
        if hv:
            self._pixel_moved(*hv)
        else:
            self.clear_pixel()

    def clear_pixel(self) -> None:
        s = self.surface
        for label in (s.easting, s.northing, s.ptype, s.pvalue, s.punit, s.pcell, s.band):
            label.setText("—")
        s.live_label.setText("NO DATA")

    def update_pixel(self, info: dict) -> None:
        s = self.surface
        x = info.get("x", info.get("easting"))
        y = info.get("y", info.get("northing"))
        geographic = info.get("coordinate_unit") == "°" or (
            info.get("crs") and "4326" in info["crs"]
        )
        project = _project_defaults()
        dms = geographic and project.get("coordinate_format") == "dms"          # Project Settings > Display
        if dms:
            s.easting.setText(to_dms(x, "E", "W"))
            s.northing.setText(to_dms(y, "N", "S"))
        else:
            s.easting.setText(f"{x:,.6f}" if geographic else f"{x:,.2f}")
            s.northing.setText(f"{y:,.6f}" if geographic else f"{y:,.2f}")
        s.easting_unit.setText("" if dms else info.get("coordinate_unit", "m"))
        s.northing_unit.setText("" if dms else info.get("coordinate_unit", "m"))
        s.easting_name.setText(info.get("x_label", "Easting"))
        s.northing_name.setText(info.get("y_label", "Northing"))
        s.ptype.setText(info["type"])
        s.pvalue.setText("—" if info["value"] is None else fmt(info["value"], int(project.get("decimal_places", 1))))
        s.punit.setText(info.get("unit", "m"))
        if info["value"] is None:
            s.pcell.setText(
                f"NoData · Column {info['col']} · Row {info['row']}"
                if info.get("row") is not None else "Outside raster"
            )
        else:
            s.pcell.setText(f"Column {info['col']} · Row {info['row']}")
        s.band.setText("Band 1")
        s.live_label.setText("LIVE")

    def update_backend_pixel(self, layer_id: str, info: dict) -> None:
        if layer_id != self.selected_layer_id:
            return
        try:
            lyr = self.ws.layer(layer_id)
            label, unit = lyr.value_label, lyr.unit
        except KeyError:
            label, unit = "Elevation", "m"
        info = {
            **info,
            "type": label,
            "unit": unit,
        }
        self.update_pixel(info)

    def show_pixel_error(self, layer_id: str, message: str) -> None:
        if layer_id == self.selected_layer_id:
            self.clear_pixel()
            self.surface.live_label.setText("ERROR")
            self.surface.live_label.setToolTip(message)

    def set_selected_layer(self, lid: str | None) -> None:
        self.selected_layer_id = lid
        self.canvas.selected_layer_id = lid
        self.canvas.update()
        self._pixel_sample_timer.stop()
        self._pending_pixel_sample = None
        self._last_pixel_cell = None
        if lid is None:
            self._coord_labels(None)
            self.surface.label.setText("No layer selected")
            self.clear_pixel()
            return
        lyr = self.ws.layer(lid)
        self.surface.label.setText(lyr.name)
        self._coord_labels(lyr)
        self.clear_pixel()

    def _coord_labels(self, lyr) -> None:
        """Name the two coordinate rows to fit what is selected: X / Y with nothing loaded or a
        vector file, Longitude / Latitude for a DEM in degrees, Easting / Northing for one in metres."""
        s = self.surface
        crs = getattr(lyr, "crs", None) if lyr is not None and not getattr(lyr, "shapes", None) else None
        if crs and "4326" in str(crs):
            names = ("Longitude", "Latitude", "\u00b0")
        elif crs:
            names = ("Easting", "Northing", "m")
        else:
            names = ("X", "Y", "")
        s.easting_name.setText(names[0])
        s.northing_name.setText(names[1])
        s.easting_unit.setText(names[2])
        s.northing_unit.setText(names[2])

    def set_project_name(self, name: str) -> None:
        self.project_name = name          # the tabs show map canvas names, not the file name

    # ---- map canvas tabs ----
    def _add_tab(self, name: str | None = None) -> MapTab:
        n = self._next_canvas_number
        self._next_canvas_number += 1
        tab = MapTab(name or f"Map Canvas {n}")
        tab.canvas_id = f"canvas-{n}"
        tab.clicked.connect(lambda t=tab: self._select_tab(t))
        tab.closeRequested.connect(lambda t=tab: self._close_tab(t))
        tab.renameRequested.connect(lambda t=tab: self._rename_tab(t))
        tab.layerDropped.connect(lambda lid, t=tab: self.layerDropped.emit(lid, t.canvas_id))
        self._tabs.append(tab)
        self.tab_box.addWidget(tab)
        if self._current_tab is None:
            self._current_tab = tab
            tab.set_active(True)
        self._refresh_tab_buttons()
        return tab

    def _refresh_tab_buttons(self) -> None:
        for t in self._tabs:
            t.set_closable(len(self._tabs) > 1)

    def new_canvas(self) -> None:
        """The + button: open an empty Map Canvas 2, 3 ... (add layers to it, or drag them in)."""
        tab = self._add_tab()
        self.canvasAdded.emit(tab.canvas_id, tab.text.text())
        self._select_tab(tab, fit=True)

    def _select_tab(self, tab: MapTab, fit: bool = False) -> None:
        if tab is self._current_tab:
            return
        c = self.canvas
        if self._current_tab is not None:
            self._tab_views[self._current_tab] = (c.scale, c.ox, c.oy)
            self._current_tab.set_active(False)
        self._current_tab = tab
        tab.set_active(True)
        self.canvasSwitched.emit(tab.canvas_id)          # the window swaps in this canvas's layers
        if fit or tab not in self._tab_views:
            c.fit()
        else:
            c.scale, c.ox, c.oy = self._tab_views[tab]
            c.update()
            c.viewChanged.emit()

    def _close_tab(self, tab: MapTab) -> None:
        if len(self._tabs) <= 1:
            return
        i = self._tabs.index(tab)
        if tab is self._current_tab:
            self._select_tab(self._tabs[i - 1] if i else self._tabs[1])
        self._tabs.remove(tab)
        self._tab_views.pop(tab, None)
        self.tab_box.removeWidget(tab)
        tab.deleteLater()
        self._refresh_tab_buttons()
        self.canvasClosed.emit(tab.canvas_id)

    def _rename_tab(self, tab: MapTab) -> None:
        name, ok = QInputDialog.getText(self, "Rename map canvas", "Name:", text=tab.text.text())
        name = name.strip()
        if ok and name and name != tab.text.text():
            tab.text.setText(name)
            self.canvasRenamed.emit(tab.canvas_id, name)

    def canvas_views(self) -> dict[str, dict]:
        """Zoom and pan of every canvas tab, for saving."""
        c = self.canvas
        out = {}
        for t in self._tabs:
            sc, ox, oy = (c.scale, c.ox, c.oy) if t is self._current_tab else self._tab_views.get(t, (None, 0, 0))
            if sc is not None:
                out[t.canvas_id] = {"scale": sc, "ox": ox, "oy": oy}
        return out

    def set_canvases(self, items: list[dict], active_id: str | None) -> None:
        """Opened project: one tab per saved canvas (id, name, view). Does not touch the layers."""
        for t in self._tabs:
            self.tab_box.removeWidget(t)
            t.deleteLater()
        self._tabs, self._tab_views, self._current_tab = [], {}, None
        top = 0
        for it in items:
            tab = self._add_tab(it["name"])
            tab.canvas_id = it["id"]
            if it.get("view"):
                v = it["view"]
                self._tab_views[tab] = (v["scale"], v["ox"], v["oy"])
            tail = str(it["id"]).rsplit("-", 1)[-1]
            top = max(top, int(tail)) if tail.isdigit() else top
        shown = next((t for t in self._tabs if t.canvas_id == active_id), self._tabs[0])
        for t in self._tabs:
            t.set_active(t is shown)
        self._current_tab = shown
        self._next_canvas_number = max(top, len(items)) + 1
        self._refresh_tab_buttons()

    def restore_current_view(self) -> None:
        """Put back the zoom and pan the shown canvas had when the project was saved."""
        v = self._tab_views.get(self._current_tab)
        if v:
            c = self.canvas
            c.scale, c.ox, c.oy = v
            c.update()
            c.viewChanged.emit()

    def reset_canvases(self) -> None:
        """New project / reset: back to a single Map Canvas 1."""
        for t in self._tabs[1:]:
            self.tab_box.removeWidget(t)
            t.deleteLater()
        first = self._tabs[0]
        self._tabs = [first]
        first.text.setText("Map Canvas 1")
        first.canvas_id = "canvas-1"
        first.set_active(True)
        self._current_tab = first
        self._tab_views = {}
        self._next_canvas_number = 2
        self._refresh_tab_buttons()

    def update_crs_label(self) -> None:
        """Show the CRS of the DEM being worked on, not the sample-data default."""
        lbl = getattr(self, "crs_label", None)
        if lbl is None:
            return
        canvas = self.canvas
        lyr = next((l for l in canvas.ws.layers
                    if l.id == getattr(canvas, "selected_layer_id", None)), None)
        if lyr is None or getattr(lyr, "crs", None) is None:
            lyr = next((l for l in canvas.ws.rasters() if getattr(l, "crs", None)), None)
        crs = getattr(lyr, "crs", None)
        if not crs:                                   # only a vector file loaded: use its own system
            vec = next((l for l in canvas.ws.layers if getattr(l, "vec_info", None)), None)
            crs = ((vec.vec_info.get("meta") or {}).get("crs") if vec else None)
        if crs:
            names = {"EPSG:4326": "WGS 84 (EPSG:4326)"}
            if crs.upper().startswith("EPSG:326"):
                names[crs.upper()] = f"WGS 84 / UTM {crs[-2:]}N ({crs.upper()})"
            lbl.setText(names.get(crs.upper(), crs))
        else:
            lbl.setText(canvas.ws.CRS_NAME)

    def update_scale(self) -> None:
        self.update_crs_label()
        mpp = self.canvas.meters_per_pixel()
        best = 1.0
        for m in (1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000, 50000):
            if m / mpp <= 140:
                best = float(m)
        bar = max(24, int(round(best / mpp)))
        text = f"{int(best):,} m" if best < 1000 else f"{best / 1000:g} km"
        self.surface.scale_bar.set_scale(bar, text)
        self.surface.reposition()
        self.scale_btn.setText(f"Scale   1 : {self.canvas.scale_denominator():,.0f}  ⌄")

    def update_annotation(self) -> None:
        n = len(self.ws.regions)
        self.surface.annotation.setText(f"{n} editing region{'s' if n != 1 else ''}")
        self.surface.reposition()

    def show_hint(self, text: str) -> None:
        self.surface.hint.setVisible(bool(text))
        if text:
            self.surface.hint.setText(text)
            self.surface.reposition()
            self.surface.hint.raise_()

    def show_preview(self, text: str | None) -> None:
        self.surface.banner.setVisible(bool(text))
        if text:
            self.surface.banner_text.setText(text)
            self.surface.reposition()
            self.surface.banner.raise_()

    def set_element_visible(self, name: str, on: bool) -> None:
        s = self.surface
        widget = {"north_arrow": s.north, "scale_bar": s.scale_bar,
              "pixel_inspector": s.inspector, "annotation": s.annotation}.get(name)
        if widget is not None:
            widget.setVisible(on)

    def set_pane_buttons(self, contents_on: bool, stats_on: bool) -> None:
        self.btn_layers.setChecked(contents_on)
        self.btn_stats.setChecked(stats_on)