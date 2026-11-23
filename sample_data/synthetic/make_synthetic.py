import logging
import os
import sys
import time

import geopandas as gpd
import numpy as np
import rasterio
import rasterio.windows
import shapely
from cedarfork import fema as F
from cedarfork import nsi as N
from cedarfork import overview as O
from cedarfork import place as P
from cedarfork import plan as PL
from cedarfork import styles as S
from cedarfork import terrain as T
from rasterio import features
from rasterio.transform import from_origin

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
GPKG = "cedar_fork.gpkg"
PLANS = {10: "p01", 25: "p02", 50: "p03", 100: "p04", 500: "p05"}


def _raster(path, arr, dtype, nodata=None):
    profile = {
        "driver": "GTiff",
        "width": arr.shape[1],
        "height": arr.shape[0],
        "count": 1,
        "dtype": dtype,
        "crs": T.CRS,
        "transform": from_origin(T.X0, T.Y0 + T.LY, T.CELL, T.CELL),
        "compress": "deflate",
        "tiled": True,
        "nodata": nodata,
    }
    if dtype == "float32":
        profile["predictor"] = 3
    with rasterio.open(path, "w", **profile) as ds:
        ds.write(arr.astype(dtype), 1)


def _extent(path, rp, min_ft=1.0):
    with rasterio.open(path) as ds:
        d = ds.read(1)
        mask = np.isfinite(d) & (d >= min_ft)
        shapes = features.shapes(mask.astype("uint8"), mask=mask, transform=ds.transform)
        geoms = [shapely.geometry.shape(g) for g, _ in shapes]
    g = shapely.union_all([x for x in geoms if x.area > 400]).simplify(3.0)
    return gpd.GeoDataFrame({"EVENT": [f"{rp}yr"], "RETURN_PRD": [rp], "MIN_DEPTH": [min_ft]}, geometry=[g], crs=T.CRS)


def build(folder, log=print):
    sys.path.insert(0, ROOT)
    from freeboard_flood import hecras

    t0 = time.time()
    os.makedirs(os.path.join(folder, "hecras"), exist_ok=True)
    rng = np.random.default_rng(T.SEED)
    streams = T.network(rng)
    ground, _, near = T.terrain(streams, rng)
    basin = T.basin(streams)
    model = {rp: T.flood(ground, near, h) for rp, h in T.EVENTS.items()}
    depth_m = {rp: np.where(w, wse - ground, np.nan) for rp, (w, wse) in model.items()}
    dem = os.path.join(folder, "ground_dem.tif")
    _raster(dem, ground, "float32", -9999.0)
    _raster(os.path.join(folder, "hillshade.tif"), T.hillshade(ground), "uint8")
    log(f"Terrain: {ground.shape[1]} x {ground.shape[0]} cells of {T.CELL:g} m ({time.time() - t0:.0f} s)")

    active, cell_min = PL.mesh(ground, model[500][0])
    mesh = PL.build(active, cell_min, ground)
    quiet = logging.getLogger("synthetic")
    for rp, code in PLANS.items():
        wet, wse = model[rp]
        path = os.path.join(folder, "hecras", f"CedarFork.{code}.hdf")
        PL.write(path, mesh, PL.cell_wse(mesh, wse, wet), f"Cedar Fork {rp}yr", f"{rp}yr")
        out = os.path.join(folder, f"depth_{rp}yr.tif")
        hecras.depth_raster(hecras.read_plan(path), dem, out, "meters", quiet)
    log(f"HEC-RAS: {mesh['n']:,} cells, {len(PLANS)} plans and depth grids ({time.time() - t0:.0f} s)")

    fp_core = P.polygonize(np.nan_to_num(depth_m[10]) > 0.6)
    fp100 = P.polygonize(np.isfinite(depth_m[100]))
    roads, town_cells, _ = P.build_roads(streams, basin, fp_core, fp100, rng)
    blds, facilities, parks = P.buildings(roads, town_cells, basin, depth_m, rng)

    def ground_at(x, y):
        c = int(np.clip(x / T.CELL, 0, ground.shape[1] - 1))
        r = int(np.clip((T.LY - y) / T.CELL, 0, ground.shape[0] - 1))
        return ground[r, c]

    nsi = N.attributes(blds, ground_at, rng)
    foot = N.footprints(blds, nsi)
    bg = N.block_groups(nsi, rng)
    fac = N.facility_layers(facilities, roads, rng)
    log(
        f"Town: {len(roads):,} road segments, {len(nsi):,} buildings, {len(bg)} block groups ({time.time() - t0:.0f} s)"
    )

    zones, profiles = F.zones(ground, near)
    lines = F.wse_lines(streams, zones, profiles)
    hit = zones.sindex.query(nsi.geometry, predicate="within")
    firm = np.full(len(nsi), "X", dtype=object)
    for a, z in zip(*hit):
        sub = zones["ZONE_SUBTY"].iat[z]
        firm[a] = "X500" if sub == F.ZONES[4][1] else zones["FLD_ZONE"].iat[z]
    nsi["firmzone"] = firm

    limits = N.city_limits(town_cells)
    green = shapely.affinity.translate(fp_core, T.X0, T.Y0).intersection(limits.geometry.iat[0])
    parks_rows = [{"NAME": "Cedar Fork Greenbelt", "PARK_TYPE": "Greenbelt", "geometry": green.buffer(25).buffer(-15)}]
    parks_rows += [
        {"NAME": n, "PARK_TYPE": "Neighborhood park", "geometry": shapely.affinity.translate(p, T.X0, T.Y0)}
        for n, p in parks
    ]
    study = gpd.GeoDataFrame(
        {
            "HUC12": ["120902059901"],
            "NAME": ["Cedar Fork Creek"],
            "AREASQKM": [round(basin.area / 1e6, 2)],
            "STATES": ["TX"],
            "HUTYPE": ["S"],
            "NOTE": ["Synthetic watershed for testing FreeBoard"],
        },
        geometry=[shapely.affinity.translate(basin, T.X0, T.Y0)],
        crs=T.CRS,
    )
    area_2d = gpd.GeoDataFrame(
        {"NAME": [PL.AREA], "CELL_SIZE_M": [PL.SIZE], "CELLS": [mesh["n"]]}, geometry=[mesh["perimeter"]], crs=T.CRS
    )
    layers = {
        "study_area": study,
        "city_limits": limits,
        "streams": N.streams_layer(streams),
        "roads": N.roads_layer(roads),
        "buildings": nsi.drop(columns=["units"]),
        "building_footprints": foot,
        "block_groups": bg,
        "hospitals": fac["hospital"],
        "schools": fac["school"],
        "fire_stations": fac["fire"],
        "police_stations": fac["police"],
        "parks": gpd.GeoDataFrame(parks_rows, geometry="geometry", crs=T.CRS),
        "fema_zones": zones,
        "fema_wse_lines": lines,
        "hecras_2d_area": area_2d,
    }
    for rp in T.EVENTS:
        layers[f"flood_{rp}yr"] = _extent(os.path.join(folder, f"depth_{rp}yr.tif"), rp)
    gpkg = os.path.join(folder, GPKG)
    if os.path.exists(gpkg):
        os.remove(gpkg)
    for name, gdf in layers.items():
        gdf.to_file(gpkg, layer=name, driver="GPKG")
    depth_tifs = [f"depth_{rp}yr.tif" for rp in T.EVENTS]
    S.write_all(folder, gpkg, layers, (float(ground.min()), float(ground.max())), depth_tifs)
    with rasterio.open(os.path.join(folder, "depth_100yr.tif")) as ds:
        d100 = np.full(ground.shape, np.nan, "float32")
        win = rasterio.windows.from_bounds(T.X0, T.Y0, T.X0 + T.LX, T.Y0 + T.LY, ds.transform).round_offsets()
        part = ds.read(1, window=win, boundless=True, fill_value=np.nan)
        d100[: part.shape[0], : part.shape[1]] = part[: ground.shape[0], : ground.shape[1]]
    O.draw(os.path.join(folder, "overview.png"), layers, T.hillshade(ground), d100)
    log(f"Wrote {GPKG} ({len(layers)} layers), rasters and plans ({time.time() - t0:.0f} s)")
    return folder


if __name__ == "__main__":
    build(sys.argv[1] if len(sys.argv) > 1 else HERE)
