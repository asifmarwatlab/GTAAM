# -*- mode: python ; coding: utf-8 -*-
# PyInstaller recipe for GTAAM.exe (window + backend in one program).
# Run it with packaging\build.ps1, not by hand.
import shutil
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).parent
FRONT = ROOT / "frontend" / "frontend"
BACK = ROOT / "backend"

# The backend's folders are importable by name (routes, services, core ...); the packer must see them.
sys.path.insert(0, str(BACK))

datas = [
    (str(FRONT / "ui" / "assets"), "ui/assets"),     # icons and logo
    (str(FRONT / "ui" / "styles.qss"), "ui"),         # the stylesheet
]
for pkg in ("rasterio", "fiona", "pyproj"):           # GDAL / PROJ data files travel with these
    datas += collect_data_files(pkg)

hiddenimports = ["main", "config", "uvicorn.logging", "uvicorn.loops.asyncio",
                 "uvicorn.protocols.http.h11_impl", "uvicorn.lifespan.on"]
for pkg in ("routes", "services", "core", "shared", "schemas"):
    hiddenimports += collect_submodules(pkg)
# rasterio / fiona load some of their own modules by name from compiled code (for example
# rasterio.serde), where the packer cannot see them. Pack every module of both.
for pkg, skip in (("rasterio", ("rasterio.rio", "rasterio.tools")), ("fiona", ("fiona.fio",))):
    hiddenimports += collect_submodules(pkg, filter=lambda name, skip=skip: not name.startswith(skip))
for pkg in ("pyproj", "contourpy"):                   # same reason: compiled code imports their modules
    hiddenimports += collect_submodules(pkg)
hiddenimports += ["rasterio.sample", "rasterio.control", "rasterio.crs",
                  "rasterio.vrt", "rasterio._features", "fiona.schema",
                  "matplotlib.backends.backend_qtagg"]

excludes = ["PyQt5", "PySide2", "PySide6", "tkinter", "pytest", "ruff", "IPython", "scipy",
            "skimage", "matplotlib.backends.backend_tkagg", "matplotlib.backends.backend_gtk3agg"]

# The window's start file and the backend's start file are both called main.py. Packed into one
# program they would collide (the backend would never be found). So the window starts from a copy
# with another name; the backend keeps the name "main".
ENTRY = ROOT / "build" / "entry"
ENTRY.mkdir(parents=True, exist_ok=True)
shutil.copyfile(FRONT / "main.py", ENTRY / "gui_main.py")

a = Analysis(
    [str(ENTRY / "gui_main.py")],
    pathex=[str(BACK), str(FRONT)],                   # backend first, so "main" is the backend's main.py
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=excludes,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="GTAAM",
    console=False,                                    # no black console window
    icon=str(FRONT / "ui" / "assets" / "gtaam_tool_icon.png"),
)
coll = COLLECT(exe, a.binaries, a.datas, name="GTAAM")
