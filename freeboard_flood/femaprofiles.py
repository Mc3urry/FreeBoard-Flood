import math
import os
import re

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
import rasterio.features
import rasterio.windows
import shapely
from rasterio.enums import Resampling

from .data import layer_crs, parse_source, read_vector
from .errors import FreeBoardError
from .floods import FT_PER_M, _fema_zones, interpolate_wse
from .prepare import to_acres

PROFILES = {10: "WSEL_10PCT", 25: "WSEL_4PCT", 50: "WSEL_2PCT", 100: "WSEL_1PCT", 500: "WSEL_02PCT"}
PERCENT = {10.0: 10, 4.0: 25, 2.0: 50, 1.0: 100, 0.2: 500}
BASE_FIELDS = ("WSE_FT", "WSEL_REG", "ELEV")
MAX_CELLS = 4_000_000
CHUNK = 250_000


def _event_rp(text):
    t = str(text or "").upper()
    if any(w in t for w in ("FUTURE", "PLUS", "MINUS", "WITHOUT", "LEVEE")):
        return None
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:PERCENT|PCT|%)", t)
    return PERCENT.get(float(m.group(1))) if m else None


def _feet(gdf, values, field):
    v = pd.to_numeric(values, errors="coerce")
    if "LEN_UNIT" in gdf and field != "WSE_FT":
        metres = gdf["LEN_UNIT"].fillna("").astype(str).str.upper().str.startswith("MET")
        v = v.where(~metres, v * FT_PER_M)
    return v.where(v > -8000)


def read_profiles(specs, frame, crs, base_dir):
    specs = specs if isinstance(specs, list) else [specs]
    parts = {rp: [] for rp in PROFILES}
    for spec in specs:
        src = parse_source(spec, base_dir)
        src_crs = layer_crs(src)
        bbox = tuple(gpd.GeoSeries([frame], crs=crs).to_crs(src_crs).total_bounds) if src_crs else None
        gdf = read_vector(src, bbox=bbox)
        gdf = gdf.rename(columns={c: c.upper() for c in gdf.columns if c != gdf.geometry.name})
        gdf = gdf[gdf.geometry.notna()].to_crs(crs).reset_index(drop=True)
        long_rp = gdf["EVENT_TYP"].map(_event_rp) if "EVENT_TYP" in gdf and "WSEL" in gdf else None
        for rp, field in PROFILES.items():
            vals = _feet(gdf, gdf[field], field) if field in gdf else pd.Series(np.nan, index=gdf.index)
            if long_rp is not None:
                vals = vals.where(vals.notna(), _feet(gdf, gdf["WSEL"], "WSEL").where(long_rp == rp))
            if rp == 100:
                other = long_rp.notna() & (long_rp != 100) if long_rp is not None else pd.Series(False, gdf.index)
                for base in BASE_FIELDS:
                    if base in gdf:
                        vals = vals.where(vals.notna() | other, _feet(gdf, gdf[base], base))
            ok = vals.notna().to_numpy()
            parts[rp].append(
                gpd.GeoDataFrame({"WSE_FT": vals[ok].to_numpy()}, geometry=gdf.geometry.values[ok], crs=crs)
            )
    return {
        rp: gpd.GeoDataFrame(pd.concat(p, ignore_index=True), geometry="geometry", crs=crs)
        for rp, p in parts.items()
        if p and sum(len(x) for x in p)
    }


def prepare_events(cfg_flood, base_dir, work_dir, crs, frame, log):
    if not (cfg_flood.get("fema_zones") and cfg_flood.get("fema_wse_lines")):
        return cfg_flood
    profiles = read_profiles(cfg_flood["fema_wse_lines"], frame, crs, base_dir)
    if not any(rp != 100 for rp in profiles):
        return cfg_flood
    names = ", ".join(f"{rp}-yr" for rp in sorted(profiles))
    if not cfg_flood.get("ground_elevation"):
        log.warning(
            f"  The FEMA cross-sections carry flood profiles ({names}), but mapping them needs a ground elevation "
            "raster. Using the FEMA zones for the 100-yr and 500-yr floods only."
        )
        return cfg_flood
    log.info(f"FEMA flood profiles on the cross-sections: {names}. Building a depth grid for each.")
    zones = _fema_zones(parse_source(cfg_flood["fema_zones"], base_dir), frame, crs, log)
    zones = zones[shapely.intersects(frame, zones.geometry.values)].reset_index(drop=True)
    if len(zones) == 0:
        raise FreeBoardError("No FEMA 1% or 0.2% annual-chance zones in or near the study area.")
    gsrc = parse_source(cfg_flood["ground_elevation"], base_dir)
    g_scale = FT_PER_M if str(cfg_flood.get("ground_units", "feet")).lower() == "meters" else 1.0
    with rasterio.open(gsrc.path) as dem:
        if dem.crs is None:
            raise FreeBoardError(f"{gsrc.label} has no coordinate system.")
        z_dem = zones.to_crs(dem.crs)
        win = rasterio.windows.from_bounds(*z_dem.total_bounds, transform=dem.transform)
        win = win.round_offsets().round_lengths().intersection(rasterio.windows.Window(0, 0, dem.width, dem.height))
        step = max(1, math.ceil(math.sqrt(win.width * win.height / MAX_CELLS)))
        shape = (max(1, int(win.height // step)), max(1, int(win.width // step)))
        ground = dem.read(1, window=win, out_shape=shape, masked=True, resampling=Resampling.average)
        ground = ground.astype("float64").filled(np.nan) * g_scale
        transform = dem.window_transform(win) @ rasterio.Affine.scale(win.width / shape[1], win.height / shape[0])
        dem_crs = dem.crs
    if step > 1:
        log.info(f"  Ground elevation averaged to {abs(transform.a):g}-unit cells to keep the grids a workable size.")
    pct = z_dem["FB_ZONE_PCT"].to_numpy()
    any_zone = rasterio.features.rasterize(
        [(g, 1) for g in z_dem.geometry.values], out_shape=shape, transform=transform, fill=0, dtype="uint8"
    ).astype(bool)
    one = rasterio.features.rasterize(
        [(g, 1) for g, p in zip(z_dem.geometry.values, pct) if p == 1.0],
        out_shape=shape,
        transform=transform,
        fill=0,
        dtype="uint8",
    ).astype(bool)
    rows, cols = np.nonzero(any_zone & np.isfinite(ground))
    xs, ys = rasterio.transform.xy(transform, rows, cols)
    pts = gpd.GeoDataFrame(geometry=gpd.points_from_xy(xs, ys), crs=dem_crs).to_crs(crs)
    z = ground[rows, cols]
    in_one = one[rows, cols]
    zone_of = np.full(len(rows), -1)
    p_i, z_i = shapely.STRtree(zones.geometry.values).query(pts.geometry.values, predicate="intersects")
    zone_of[p_i] = z_i
    zi = np.maximum(zone_of, 0)
    bfe = np.where(zone_of >= 0, zones["STATIC_BFE"].to_numpy("float64")[zi], np.nan)
    ao = np.where(zone_of >= 0, zones["DEPTH"].to_numpy("float64")[zi], np.nan)
    os.makedirs(work_dir, exist_ok=True)
    meta = {
        "driver": "GTiff",
        "width": shape[1],
        "height": shape[0],
        "count": 1,
        "dtype": "float32",
        "crs": dem_crs,
        "transform": transform,
        "nodata": np.nan,
        "compress": "deflate",
        "predictor": 3,
        "tiled": True,
    }
    events = []
    empty = gpd.GeoDataFrame({"WSE_FT": []}, geometry=[], crs=crs)
    lower = np.full(len(rows), np.nan)
    for rp in sorted(set(profiles) | {100}):
        domain = in_one if rp <= 100 else np.ones(len(rows), bool)
        zsel = zones[zones["FB_ZONE_PCT"] == 1.0] if rp <= 100 else zones
        wse = np.full(len(rows), np.nan)
        idx = np.flatnonzero(domain)
        for k in range(0, len(idx), CHUNK):
            part = idx[k : k + CHUNK]
            wse[part] = interpolate_wse(pts.iloc[part], zsel, profiles.get(rp, empty))
        depth = wse - z
        if rp == 100:
            depth = np.where(np.isfinite(bfe), bfe - z, depth)
            depth = np.where(np.isfinite(ao) & ~np.isfinite(depth), ao, depth)
        depth = np.where(domain, np.fmax(depth, lower), np.nan)
        lower = depth
        wet = np.isfinite(depth) & (depth > 0)
        grid = np.full(shape, np.nan, dtype="float32")
        grid[rows[wet], cols[wet]] = depth[wet]
        path = os.path.join(work_dir, f"fema_depth_{rp}yr.tif")
        with rasterio.open(path, "w", **meta) as ds:
            ds.write(grid, 1)
        deepest = float(np.nanmax(grid)) if wet.any() else 0.0
        log.info(f"  {rp}-yr profile: water on {wet.sum():,} cells, deepest {deepest:,.1f} ft")
        if rp == 100 and not wet.any():
            log.warning("  No 1% water surface (profile, BFE line or static BFE) reaches the ground: 100-yr is dry.")
        elif rp == 100:
            blank = in_one & ~np.isfinite(depth)
            acres = to_acres(blank.sum() * abs(transform.a * transform.e), dem_crs)
            if acres >= 1:
                log.info(
                    f"  {acres:,.0f} acres of 1% zone have no flood elevation (approximate A zones away from the "
                    "cross-sections): dry in every profile."
                )
        events.append({"name": f"{rp}yr", "return_period": rp, "source": path})
    if 500 not in profiles:
        path = os.path.join(work_dir, "fema_zones_500yr.gpkg")
        zones[["FLD_ZONE", "geometry"]].to_file(path, layer="zones_500yr", driver="GPKG")
        log.info("  No 0.2% profile: the 500-yr flood is the FEMA 1% and 0.2% zones, without depth.")
        events.append({"name": "500yr", "return_period": 500, "source": f"{path}|layername=zones_500yr"})
    drop = ("fema_zones", "fema_wse_lines", "ground_elevation", "ground_units")
    out = {k: v for k, v in cfg_flood.items() if k not in drop}
    out["events"] = events
    out["depth_units"] = "feet"
    return out
