# Validation against ArcMap 10.8

Functions checked against ArcMap 10.8 (Spatial Analyst, 3D Analyst) between 29 Oct and 23 Nov 2026.

**Test data**
- `ALPSMLC30_N033E073_DSM.tif`: ALOS AW3D30 tile, EPSG:4326, 3600 x 3600, 0.000278 deg cells (geographic)
- `dem_utm43.tif`: the same tile reprojected in ArcMap (Project Raster, bilinear) to WGS 1984 UTM 43N, 3304 x 3924, 28.6 m cells (projected)

Projected data is the clean test: no degree-to-metre conversion, so only the formula is compared.

## Results (projected DEM, `dem_utm43.tif`)

| Function | ArcMap settings | Result |
|---|---|---|
| Slope | DEGREE, PLANAR, Z 1 | Max 67.7533 / Mean 12.7332 / Std 11.2211 in ArcMap; 67.8 / 12.7 / 11.2 in the app. Within 0.4%. |
| Hillshade | Az 315, Alt 45, no shadows, Z 1 | ArcMap Mean 171.51 / Std 37.79; app 172.0 / 37.8. After rounding down to whole numbers (ArcMap stores 8-bit), 100% of pixels identical. |
| Curvature | Z 1 | Min -10.3873 / Max 11.4871 / Std 0.836 in both. 100% pixel match (max difference ~1e-15). |
| Contours | interval 200, base 0, Z 1 | Same 15 levels (400-3200 m). Total length 12,389 km vs 12,432 km (-0.35%). App keeps ~410 tiny rings (<60 m) that ArcMap drops. |

## Results (geographic DEM, `ALPSMLC30_N033E073_DSM.tif`)

| Function | Result |
|---|---|
| Aspect | ArcMap (flat cells excluded) Mean 181.49 / Std 100.98; app 181.4 / 99.8. With ArcMap's square-cell assumption the app matches on 100% of pixels. ArcMap writes -1 for flat cells; the app leaves them blank. |
| Hillshade | ArcMap at Z 1 treats degrees as metres (dark, misleading output: Mean 55.8). The app's formula matches it on 100% of pixels when given the same cell size. With ArcMap Z 0.0000108 the difference from the app is about 1% in mean, because ArcMap assumes square cells. |
| Slope, GEODESIC | Checked 20 Nov 2026. ArcMap GEODESIC at the native 1" cell size (no resampling): Mean 12.9857 / Std 11.3697 / Max 69.238. App `method=geodesic`: 12.9856 / 11.3697 / 69.238 (interior cells). The earlier plane-fit approximation gave 12.9874 / 11.3715 / 69.242. |
| Slope, PLANAR | App default `method=planar` (Horn): Mean 13.0895 / Std 11.4287 / Max 69.636, about 0.8% above ArcMap GEODESIC because Horn weights the nearer neighbours double. ArcMap PLANAR at Z factor 1 on degrees is not comparable: it treats degrees as metres. |

## Degree-to-metre handling

For geographic DEMs the app converts degrees to metres using the WGS84 series at each row's own latitude (`core/raster/crs.py`, `cell_size_by_row`). ArcMap uses a fixed value and treats cells as square. The app's cell shape (about 25.8 m x 30.8 m at 33.5 N) is the more accurate one. For comparisons with ArcMap, use a projected DEM, or ArcMap's GEODESIC slope with the app's `method=geodesic`.

## Distance (geographic DEM, geodesic lengths)

Checked on 10 Nov 2026. Three lines drawn in ArcMap 10.8 on `test_lines.shp` (WGS 84). ArcMap length from the Python window: `Polyline.getLength("GEODESIC", "METERS")`. The app: `POST /analysis/measure/distance` with the same vertices as `points` (longitude, latitude), units metres, on the geographic DEM.

| Line | Vertices (lon, lat) | ArcMap geodesic | App | Difference |
|---|---|---|---|---|
| Short | (73.2, 33.3) to (73.25, 33.33) | 5,722.69 m | 5,722.6868 m | under 1 cm |
| Long | (73.1, 33.1) to (73.9, 33.9) | 115,754.26 m | 115,754.2576 m | under 1 cm |
| Bends | (73.1, 33.2), (73.3, 33.5), (73.5, 33.3), (73.8, 33.6) | 110,497.63 m | 110,497.6280 m | under 1 cm |

The app uses Vincenty's method on the WGS84 ellipsoid for degree-based layers (`core/measure/distance.py`, `geodesic_distance`). An earlier version used a sphere (haversine) and was off by 3 m, 71 m and 100 m on these lines. The three ArcMap values are also automated tests (`test_geodesic_matches_arcmap`).

### Distance: a loaded line layer (26 Nov 2026)

The first check above typed the vertices in by hand. This one loads ArcMap's own `test_lines.shp` into the app as a layer and measures it with `GET /analysis/measure/vector-lengths/{layer_id}` (one geodesic length per line, plus the total). Layers added from a file are stored in lon/lat, so the lengths are geodesic (WGS84).

| Line (NAME) | ArcMap geodesic | App from the .shp | Difference |
|---|---|---|---|
| short | 5,722.69 m | 5,722.6868 m | under 1 cm |
| long | 115,754.26 m | 115,754.2576 m | under 1 cm |
| bends | 110,497.63 m | 110,497.6280 m | under 1 cm |
| Total | 231,974.58 m | 231,974.5724 m | under 1 cm |

Lines in a tool result (for example contours) follow the DEM they came from: geodesic on a degree DEM, flat metres on a projected one. MultiLineStrings add their parts; points and polygons have no line length (0). Automated tests: `tests/routes/test_vector_lengths.py`.

### Distance: elevation difference

ArcMap `GetCellValue_management` returns the value of the cell a point falls in. The app normally blends the four nearest cells (bilinear), so this check used `"snap": true`, which moves each point to its cell centre. The points were chosen away from cell edges.

| Point (lon, lat) | ArcMap `GetCellValue` | App (`snap` on) |
|---|---|---|
| Start (73.1234, 33.1234) | 531 m | 531.0000 m |
| End (73.8765, 33.8765) | 1850 m | 1850.0000 m |
| Difference (end minus start) | 1319 m | 1319.0000 m |

Exact match (differences of 1e-10 m are float rounding). Without snap the app gives a bilinear value, which can differ slightly from the cell value by design; that was not compared with ArcMap.

### Distance: projected DEM (`dem_utm43.tif`, WGS 84 / UTM 43N)

Three lines in UTM metres. ArcMap: `Polyline.getLength("PLANAR", "METERS")` on a polyline in the raster's spatial reference. App: the same vertices through `POST /analysis/measure/distance`, which measures flat lengths on the grid for a projected layer.

| Line | Vertices (x, y) | ArcMap PLANAR | App | Difference |
|---|---|---|---|---|
| A | (350000, 3700000), (352000, 3701500) | 2,500.0000 m | 2,500.0000 m | 0 |
| B | (330000, 3680000), (390000, 3740000) | 84,852.8137 m | 84,852.8137 m | 0 |
| C | (335000, 3690000), (350000, 3720000), (365000, 3700000), (385000, 3730000) | 94,596.5324 m | 94,596.5324 m | 0 |

ArcMap GEODESIC on the same lines is longer (2,500.32 / 84,865.94 / 94,610.88 m, about 0.015%) because UTM shrinks distances slightly. A projected layer is measured on the grid, so the planar value is the one to compare.

Not yet compared with ArcMap: measuring a loaded line layer.

## Slope edges, percent rise, contours on a second DEM (23 Nov 2026)

| Check | Result |
|---|---|
| Percent-rise slope | Formula verified (rise x 100 = tan(slope) x 100). Min and max match ArcMap exactly. |
| Planar slope, edge cells | ArcMap fills a missing neighbour for slope, so border cells still get a value (needs at least 7 of 8 neighbours). Valid cells on the Dorre Island DEM: ArcMap 2,490,179, app 2,490,202. The value used for the one missing neighbour is close but not identical to ArcMap's (mean 9.4339 vs 9.4375). Curvature and aspect/hillshade reuse the same rule; curvature fills every missing neighbour with the centre value and matches ArcMap's valid-cell count (2,499,861). |
| Contours (Dorre Island, UTM and degree DEMs) | Same levels. ArcMap lines are about 0.3 to 0.5% longer (roughly twice the vertices) and ArcMap omits about 76 tiny loops. The app now skips zero-length loops and says so when no level falls inside the DEM range. |

## Area (geographic and projected polygons)

Test polygons drawn clockwise (ArcMap reads counter-clockwise shapefile rings as empty). ArcMap: Add Geometry Attributes (AREA_GEODESIC, PERIMETER_LENGTH_GEODESIC, and the planar fields). App: `polygon_area`.

| Polygon | ArcMap | App | Difference |
|---|---|---|---|
| Degree DEM, geodesic (73.3-73.5 E, 33.3-33.5 N) | 412,720,676.09 m2; perimeter 81,576.2803 m | 412,720,715.49 m2; 81,576.2746 m | 39 m2 in 412 km2 (1e-7); perimeter 6 mm |
| UTM 43N, planar (10 km square) | 100,000,000 m2; perimeter 40,000 m | 100,000,000 m2; 40,000 m | 0 |

Degree-DEM line length (geodesic): ArcMap 72,725.7757 m, app 72,725.7283 m (5 cm in 72.7 km). UTM line (planar): 48,899.79938 m both.

Not compared: surface (3D) area, which is hidden in the app behind a flag.

## Elevation Profile

ArcMap 3D Analyst, Stack Profile, on a 3-point line per DEM. The app profile was sampled at the same positions as ArcMap's output points (ArcMap samples about once per cell).

| DEM | ArcMap points | Largest difference |
|---|---|---|
| Degree tile (`ALPSMLC30_N033E073_DSM.tif`) | 2,645 | 0.00003 m |
| UTM (`dem_utm43.tif`) | 1,711 | 0.00003 m |
| 65 N tile (`ALPSMLC30_N065E060_DSM.tif`, 2" x 1" cells) | 2,668 | 0.00002 m |

### Profile distance axis at high latitude (26 Nov 2026)

Madam asked whether the distance axis stays right where an east-west degree gets short. Test: the 65 N tile, line (60.2, 65.2) - (60.5, 65.5) - (60.8, 65.6), ArcMap's saved Stack Profile (2,668 points, `prof_hi2`).

| | ArcMap | App |
|---|---|---|
| Total length | 0.7405 (degrees: Stack Profile measures a lat/long line flat, in degrees) | 54,037.308 m (geodesic) |
| Independent check (GeographicLib, Karney) | | 54,037.308 m |
| Height at ArcMap's 2,668 points | | largest difference 0.00005 m, mean 0.00002 m |

ArcMap's distance column has no real unit on a degree DEM, so there is nothing in metres to compare with. The app's metres agree with an independent geodesic library to the millimetre. Converting ArcMap's 0.7405 degrees with 111,320 m per degree would give 82,432 m, which is 52.5 % too long at 65 N, so the app's choice (geodesic metres) is the correct one. Test: `test_profile_distance_axis_is_geodesic_metres_at_65_north`.

On non-square cells (tiles above 60 N) ArcMap treats the raster as square cells of the smaller side before interpolating. The app does the same for the profile, for any cell ratio (`sample_bilinear(..., square_cells=True)`). Without it the 65 N profile differed by up to 11.8 m.

## Non-square cells and GEODESIC slope

ArcMap Slope (GEODESIC) on the 65 N tile writes a 1800 x 1800 output with 2" square cells, so it resamples the 3600 x 1800 input first. The app does the same (`core/raster/resample.py`, `square_cells`: area-weighted average of the covered cells, any ratio). Result against ArcMap: mean difference 0.17 degrees (largest 1.1) on a tile whose mean slope is 7 degrees. On a square-cell tile the same check gives 0.001 degrees (99.6% of cells within 0.01). ArcMap's exact resampling inside the Slope tool is not known: its own resampled DEM (Plus tool) is nearest-neighbour, but the slope agrees better with averaging.

GEODESIC slope border: ArcMap leaves the outermost ring of cells empty (3,598 x 3,598 valid cells on the 3,600 x 3,600 AW3D30 tile, 1,798 x 1,798 on the 65 N tile, 3,599 x 3,599 on the 3,601 x 3,601 SRTM tile). The app now does the same for geodesic slope on degree DEMs (`drop_border=True`). Planar slope still fills the border; ArcMap does so on projected rasters, but on a degree DEM its planar slope also leaves the outer ring empty (checked on the Hazara tile, 25 Nov 2026, see below). Geodesic aspect does the same (checked 24 Nov 2026, see below) and the app now drops the border for it too.

## Second dataset: SRTM 1 arc-second (23 Nov 2026)

`n33_e073_1arc_v3.tif`, USGS SRTM 1 Arc-Second Global, tile N33 E073 (3601 x 3601, EPSG:4326, EGM96 heights, no voids). Opens in the app unchanged. ArcMap Slope GEODESIC (DEGREE) vs the app: mean 12.1314 vs 12.1301, max 72.070 vs 72.068; mean absolute difference 0.001 degrees, 99.87% of cells within 0.01 degrees, largest difference 0.106 degrees.

## Curvature on a degree DEM (24 Nov 2026)

ArcMap's Curvature (Spatial Analyst) has **no geodesic or unit option** - it shows a "needs a Z factor" warning on a
degree DEM and then uses the cell size in degrees. Run on `ALPSMLC30_N033E073_DSM.tif` (z factor 1) its output is
identical, cell for cell (max difference 0), to the same Zevenbergen-Thorne formula with the cell size set to
0.000278 (degrees). Values reach plus/minus 1.5e11, so ArcMap's degree-DEM curvature is not usable. The app instead converts each
row's cell size to metres first, and gets values of -18 to +15 (std 1.08) on the same tile.

Because ArcMap cannot give a correct answer here, the app was checked against an exact answer instead:
a synthetic degree DEM shaped as a smooth bowl (curvature exactly -0.2) gives -0.2009, -0.2001, -0.1987 and -0.1983
at 0, 33, 65 and 80 degrees latitude (worst error 0.9 %, from a sphere being used in the test and the ellipsoid in the app).
This is now the test `tests/core/test_curvature_degrees.py`.
As a rough cross-check, ArcMap's Curvature on the UTM version of Copernicus N65 and the app on the degree version of the
same tile have similar distributions (std 0.27 vs 0.34); they are not identical because the UTM grid is coarser and
curvature depends on cell size. Honest wording: "on a degree DEM the app converts to metres before computing curvature;
ArcMap cannot, so it was verified against a known surface, not against ArcMap output."

## Degrees to UTM: Project Raster (24 Nov 2026)

Used by Project Settings > Analyze in UTM. Source: `ALPSMLC30_N065E060_DSM.tif` (AW3D30, 65N, 3600 x 1800, 1" x 2"
cells). ArcMap's Project Raster to WGS 84 / UTM 41N was compared with the app's reprojection (same rasterio warp
used by Analyze in UTM) **on ArcMap's own output grid**, cell by cell.

| Check | ArcMap vs app |
|---|---|
| Zone chosen automatically | 41N (EPSG:32641), identical |
| Valid cells, bilinear | ArcMap 5,827,626; app 5,827,694 (68 extra edge cells, none missing) |
| **Bilinear** height difference | mean 0.30 m, 99th percentile 1.18 m, max 13.3 m; 98.2% of cells within 1 m |
| Valid cells, nearest | ArcMap 5,732,291; app 5,732,361 (70 extra, none missing) |
| **Nearest** cell-by-cell | only 33% of cells identical, 54% within 1 m, mean 3.76 m, 99th percentile 35 m |
| Nearest overall statistics | mean 502.4 m (ArcMap) vs 504.7 m (app); std 325.2 vs 327.3 |
| Nearest texture | mean height jump between neighbouring cells 3.37 m (ArcMap) vs 2.75 m (app) |

What this means in plain words:
- **Zone selection and bilinear (the app's default) match ArcMap.** The 0.3 m mean difference is interpolation detail.
- **Nearest does not match cell by cell.** The overall statistics agree within about 0.5%, but ArcMap's output is rougher
  than ours, so it picks source cells in a different pattern. The cause is not known yet. It is not a data problem: the
  same result came from `dsm_n65.tif` and from the original source file. Nearest is therefore **not claimed as
  validated**. Bilinear is the default and is what Analyze in UTM uses unless the user changes it.
- (Written 24 Nov, before the grid rule was copied; see "Project Raster grid rule" below.) The app's default cell size then (29.987 m) differed slightly from ArcMap's (30 m), so on their own grids the two outputs
  are offset by a fraction of a cell. The comparison above avoids this by using ArcMap's grid.

Slope in UTM (AW3D30 N033E073, bilinear) is 12.71 degrees mean against 13.09 planar / 12.99 geodesic on the degree DEM:
about 2-3% lower, because bilinear resampling smooths the surface.

## Quality & Statistics (Layer Statistics, Histogram, NoData Check, Outlier Check)

Tested on 4 rasters: AW3D30 N033E073 (integer, 3600x3600), Copernicus N65 (float), and two UTM-reprojected
versions of N65 that have NoData borders (about 10 % of the cells). ArcMap numbers come from ArcMap 10.8:
**Calculate Statistics with skip factor 1** (every cell, written to the file's .aux.xml) and
**Build Raster Attribute Table** (exact count of cells per value).

| Tool | What was compared | Result |
|---|---|---|
| Layer Statistics | min, max, mean, std dev on all 4 rasters | min and max identical; mean identical to 11 digits; std dev identical to 11 digits **after** the change below |
| Histogram | AW3D30 (12,960,000 cells, 3,147 distinct heights): app bins vs the same bins rebuilt from ArcMap's per-value counts, 50 and 256 bins | every bin identical (0 bins differ), totals equal |
| NoData Check | UTM41N: ArcMap valid cells 5,827,626 vs app 5,827,626; so NoData = 657,684 in both. AW3D30: 0 in both | identical |
| Outlier Check | ArcMap has no outlier tool. Recomputed by hand from ArcMap's own value table (own weighted percentile, no numpy) | IQR fences and outlier counts identical; z-score fences identical to 4 decimals, counts identical |

Two small differences were found and fixed on the app side:
1. **Standard deviation** - ArcMap divides by n-1 (sample form); the app divided by n. The gap was about 1e-7 of the
   value on these big rasters but it is now exactly ArcMap's definition. The z-score outlier rule uses the same std.
2. **Mean accuracy** - the app added up in 32-bit (mean off by about 0.0007 on the AW3D30 tile); it now adds up in 64-bit.

Not compared with ArcMap (no matching ArcMap figure): the **median** shown by Layer Statistics, and the
Outlier Check itself (checked by hand calculation only, as above). The histogram default is 50 bins; ArcMap's
display histogram uses 256, and both bin layouts were checked.

### Re-check on 25 Nov 2026 (AW3D30 N033E073, ArcMap Calculate Statistics with skip factor 1)

| Check | ArcMap 10.8 | App |
|---|---|---|
| DEM 3600 x 3600: min / max | 213 / 3393 | 213 / 3,393 |
| DEM mean | 781.76753202159 | 781.7675 |
| DEM std dev | 458.8890799339 | 458.8891 |
| DEM NoData cells (Is Null, then attribute table) | 0 of 12,960,000 | 0 of 12,960,000 |
| UTM slope exported by the app, 3326 x 3949 (Is Null, then attribute table) | 388,570 NoData, 12,745,804 valid | 388,570 NoData, 12,745,804 valid |

ArcMap's legend High and Low are only estimates when statistics have not been built (the legend showed 3375 and 219
for this DEM). Always run Calculate Statistics with skip factor 1 before comparing. The app panel values above are
shown to 4 decimals.

## Slope on an identical UTM raster (25 Nov 2026)

The two programs project a degree DEM to UTM with different grids, so slope statistics were compared on **one shared
raster**: ArcMap's own Project Raster output (`Proje3`, WGS 84 / UTM 43N, 28.606114 m cells, 3304 x 3924, 16 bit,
NoData 32767), exported to TIFF and loaded in the app. Slope: DEGREE, PLANAR, z factor 1 in both.

| Statistic | ArcMap Slope | App Slope |
|---|---|---|
| Minimum | 0 | 0.0000 |
| Maximum | 71.11460876 | 71.1146 |
| Mean | 13.01438340 | 13.0143 |
| Std dev | 11.55834811 | 11.5583 |
| Valid cells | not yet compared | 12,576,512 (NoData 388,384) |

Maximum and std dev agree to the 4 decimals shown. The mean differs by about 0.0001 degrees (under 0.001 %). The most
likely cause is how the outer ring of cells is treated, but this has not been checked: ArcMap's NoData count for its
slope raster still has to be compared with 388,384.

**Why the app's own UTM conversion first gave a different mean (12.71 against 13.01).** Two things differed, and
they were separated on 25 Nov 2026 (section below): the resampling method (large effect) and the output grid
(small effect). The slope formula itself agrees when the input is identical.

## Project Raster grid rule and resampling (25 Nov 2026)

**Rule copied from ArcMap.** When the cell size is left empty, ArcMap 10.8 uses: cell size = square root of
(area of the projected bounding box / number of input cells); the grid starts at the top-left corner of the projected
bounding box; rows and columns are rounded up. For AW3D30 N033E073 to UTM 43N this gives 28.606114009 m
(ArcMap: 28.6061140093 m), 3304 x 3924 cells and the same top-left corner (313152.777, 3763959.140) as ArcMap's
Proje3. The app now uses this rule by default (`reproject(..., grid="arcmap")`); the earlier GDAL rule is still
available as `grid="gdal"`. Test: `tests/core/test_reproject_grid.py`.
Checked on one dataset and one zone only; for other zones and for geographic output the rule is applied the same way
but not compared with ArcMap.

**Heights, app against ArcMap's Proje3 (same grid, 12,590,707 cells valid in both):**

| Resampling | Within 0.5 m | Within 1 m | Within 5 m | Mean abs difference |
|---|---|---|---|---|
| Nearest | 96.4 % | 97.3 % | 98.6 % | 0.22 m |
| Bilinear | 33.7 % | 50.4 % | 88.9 % | 1.97 m |
| Cubic | 36.0 % | 52.7 % | 89.8 % | 1.86 m |

Proje3 was therefore made with ArcMap's default resampling, **nearest** (consistent with the table; the dialog setting
was not re-read). Cells that differ are mostly where the two programs pick a different neighbouring source cell;
the largest single difference is 76 m. The app has 12,590,849 valid cells, ArcMap 12,590,707 (142 more, at the edge).
The bilinear result seen on 24 Nov (98.2 % within 1 m) was against an ArcMap output made with bilinear, so the two
comparisons do not conflict.

**Slope after projecting in the app (DEGREE, PLANAR) against ArcMap's slope on Proje3 (mean 13.0144, max 71.1146):**

| App grid | Resampling | Max | Mean |
|---|---|---|---|
| ArcMap rule (28.6061 m) | nearest | 71.1146 | 13.0141 |
| ArcMap rule (28.6061 m) | bilinear | 67.5309 | 12.6966 |
| Old GDAL rule (28.4159 m) | nearest | 71.4447 | 13.0271 |
| Old GDAL rule (28.4159 m) | bilinear | 67.6895 | 12.7080 |

Reading: resampling moves the mean by about 0.32 degrees (bilinear smooths the terrain, so slopes drop), the grid by
about 0.013 degrees. With the ArcMap grid rule and nearest the maximum equals ArcMap's to 4 decimals and the mean is
0.0003 degrees away. Cause found on 1 Dec 2026: the app's slope run directly on ArcMap's own Proje3 gives mean 13.0144 and max 71.1146, the same as ArcMap to 4 decimals (12,576,512 valid cells). So the slope calculation matches; the 0.0003 comes only from the projection step, where about 3.6 % of cells pick a different neighbouring source cell (see above). Bilinear is still the app's default resampling
(Project Settings); ArcMap's default is nearest. Which to prefer for analysis is a modelling choice, not a
validation question; to compare with ArcMap, choose nearest.

## Other tools on a UTM raster (25 Nov 2026)

All run on `dem_utm43.tif` (ArcMap's bilinear projection of AW3D30 N033E073, UTM 43N, 28.606 m, 3304 x 3924, whole
metres), the raster ArcMap's own outputs below were made from. Cell size 28.6061140 m in the app.

**Against ArcMap output files (cell-by-cell):**

| Tool | Cells compared | Result |
|---|---|---|
| Curvature (Z 1) | 12,590,707 | 100 % identical, largest difference 0. Std 0.8366 and range -10.3873 to 11.4871 in both. |
| Hillshade (Az 315, Alt 45, Z 1) | 12,576,259 | 100 % identical after ArcMap's 8-bit storage (largest difference 0). Mean 171.513, std 37.790 in both. |

The app also gives a value in 253 edge cells of the hillshade where ArcMap's raster has NoData; those were not compared.

**Against an independent implementation of the published formula (not an ArcMap output, because none was made on
UTM). TPI, Roughness and Ruggedness exist only in the backend (API and client); the desktop app has no tool for them, so
they are not part of what a desktop user can run:**

| Tool | Formula used for the check | Result |
|---|---|---|
| Aspect | Esri/Horn: 3 x 3 weights 1-2-1, compass degrees, flat = -1 | 12,475,258 non-flat cells: 100 % within 0.001 degrees, largest difference 0.0000. 101,001 flat cells in the reference are blank in the app (ArcMap writes -1). |
| TPI | cell minus mean of its 8 neighbours | 12,576,259 cells identical (difference 0). |
| Roughness | largest minus smallest height in the 3 x 3 window | 12,576,259 cells identical (difference 0). Max 179 m. |
| Ruggedness (Riley) | square root of the sum of squared differences to the 8 neighbours | 12,576,259 cells, largest difference 7.5e-6 (float rounding). Max 168.306. |

This shows the backend computes these formulas correctly; it does not show that ArcMap gives the same, since ArcMap has no
single tool for TPI, Roughness or Ruggedness and no ArcMap Aspect output exists for a UTM raster. Aspect on a degree
raster was matched to ArcMap earlier (see above). Running ArcMap's Aspect on `dem_utm43.tif` would close that.

**Which resampling made which ArcMap raster.** Proje3 (nearest, 96.4 % within 0.5 m of the app) and `dem_utm43.tif`
(bilinear, 94.0 % within 1 m of the app) are the same grid but differ in height by 1.83 m on average, so statistics
from one must not be compared with the other.

## Third dataset: Hazara, AW3D30 N034E073 (25 Nov 2026)

Tile 34-35 N, 73-74 E, 3600 x 3600, 1" cells, no NoData (statistics: min 514, max 5278, mean 2284.5077982, ArcMap with
skip factor 1 and app identical). ArcMap 10.8 was driven by a script (arcpy, ArcGIS Python 2.7), not by hand; outputs
are in `D:\New\arcmap_test\hazara`. The app side was run through its own service functions (the code the buttons call).

**1. Output grid when projecting to UTM 43N.** App (new default) and ArcMap, both resampling: 3285 x 3946 cells, cell
28.4526449714 m, top-left corner (315290.169, 3874870.635): identical. This confirms the grid rule from the 33 N tile on
a second tile.

**2. Tools on ArcMap's own UTM raster** (same input raster in both programs, so only the formulas are compared):

| Tool | Nearest raster | Bilinear raster |
|---|---|---|
| Hillshade (315, 45, Z 1) | 100 % identical (12,566,059 cells) | 100 % identical |
| Curvature | 100 % within 1e-4, largest difference 2e-14 | same, 1e-14 |
| Slope (degrees, planar) | 99.998 % within 0.001 degrees | 99.998 % |
| Aspect (flat = -1) | 99.998 % within 0.001 degrees | 99.998 % |

All 211 slope cells that differ by more than 0.001 degrees touch a NoData neighbour (largest 5.7 degrees); the app also
gives a value in 70 outer-edge cells where ArcMap leaves NoData. Nothing else differs.

**3. App's own projection against ArcMap's.** With nearest, heights are identical in 95.9 % of cells (the rest pick
another neighbouring source cell, up to 153 m), and slope means are 29.1749 (app) and 29.1751 (ArcMap). With bilinear the
heights are not identical (46.8 % within 0.5 m, largest 11.6 m) and the slope mean is 28.92 against 28.95, because ArcMap
stores the result as whole metres and the app keeps decimals. This is a storage difference, not a formula error.

**4. Slope and Aspect on the degree DEM (ArcMap run with the method named explicitly):**

| Mode | Result |
|---|---|
| GEODESIC slope | Mean 29.1984 in both; 98.5 % of cells within 0.01 degrees, all within 0.14 degrees. |
| GEODESIC aspect | 86.9 % within 0.01 degrees, 99.7 % within 0.1; a few cells near flat differ by up to 179 degrees (direction near 0 or 180). |
| PLANAR slope, app as designed | App mean 29.29 against ArcMap 27.29: not comparable, by design (below). |

**ArcMap's planar rule on a degree DEM, found by fitting:** one fixed square cell of 30.834 m in both directions
(consistent with 111,000 m per degree x 1 arc-second = 30.833 m; the fit has a resolution of about 0.002 m). With that cell
size the app's planar formulas reproduce ArcMap: slope 100 % within 0.001 degrees (largest 0.0006), aspect 100 % within
0.001 degrees (largest 0.00003). The app by default uses each row's true size (about 30.8 m north-south and 25.4 m
east-west here), which is more accurate and gives a 2 degree higher mean. ArcMap's planar slope on a degree DEM also leaves
the outer ring empty (3,598 x 3,598 valid cells); the app's planar slope fills it. No option in the app currently copies
the ArcMap rule.

**5. Contours** on ArcMap's UTM raster (nearest), base 0:

| Interval | App separate lines | ArcMap lines | App total length | ArcMap total length | Ratio |
|---|---|---|---|---|---|
| 100 m | 4,855 | 4,995 | 64,025,998 m | 64,315,417 m | 0.9955 |
| 50 m | 9,592 | 9,861 | 127,979,481 m | 128,552,375 m | 0.9955 |

The app stores one feature per level (47 and 95), ArcMap one per line, so only lines and length can be compared. Total length
is 0.45 % shorter in the app and the line count about 2.8 % lower. Investigated on 1 Dec 2026 (100 m, same raster):
- Line count: 136 of the 140 extra ArcMap lines are short ones. Under 60 m long ArcMap has 683 lines against the app's 591, and from 60 to 200 m it has 1,306 against 1,262 (together only about 5 km of length). From 200 m up the counts are almost the same (1,420 vs 1,417 and 1,586 vs 1,585).
- Length: the whole 0.45 % sits in the long lines (63.18 million m in the app, 63.46 million m in ArcMap, same number of lines). ArcMap writes about 2.1 times as many vertices (6.04 million vs 2.87 million).
- Not caused by cells that are exactly on a contour height: nudging every cell by plus or minus 0.001 m changes the app's length by less than 0.01 %.
- Partly the curve shape: inside a cell the true (bilinear) contour is a gentle curve, and the app's straight chord from edge to edge is a little shorter. Refining each cell 8 times makes the app's lines 0.19 % longer, so this explains about two fifths of the gap. Cutting every cell into two triangles instead gives 1.08 % longer, which is too much, so ArcMap is not doing that either. The rest (about 0.25 %) comes from ArcMap's own way of drawing lines, which is not published.
- Decision: left as is. Total length differs by 0.45 %, mostly from curve detail inside cells and from a few short loops. Line positions were not compared one by one.

## Not yet validated
AW3D30 3 and 6 arc-second latitude-band tiles: no tile available yet (the JAXA download link gave a 404). Closed on 1 Dec 2026 as low risk: the same maths was checked against ArcMap on other degree DEMs at several latitudes (33 N, 65 N, 80 N, 81 S). It will be checked when a tile is available.
Surface (3D) area (hidden in the app behind a flag). Hillshade and Aspect (planar) on Copernicus tiles above 50 N. Aspect on a UTM raster has no ArcMap output to compare with.
Layer Statistics, Histogram, NoData Check and Outlier Check are done (see above). Roughness, TPI and Ruggedness are backend-only (no desktop tool) and have no single ArcMap tool; on 25 Nov 2026 they were compared with independent
implementations of their definitions (see above), not with Raster Calculator output.
- Degree-to-UTM **nearest** resampling: cause found on 25 Nov 2026 (different output grid, not the resampling code). With ArcMap's grid rule 96.4 % of cells are within 0.5 m. The 3.6 % that differ (neighbour choice at cell boundaries) are not explained.
