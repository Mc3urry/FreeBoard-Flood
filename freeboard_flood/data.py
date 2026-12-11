import os
import re
import warnings
from dataclasses import dataclass
from typing import Optional

import geopandas as gpd
import pyogrio

from .errors import FreeBoardError

warnings.filterwarnings("ignore", message="Measured \\(M\\) geometry types are not supported")

RASTER_EXT = {".tif", ".tiff", ".img", ".vrt", ".asc", ".flt", ".adf"}


@dataclass
class Source:
    path: str
    layer: Optional[str] = None

    @property
    def label(self):
        return f"{os.path.basename(self.path)}{(' / ' + self.layer) if self.layer else ''}"

    @property
    def is_raster(self):
        return self.layer is None and os.path.splitext(self.path)[1].lower() in RASTER_EXT


def parse_source(spec, base_dir="."):
    if spec is None:
        return None
    if isinstance(spec, Source):
        return spec
    if isinstance(spec, dict):
        path, layer = spec.get("path"), spec.get("layer")
        if not path:
            raise FreeBoardError("A layer entry is missing its 'path'.")
    else:
        path, layer = str(spec), None
        m = re.match(r"^(.*?)\|layername=(.+)$", path)
        if m:
            path, layer = m.group(1), m.group(2)
        else:
            m = re.match(r"^(.*?\.gdb)[\\/]+(.+)$", path, flags=re.IGNORECASE)
            if m:
                path, layer = m.group(1), re.split(r"[\\/]+", m.group(2))[-1]
            else:
                m = re.match(r"^(.*?\.gpkg)[\\/]+(?:main\.)?(.+)$", path, flags=re.IGNORECASE)
                if m:
                    path, layer = m.group(1), m.group(2)
    if not os.path.isabs(path):
        path = os.path.normpath(os.path.join(base_dir, path))
    return Source(path, layer)


def _check(src):
    if not os.path.exists(src.path):
        raise FreeBoardError(f"Can't find {src.path}. Check the path and that the drive is connected.")
    if src.layer:
        try:
            layers = [name for name, _ in pyogrio.list_layers(src.path)]
        except Exception as exc:
            raise FreeBoardError(f"Couldn't open {src.path}: {exc}") from exc
        if src.layer not in layers:
            close = [n for n in layers if src.layer.lower() in n.lower() or n.lower() in src.layer.lower()][:5]
            more = " and others" if len(layers) > 15 else ""
            hint = f" Did you mean: {', '.join(close)}?" if close else f" Layers in it: {', '.join(layers[:15])}{more}."
            raise FreeBoardError(f"Layer '{src.layer}' isn't in {os.path.basename(src.path)}.{hint}")


def read_vector(src, bbox=None):
    _check(src)
    try:
        gdf = gpd.read_file(src.path, layer=src.layer, bbox=bbox, engine="pyogrio")
    except Exception as exc:
        raise FreeBoardError(f"Couldn't read {src.label}: {exc}") from exc
    if gdf.crs is None:
        raise FreeBoardError(f"{src.label} has no coordinate system. Define its projection, then run again.")
    gdf = gdf[gdf.geometry.notna() & ~gdf.geometry.is_empty].copy()
    return gdf


def layer_crs(src):
    _check(src)
    info = pyogrio.read_info(src.path, layer=src.layer)
    return info["crs"]
