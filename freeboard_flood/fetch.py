import argparse
import contextlib
import json
import math
import os
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

from .errors import FreeBoardError, Log

SOURCES = {
    "wbd_huc12": "https://hydro.nationalmap.gov/arcgis/rest/services/wbd/MapServer/6",
    "nsi": "https://nsi.sec.usace.army.mil/nsiapi/structures",
    "fema_zones": "https://hazards.fema.gov/arcgis/rest/services/public/NFHL/MapServer/28",
    "fema_xs": "https://hazards.fema.gov/arcgis/rest/services/public/NFHL/MapServer/14",
    "fema_bfe": "https://hazards.fema.gov/arcgis/rest/services/public/NFHL/MapServer/16",
    "block_groups": "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/tigerWMS_Census2020/MapServer/8",
    "roads": [
        "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/Transportation/MapServer/2",
        "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/Transportation/MapServer/6",
        "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/Transportation/MapServer/8",
    ],
    "hospitals": "https://services.arcgis.com/XG15cJAlne2vxtgt/ArcGIS/rest/services/Hospitals_hifld/FeatureServer/0",
    "dem_3dep": "https://elevation.nationalmap.gov/arcgis/rest/services/3DEPElevation/ImageServer",
    "streams": "https://hydro.nationalmap.gov/arcgis/rest/services/nhd/MapServer/6",
    "schools": [
        "https://services1.arcgis.com/Ua5sjt3LWTPigjyD/arcgis/rest/services/Public_School_Locations_Current/FeatureServer/0",
        "https://services1.arcgis.com/Ua5sjt3LWTPigjyD/arcgis/rest/services/Private_School_Locations_Current/FeatureServer/0",
    ],
}

DATASETS = ["buildings", "fema_zones", "block_groups", "roads", "streams", "hospitals", "schools"]
NOT_DRIVABLE = {"S1710", "S1720", "S1820", "S1830"}
ER_HOSPITAL_TYPES = {"GENERAL ACUTE CARE", "CRITICAL ACCESS", "CHILDREN", "MILITARY"}
NSI_FIELDS = [
    "fd_id",
    "occtype",
    "st_damcat",
    "found_type",
    "found_ht",
    "num_story",
    "sqft",
    "val_struct",
    "val_cont",
    "ground_elv",
    "firmzone",
    "pop2pmu65",
    "pop2pmo65",
    "pop2amu65",
    "pop2amo65",
    "cbfips",
]
WGS84 = "EPSG:4326"
_CTX = None


def _ssl_context():
    ctx = ssl.create_default_context()
    for var in ("REQUESTS_CA_BUNDLE", "SSL_CERT_FILE", "CURL_CA_BUNDLE"):
        path = os.environ.get(var)
        if path and os.path.isfile(path):
            with contextlib.suppress(Exception):
                ctx.load_verify_locations(path)
    return ctx


def _get(url, params=None, data=None, timeout=180, retries=8):
    global _CTX
    _CTX = _CTX or _ssl_context()
    full = url + ("?" + urllib.parse.urlencode(params) if params else "")
    body = urllib.parse.urlencode(data).encode() if data else None
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(full, data=body, headers={"User-Agent": "FreeBoard-Flood/0.2"})
            with urllib.request.urlopen(req, timeout=timeout, context=_CTX) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            if isinstance(payload, dict) and "error" in payload:
                raise FreeBoardError(f"{url} answered with an error: {payload['error'].get('message')}")
            return payload
        except FreeBoardError:
            raise
        except Exception as exc:
            last = exc
            time.sleep(min(60, 3 * 2**attempt))
    raise FreeBoardError(
        f"Couldn't download from {url.split('?')[0]} ({last}). The server may be busy or the connection may have "
        "dropped. Run the tool again with the same output file: it keeps the layers already downloaded and "
        "continues from there."
    )


def _arcgis(url, bbox, where="1=1", fields="*", log=None, label="", batch=500):
    geom = {"xmin": bbox[0], "ymin": bbox[1], "xmax": bbox[2], "ymax": bbox[3], "spatialReference": {"wkid": 4326}}
    common = {
        "geometry": json.dumps(geom),
        "geometryType": "esriGeometryEnvelope",
        "inSR": 4326,
        "spatialRel": "esriSpatialRelIntersects",
        "where": where,
    }
    ids = _get(url + "/query", data={**common, "returnIdsOnly": "true", "f": "json"}).get("objectIds") or []
    if log:
        log.info(f"  {label}: {len(ids):,} features")
    frames = []
    for i in range(0, len(ids), batch):
        chunk = ids[i : i + batch]
        fc = _get(
            url + "/query",
            data={
                "objectIds": ",".join(map(str, chunk)),
                "outFields": fields,
                "outSR": 4326,
                "returnGeometry": "true",
                "f": "geojson",
            },
        )
        if fc.get("features"):
            frames.append(gpd.GeoDataFrame.from_features(fc["features"], crs=WGS84))
        if log and len(ids) > 5 * batch and ((i // batch) % 10 == 9):
            log.info(f"    {min(i + batch, len(ids)):,} of {len(ids):,}")
    if not frames:
        return gpd.GeoDataFrame(geometry=[], crs=WGS84)
    return gpd.GeoDataFrame(pd.concat(frames, ignore_index=True), crs=WGS84)


def watershed(huc12, log=None):
    codes = [c.strip() for c in (huc12.split(",") if isinstance(huc12, str) else huc12) if c.strip()]
    bad = [c for c in codes if not (c.isdigit() and len(c) == 12)]
    if bad:
        raise FreeBoardError(f"HUC-12 codes are 12 digits; check {', '.join(bad)}.")
    where = "huc12 IN (" + ",".join(f"'{c}'" for c in codes) + ")"
    fc = _get(
        SOURCES["wbd_huc12"] + "/query",
        data={
            "where": where,
            "outFields": "huc12,name,areaacres,states",
            "outSR": 4326,
            "returnGeometry": "true",
            "f": "geojson",
        },
    )
    if not fc.get("features"):
        raise FreeBoardError(
            f"No HUC-12 found for {', '.join(codes)}. Look codes up at https://apps.nationalmap.gov/viewer/ "
            "(Watershed Boundary Dataset)."
        )
    gdf = gpd.GeoDataFrame.from_features(fc["features"], crs=WGS84)
    missing = set(codes) - set(gdf["huc12"])
    if missing:
        raise FreeBoardError(f"No HUC-12 found for {', '.join(sorted(missing))}.")
    names = ", ".join(f"{r.name} ({r.huc12})" for r in gdf.itertuples())
    if log:
        log.info(f"Study area: {names}, {gdf['areaacres'].sum():,.0f} acres")
    return gpd.GeoDataFrame(
        {"NAME": [names], "HUC12": [",".join(codes)]}, geometry=[shapely.union_all(gdf.geometry.values)], crs=WGS84
    )


def _nsi(area, log, tile=0.04):
    x0, y0, x1, y1 = area.bounds
    shapely.prepare(area)
    frames, seen = [], set()
    tiles = [(x, y) for x in _steps(x0, x1, tile) for y in _steps(y0, y1, tile)]
    tiles = [(x, y) for x, y in tiles if area.intersects(shapely.box(x, y, x + tile, y + tile))]
    for n, (x, y) in enumerate(tiles, 1):
        ring = [(x, y), (x + tile, y), (x + tile, y + tile), (x, y + tile), (x, y)]
        fc = _get(SOURCES["nsi"], {"bbox": ",".join(f"{a:.6f},{b:.6f}" for a, b in ring)}, timeout=300)
        feats = [f for f in fc.get("features") or [] if f["properties"].get("fd_id") not in seen]
        seen.update(f["properties"].get("fd_id") for f in feats)
        if feats:
            frames.append(gpd.GeoDataFrame.from_features(feats, crs=WGS84))
        if log and (n % 10 == 0 or n == len(tiles)):
            log.info(f"  buildings: {n}/{len(tiles)} tiles, {len(seen):,} structures so far")
    if not frames:
        return gpd.GeoDataFrame(geometry=[], crs=WGS84)
    gdf = gpd.GeoDataFrame(pd.concat(frames, ignore_index=True), crs=WGS84)
    gdf = gdf[shapely.contains(area, gdf.geometry.values)]
    keep = [c for c in NSI_FIELDS if c in gdf.columns]
    return gdf[keep + ["geometry"]].reset_index(drop=True)


def dem_3dep(bounds, crs, cell, out_path, log=None, pad_cells=20, max_px=2000):
    import rasterio
    from pyproj import CRS as _CRS
    from rasterio.transform import from_origin

    crs = _CRS.from_user_input(crs)
    epsg = crs.to_epsg(min_confidence=20)
    if epsg is None:
        raise FreeBoardError(
            "The model's coordinate system has no EPSG code, so 3DEP can't be requested in it. "
            "Give the model's terrain raster instead."
        )
    x0, y0, x1, y1 = bounds
    x0, y0 = x0 - pad_cells * cell, y0 - pad_cells * cell
    x1, y1 = x1 + pad_cells * cell, y1 + pad_cells * cell
    w, h = int(math.ceil((x1 - x0) / cell)), int(math.ceil((y1 - y0) / cell))
    if log:
        unit = "ft" if "foot" in crs.axis_info[0].unit_name.lower() else "m"
        log.info(f"  Ground: USGS 3DEP, {w:,} x {h:,} cells of {cell:g} {unit}")
    global _CTX
    _CTX = _CTX or _ssl_context()
    out = np.full((h, w), np.nan, dtype="float32")
    for r0 in range(0, h, max_px):
        for c0 in range(0, w, max_px):
            th, tw = min(max_px, h - r0), min(max_px, w - c0)
            bx0, by1 = x0 + c0 * cell, y1 - r0 * cell
            bbox = (bx0, by1 - th * cell, bx0 + tw * cell, by1)
            params = {
                "bbox": ",".join(f"{v:.3f}" for v in bbox),
                "bboxSR": epsg,
                "imageSR": epsg,
                "size": f"{tw},{th}",
                "format": "tiff",
                "pixelType": "F32",
                "noData": -9999,
                "interpolation": "RSP_BilinearInterpolation",
                "f": "image",
            }
            url = SOURCES["dem_3dep"] + "/exportImage?" + urllib.parse.urlencode(params)
            for attempt in range(6):
                try:
                    with urllib.request.urlopen(
                        urllib.request.Request(url, headers={"User-Agent": "FreeBoard-Flood/0.2"}),
                        timeout=600,
                        context=_CTX,
                    ) as resp:
                        data = resp.read()
                    with rasterio.MemoryFile(data) as mf, mf.open() as ds:
                        tile = ds.read(1).astype("float32")
                    break
                except Exception as exc:
                    if attempt == 5:
                        raise FreeBoardError(
                            f"Couldn't download USGS 3DEP elevation ({exc}). "
                            "Try again, or give the model's terrain raster."
                        ) from exc
                    time.sleep(min(60, 3 * 2**attempt))
            tile[tile <= -9998] = np.nan
            out[r0 : r0 + th, c0 : c0 + tw] = tile[:th, :tw]
            if log and (w * h) > 4 * max_px * max_px:
                log.info(
                    f"    elevation tile {r0 // max_px * ((w - 1) // max_px + 1) + c0 // max_px + 1} of "
                    f"{((h - 1) // max_px + 1) * ((w - 1) // max_px + 1)}"
                )
    with rasterio.open(
        out_path,
        "w",
        driver="GTiff",
        width=w,
        height=h,
        count=1,
        dtype="float32",
        crs=crs.to_wkt(),
        transform=from_origin(x0, y1, cell, cell),
        nodata=np.nan,
        compress="deflate",
        predictor=3,
        tiled=True,
    ) as ds:
        ds.write(out, 1)
    return out_path


def _steps(a, b, step):
    n = max(1, math.ceil((b - a) / step))
    return [a + i * step for i in range(n)]


def _clip(gdf, region):
    if gdf.empty:
        return gdf
    gdf = gdf[shapely.intersects(region, gdf.geometry.values)].copy()
    gdf["geometry"] = shapely.intersection(gdf.geometry.values, region)
    return gdf[~gdf.geometry.is_empty]


def fetch(out_gpkg, study_area=None, huc12=None, datasets=None, buffer_mi=3.0, overwrite=False, resume=True, emit=None):
    from .data import parse_source, read_vector
    from .outputs import check_output
    from .prepare import utm_crs_for
    from .projdata import ensure_proj

    log = Log(emit)
    ensure_proj(log)
    datasets = list(datasets or DATASETS)
    unknown = set(datasets) - set(DATASETS)
    if unknown:
        raise FreeBoardError(f"Unknown dataset(s): {', '.join(sorted(unknown))}. Choose from {', '.join(DATASETS)}.")
    done = {}
    if resume and os.path.exists(out_gpkg) and not overwrite:
        import pyogrio

        if "study_area" not in [row[0] for row in pyogrio.list_layers(out_gpkg)]:
            raise FreeBoardError(
                f"{os.path.basename(out_gpkg)} already exists and isn't an earlier download of this tool. "
                "Choose a new output file, or delete that one first."
            )
        done = {
            name: count
            for name, _, *rest in pyogrio.list_layers(out_gpkg)
            for count in [pyogrio.read_info(out_gpkg, layer=name)["features"]]
        }
        log.info("Resuming: already have " + ", ".join(done))
    else:
        check_output(out_gpkg, overwrite)
    counts = dict(done)

    def save(name, gdf):
        if len(gdf) == 0:
            log.warning(f"No {name.replace('_', ' ')} found for this area; the layer was left out.")
            return
        gdf = gdf.loc[:, ~gdf.columns.duplicated()]
        gdf.to_file(out_gpkg, layer=name, driver="GPKG", engine="pyogrio")
        counts[name] = len(gdf)

    def need(name):
        return name in datasets and name not in done

    if study_area is not None:
        gdf = study_area if isinstance(study_area, gpd.GeoDataFrame) else read_vector(parse_source(study_area))
        area_gdf = gpd.GeoDataFrame(
            {"NAME": ["Study area"]}, geometry=[shapely.union_all(gdf.to_crs(WGS84).geometry.values)], crs=WGS84
        )
    elif huc12:
        area_gdf = watershed(huc12, log)
    elif "study_area" not in done:
        raise FreeBoardError("Give a study area layer or one or more HUC-12 codes.")
    if "study_area" in done:
        saved = read_vector(parse_source({"path": out_gpkg, "layer": "study_area"})).to_crs(WGS84)
        if study_area is not None or huc12:
            new = shapely.make_valid(shapely.union_all(area_gdf.geometry.values))
            old = shapely.make_valid(shapely.union_all(saved.geometry.values))
            if shapely.area(shapely.symmetric_difference(new, old)) > 0.01 * max(shapely.area(old), 1e-12):
                raise FreeBoardError(
                    f"{os.path.basename(out_gpkg)} holds an earlier download for a different study area. "
                    "Choose a new output file, or delete that one first."
                )
        area_gdf = saved
    area = shapely.make_valid(area_gdf.geometry.iloc[0])
    utm = utm_crs_for(area, WGS84)
    buffered = gpd.GeoSeries([area], crs=WGS84).to_crs(utm).buffer(buffer_mi * 1609.344).to_crs(WGS84).iloc[0]
    if "study_area" not in done:
        save("study_area", area_gdf)

    if need("buildings"):
        log.info("Buildings (USACE National Structure Inventory)")
        save("buildings", _nsi(area, log))

    if need("block_groups"):
        log.info("Block groups (2020 Census)")
        bg = _arcgis(
            SOURCES["block_groups"],
            area.bounds,
            fields="GEOID,NAME,POP100,HU100,AREALAND,AREAWATER",
            log=log,
            label="block groups",
        )
        save("block_groups", bg[shapely.intersects(area, bg.geometry.values)].reset_index(drop=True) if len(bg) else bg)

    bg_geoms = []
    if "block_groups" in counts:
        bg_geoms = list(
            read_vector(parse_source({"path": out_gpkg, "layer": "block_groups"})).to_crs(WGS84).geometry.values
        )
    frame = shapely.box(*shapely.total_bounds([buffered] + bg_geoms))
    if need("fema_zones"):
        log.info("Flood zones (FEMA National Flood Hazard Layer)")
        z = _arcgis(
            SOURCES["fema_zones"],
            frame.bounds,
            where="SFHA_TF='T' OR ZONE_SUBTY LIKE '0.2 PCT%'",
            fields="FLD_ZONE,ZONE_SUBTY,SFHA_TF,STATIC_BFE,DEPTH,V_DATUM,LEN_UNIT,DFIRM_ID",
            log=log,
            label="flood zone polygons",
            batch=100,
        )
        z = _clip(z, frame).reset_index(drop=True)
        if len(z) == 0:
            log.warning("FEMA has no mapped 1% or 0.2% flood zones here; this area may not have a digital flood map.")
        save("fema_zones", z)

    if "fema_zones" in datasets and "fema_wse_lines" not in done:
        log.info("Flood elevations (FEMA cross-sections and BFE lines)")
        xs = _arcgis(
            SOURCES["fema_xs"],
            frame.bounds,
            where="WSEL_REG > -8000",
            fields="WSEL_REG,LEN_UNIT,V_DATUM,WTR_NM",
            log=log,
            label="cross-sections",
            batch=250,
        )
        bfe = _arcgis(
            SOURCES["fema_bfe"],
            frame.bounds,
            where="ELEV > -8000",
            fields="ELEV,LEN_UNIT,V_DATUM",
            log=log,
            label="BFE lines",
            batch=250,
        )
        parts = []
        for g, fld, kind in ((xs, "WSEL_REG", "cross-section"), (bfe, "ELEV", "BFE line")):
            if len(g):
                wse = pd.to_numeric(g[fld], errors="coerce")
                metres = (
                    g.get("LEN_UNIT", pd.Series("", index=g.index))
                    .fillna("")
                    .astype(str)
                    .str.upper()
                    .str.startswith("MET")
                )
                parts.append(
                    gpd.GeoDataFrame(
                        {"WSE_FT": wse.where(~metres, wse * 3.28084), "KIND": kind, "V_DATUM": g.get("V_DATUM")},
                        geometry=g.geometry.values,
                        crs=WGS84,
                    )
                )
        save(
            "fema_wse_lines",
            gpd.GeoDataFrame(pd.concat(parts, ignore_index=True), crs=WGS84)
            if parts
            else gpd.GeoDataFrame(geometry=[], crs=WGS84),
        )

    if need("roads"):
        log.info("Roads (Census TIGER/Line)")
        parts = [
            _arcgis(u, buffered.bounds, fields="NAME,MTFCC", log=log, label=lab)
            for u, lab in zip(SOURCES["roads"], ("primary roads", "secondary roads", "local roads"))
        ]
        roads = (
            gpd.GeoDataFrame(pd.concat([p for p in parts if len(p)], ignore_index=True), crs=WGS84)
            if any(len(p) for p in parts)
            else parts[0]
        )
        if len(roads):
            roads = roads[~roads["MTFCC"].isin(NOT_DRIVABLE)]
        save("roads", _clip(roads, buffered).reset_index(drop=True))

    if need("streams"):
        log.info("Streams (USGS National Hydrography Dataset)")
        st = _arcgis(
            SOURCES["streams"],
            buffered.bounds,
            where="ftype IN (460, 558, 336)",
            fields="gnis_name,ftype,fcode,reachcode",
            log=log,
            label="stream lines",
            batch=1000,
        )
        save("streams", _clip(st, buffered).reset_index(drop=True) if len(st) else st)

    if need("hospitals"):
        log.info("Hospitals (HIFLD)")
        h = _arcgis(
            SOURCES["hospitals"],
            buffered.bounds,
            where="STATUS='OPEN'",
            fields="NAME,ADDRESS,CITY,STATE,TYPE,BEDS,TRAUMA,STATUS",
            log=log,
            label="open hospitals",
        )
        if len(h):
            h = h[h["TYPE"].str.upper().isin(ER_HOSPITAL_TYPES) & shapely.within(h.geometry.values, buffered)]
        save("hospitals", h.reset_index(drop=True))

    if need("schools"):
        log.info("Schools (NCES)")
        parts = []
        for url, kind in zip(SOURCES["schools"], ("Public", "Private")):
            s = _arcgis(url, area.bounds, fields="NAME,STREET,CITY,STATE", log=log, label=f"{kind.lower()} schools")
            if len(s):
                s["SCHOOL_TYPE"] = kind
                parts.append(s)
        s = (
            gpd.GeoDataFrame(pd.concat(parts, ignore_index=True), crs=WGS84)
            if parts
            else gpd.GeoDataFrame(geometry=[], crs=WGS84)
        )
        save("schools", s[shapely.within(s.geometry.values, area)].reset_index(drop=True) if len(s) else s)

    log.info("Wrote " + ", ".join(f"{k} ({v:,})" for k, v in counts.items()) + f" to {out_gpkg}")
    return counts


def main(argv=None):
    p = argparse.ArgumentParser(
        prog="python -m freeboard_flood.fetch", description="Download national data for FreeBoard."
    )
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--huc12", help="one or more HUC-12 codes, comma separated")
    g.add_argument("--area", help="study area polygon layer (path, or path|layername=x)")
    p.add_argument("--out", required=True, help="output GeoPackage")
    p.add_argument("--datasets", default=",".join(DATASETS), help="comma separated subset of: " + ", ".join(DATASETS))
    p.add_argument("--buffer-mi", type=float, default=3.0, help="how far past the boundary to get roads and hospitals")
    p.add_argument("--overwrite", action="store_true", help="start over instead of resuming an earlier download")
    a = p.parse_args(argv)
    try:
        fetch(
            a.out,
            study_area=a.area,
            huc12=a.huc12,
            datasets=a.datasets.split(","),
            buffer_mi=a.buffer_mi,
            overwrite=a.overwrite,
            emit=lambda level, text: print(("WARNING: " if level == "warning" else "") + text),
        )
    except FreeBoardError as exc:
        print("ERROR:", exc)
        sys.exit(1)


if __name__ == "__main__":
    main()
