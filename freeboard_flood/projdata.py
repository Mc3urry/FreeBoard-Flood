import importlib.util
import os
import sys
from pathlib import Path

from .errors import FreeBoardError


def _works():
    import pyproj

    try:
        pyproj.CRS.from_epsg(32614).to_wkt()
        return True
    except Exception:
        return False


def _package_dir(name):
    spec = importlib.util.find_spec(name)
    return Path(spec.origin).parent if spec and spec.origin else None


def _candidates():
    found = []
    pp = _package_dir("pyproj")
    if pp:
        found.append(pp / "proj_dir" / "share" / "proj")
    found += [Path(sys.prefix) / "Library" / "share" / "proj", Path(sys.prefix) / "share" / "proj"]
    for var in ("PROJ_DATA", "PROJ_LIB"):
        for part in (os.environ.get(var) or "").split(os.pathsep):
            if part:
                found.append(Path(part))
    for pkg in ("pyogrio", "rasterio", "fiona"):
        d = _package_dir(pkg)
        if d:
            found.append(d / "proj_data")
    seen, out = set(), []
    for p in found:
        key = str(p).lower()
        if key not in seen and (p / "proj.db").is_file():
            seen.add(key)
            out.append(p)
    return out


def ensure_proj(log=None):
    if _works():
        return None
    import pyproj.datadir as dd

    tried = _candidates()
    for folder in tried:
        try:
            dd.set_data_dir(str(folder))
        except Exception:
            continue
        if _works():
            if log:
                log.info(f"Coordinate systems: using the PROJ database in {folder}")
            return str(folder)
    import pyproj

    raise FreeBoardError(
        "pyproj can't read a coordinate-system database (proj.db), so no coordinate system can be used. "
        f"pyproj {pyproj.__version__} (PROJ {pyproj.proj_version_str}) in {sys.prefix}. "
        f"PROJ_DATA={os.environ.get('PROJ_DATA')!r}, PROJ_LIB={os.environ.get('PROJ_LIB')!r}. "
        "Tried: " + ("; ".join(map(str, tried)) or "no proj.db found") + ". "
        "Reinstalling pyproj with pip in this environment usually fixes it: python -m pip install --force-reinstall "
        "pyproj"
    )
