import importlib.util
import math
from dataclasses import dataclass

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
import rasterio.features
import rasterio.transform
import rasterio.windows
import shapely

from .data import Source, parse_source, read_vector
from .errors import FreeBoardError

FT_PER_M = 3.28084
FEMA_100 = "fema100"
FEMA_500 = "fema500"
ZONE_FIELDS = ["FLD_ZONE", "ZONE_SUBTY", "SFHA_TF", "STATIC_BFE", "DEPTH", "V_DATUM"]


@dataclass
class FloodEvent:
    name: str
    return_period: float
    source: Source
    rank: int = 0
    kind: str = ""
    edge_depth: bool = False

    @property
    def has_depth(self):
        return self.kind in ("raster", "fema100") or self.edge_depth

    @property
    def annual_chance(self):
        return 1.0 / self.return_period


def parse_events(cfg_flood, base_dir):
    if cfg_flood.get("fema_zones"):
        if cfg_flood.get("events"):
            raise FreeBoardError("Use either flood events or FEMA flood zones, not both.")
        src = parse_source(cfg_flood["fema_zones"], base_dir)
        if src.is_raster:
            raise FreeBoardError(
                "FEMA flood zones must be a polygon layer (S_FLD_HAZ_AR in a FEMA flood map download)."
            )
        return [FloodEvent("100yr", 100.0, src, 1, FEMA_100), FloodEvent("500yr", 500.0, src, 2, FEMA_500)]
    specs = cfg_flood.get("events") or []
    if not specs:
        raise FreeBoardError("Add at least one flood event.")
    events = []
    for i, e in enumerate(specs, 1):
        name = str(e.get("name") or "").strip()
        if not name:
            raise FreeBoardError(f"Flood event {i} has no name.")
        try:
            rp = float(e.get("return_period"))
        except (TypeError, ValueError):
            raise FreeBoardError(f"Flood event '{name}' needs a numeric return period, such as 100.") from None
        if not math.isfinite(rp) or rp <= 1:
            raise FreeBoardError(
                f"Flood event '{name}' has a return period of {rp:g}. Use years greater than 1 (100 means a 1% annual "
                "chance)."
            )
        src = parse_source(e.get("source"), base_dir)
        events.append(FloodEvent(name, rp, src, kind="raster" if src.is_raster else "polygons"))
    names = [e.name for e in events]
    if len(set(names)) != len(names):
        raise FreeBoardError("Two flood events share a name. Give each event its own name.")
    rps = [e.return_period for e in events]
    if len(set(rps)) != len(rps):
        raise FreeBoardError("Two flood events share a return period. Each event needs its own.")
    events.sort(key=lambda e: e.return_period)
    for k, e in enumerate(events, 1):
        e.rank = k
    return events


def _polygonal(geom):
    if geom.geom_type in ("Polygon", "MultiPolygon"):
        return geom
    parts = [p for p in shapely.get_parts(geom) if p.geom_type in ("Polygon", "MultiPolygon")]
    if not parts:
        return shapely.Polygon()
    return shapely.union_all(parts)


def _extent_from_raster(src, frame, crs, min_depth_ft, depth_units, log):
    with rasterio.open(src.path) as ds:
        if ds.crs is None:
            raise FreeBoardError(f"{src.label} has no coordinate system.")
        bounds = gpd.GeoSeries([frame], crs=crs).to_crs(ds.crs).total_bounds
        x0, y0, x1, y1 = bounds
        if x1 <= ds.bounds.left or x0 >= ds.bounds.right or y1 <= ds.bounds.bottom or y0 >= ds.bounds.top:
            raise FreeBoardError(
                f"{src.label} doesn't overlap the study area. Check that you chose the right flood file and study "
                "area, and that both have the right coordinate system."
            )
        win = rasterio.windows.from_bounds(*bounds, transform=ds.transform)
        win = win.round_offsets().round_lengths().intersection(rasterio.windows.Window(0, 0, ds.width, ds.height))
        band = ds.read(1, window=win, masked=True)
        transform = ds.window_transform(win)
        rcrs = ds.crs
    depth = np.ma.filled(band.astype("float64"), np.nan)
    finite = depth[np.isfinite(depth)]
    if finite.size:
        top = float(np.nanmax(finite))
        units_ft = top * (FT_PER_M if depth_units == "meters" else 1.0)
        if units_ft > 150:
            log.warning(
                f"{src.label}: maximum depth is {top:,.1f} {depth_units}. Check that the depth units are right and "
                "that this is a depth raster, not water-surface elevation."
            )
    threshold = min_depth_ft / FT_PER_M if depth_units == "meters" else min_depth_ft
    wet = np.isfinite(depth) & (depth >= threshold)
    if not wet.any():
        log.warning(f"{src.label}: no cells reach the minimum depth of {min_depth_ft:g} ft near the study area.")
        return gpd.GeoDataFrame(geometry=[], crs=crs)
    geoms = [
        shapely.geometry.shape(g)
        for g, v in rasterio.features.shapes(wet.astype("uint8"), mask=wet, transform=transform)
        if v == 1
    ]
    return gpd.GeoDataFrame(geometry=geoms, crs=rcrs).to_crs(crs)


def _fema_zones(src, frame, crs, log):
    from .data import layer_crs

    src_crs = layer_crs(src)
    bbox = tuple(gpd.GeoSeries([frame], crs=crs).to_crs(src_crs).total_bounds) if src_crs else None
    gdf = read_vector(src, bbox=bbox)
    cols = {c.upper(): c for c in gdf.columns}
    if "FLD_ZONE" not in cols:
        raise FreeBoardError(
            f"{src.label} has no FLD_ZONE field. Use the flood hazard zones layer (S_FLD_HAZ_AR) from a FEMA flood map."
        )
    gdf = gdf.rename(columns={cols[c]: c for c in ZONE_FIELDS if c in cols})
    for c in ZONE_FIELDS:
        if c not in gdf:
            gdf[c] = None
    zone = gdf["FLD_ZONE"].fillna("").astype(str).str.upper().str.strip()
    sfha = gdf["SFHA_TF"].fillna("").astype(str).str.upper().str.startswith("T")
    one_pct = sfha | (zone.str.match(r"^(A|V)") & (zone != "AREA NOT INCLUDED"))
    two_tenths = gdf["ZONE_SUBTY"].fillna("").astype(str).str.upper().str.startswith("0.2 PCT")
    gdf = gdf[one_pct | two_tenths].copy()
    gdf["FB_ZONE_PCT"] = np.where(one_pct[gdf.index], 1.0, 0.2)
    bfe = pd.to_numeric(gdf["STATIC_BFE"], errors="coerce")
    gdf["STATIC_BFE"] = bfe.where(bfe > -9000)
    dep = pd.to_numeric(gdf["DEPTH"], errors="coerce")
    gdf["DEPTH"] = dep.where(dep > -9000)
    ngvd = gdf["V_DATUM"].fillna("").astype(str).str.upper().str.contains("NGVD")
    if (ngvd & gdf["STATIC_BFE"].notna()).any():
        log.warning(
            f"{src.label}: some base flood elevations are in NGVD 29, not NAVD 88. Depths there can be off by a foot "
            "or two."
        )
    return gdf.to_crs(crs)[["FLD_ZONE", "ZONE_SUBTY", "FB_ZONE_PCT", "STATIC_BFE", "DEPTH", "geometry"]]


def load_extents(events, area, frame, crs, cfg_flood, log, stats_frame=None):
    stats_frame = stats_frame if stats_frame is not None else frame
    min_depth_ft = float(cfg_flood.get("min_depth_ft", 1.0))
    depth_units = str(cfg_flood.get("depth_units", "feet")).lower()
    if depth_units not in ("feet", "meters"):
        raise FreeBoardError("Depth units must be 'feet' or 'meters'.")
    out, stats = {}, {}
    shapely.prepare(frame)
    zones = None
    for ev in events:
        if ev.kind in (FEMA_100, FEMA_500):
            if zones is None:
                zones = _fema_zones(ev.source, frame, crs, log)
            gdf = zones[zones["FB_ZONE_PCT"] == 1.0] if ev.kind == FEMA_100 else zones
            how = "FEMA 1% annual-chance zones" if ev.kind == FEMA_100 else "FEMA 1% and 0.2% annual-chance zones"
        elif ev.source.is_raster:
            gdf = _extent_from_raster(ev.source, frame, crs, min_depth_ft, depth_units, log)
            how = f"depth >= {min_depth_ft:g} ft"
        else:
            from .data import layer_crs

            src_crs = layer_crs(ev.source)
            bbox = tuple(gpd.GeoSeries([frame], crs=crs).to_crs(src_crs).total_bounds) if src_crs else None
            gdf = read_vector(ev.source, bbox=bbox).to_crs(crs)
            if not gdf.geom_type.isin(["Polygon", "MultiPolygon"]).all():
                raise FreeBoardError(f"Flood extent {ev.source.label} must contain polygons.")
            if gdf.empty:
                log.warning(f"Flood extent {ev.source.label} has no polygons in or near the study area.")
            how = "extent polygons"
        keep = [c for c in ("FLD_ZONE", "STATIC_BFE", "DEPTH") if c in gdf.columns]
        if len(gdf):
            gdf = gdf[shapely.intersects(frame, gdf.geometry.values)]
            geoms = np.array([_polygonal(g) for g in shapely.make_valid(gdf.geometry.values)], dtype=object)
            ok = ~shapely.is_empty(geoms)
            attrs = gdf.loc[ok, keep].reset_index(drop=True)
            parts, index = shapely.get_parts(geoms[ok], return_index=True)
            gdf = gpd.GeoDataFrame(attrs.iloc[index].reset_index(drop=True), geometry=list(parts), crs=crs)
        else:
            gdf = gpd.GeoDataFrame({c: [] for c in keep}, geometry=[], crs=crs)
        gdf = _subdivide(gdf, crs)
        gdf["EVENT"] = ev.name
        gdf["RANK"] = ev.rank
        gdf.attrs["disjoint"] = ev.kind == "raster"
        out[ev.name] = gdf
        from .exposure import flooded_area
        from .prepare import to_acres

        in_area = to_acres(flooded_area(area, gdf), crs)
        total = to_acres(flooded_area(stats_frame, gdf), crs)
        stats[ev.name] = {"acres_in_area": in_area, "acres_total": total}
        log.info(
            f"Flood event {ev.name} (1-in-{ev.return_period:g} yr, {how}): {in_area:,.0f} acres in the study area, "
            f"{total:,.0f} acres in the flood input."
        )
    sizes = [stats[e.name]["acres_in_area"] for e in events]
    if not any(stats[e.name]["acres_total"] for e in events):
        raise FreeBoardError(
            "None of the flood layers have any flooding in or near the study area, so every count would be zero. "
            "Check that they cover the study area and aren't empty or filtered."
        )
    for a, b, ea, eb in zip(sizes, sizes[1:], events, events[1:]):
        if b < a * 0.98:
            log.warning(
                f"The {eb.name} flood ({b:,.0f} ac) is smaller than the more frequent {ea.name} flood ({a:,.0f} ac). "
                "Check the event order and return periods."
            )
    return out, stats


def depth_at_points(ev, extent, points, cfg_flood, ground_ft=None, wse_ft=None, edge_ft=None):
    n = len(points)
    out = np.full(n, np.nan)
    if n == 0 or not ev.has_depth:
        return out
    if ev.kind == "raster":
        units = str(cfg_flood.get("depth_units", "feet")).lower()
        with rasterio.open(ev.source.path) as ds:
            pts = points.to_crs(ds.crs) if points.crs != ds.crs else points
            xs, ys = pts.geometry.x.to_numpy(), pts.geometry.y.to_numpy()
            rows, cols = rasterio.transform.rowcol(ds.transform, xs, ys)
            rows, cols = np.asarray(rows), np.asarray(cols)
            inside = (rows >= 0) & (rows < ds.height) & (cols >= 0) & (cols < ds.width)
            if inside.any():
                r0, r1 = rows[inside].min(), rows[inside].max() + 1
                c0, c1 = cols[inside].min(), cols[inside].max() + 1
                band = ds.read(1, window=rasterio.windows.Window(c0, r0, c1 - c0, r1 - r0), masked=True)
                vals = np.ma.filled(band.astype("float64"), np.nan)[rows[inside] - r0, cols[inside] - c0]
                out[inside] = vals
        if units == "meters":
            out = out * FT_PER_M
        out[~(out >= max(float(cfg_flood.get("min_depth_ft", 1.0)), 1e-6))] = np.nan
        return out
    if len(extent) == 0:
        return out
    tree = shapely.STRtree(extent.geometry.values)
    p_idx, z_idx = tree.query(points.geometry.values, predicate="intersects")
    if len(p_idx) == 0:
        return out
    bfe = extent["STATIC_BFE"].to_numpy(dtype="float64")[z_idx]
    zdep = extent["DEPTH"].to_numpy(dtype="float64")[z_idx]
    ground = np.asarray(ground_ft, dtype="float64")[p_idx] if ground_ft is not None else np.full(len(p_idx), np.nan)
    wse = np.asarray(wse_ft, dtype="float64")[p_idx] if wse_ft is not None else np.full(len(p_idx), np.nan)
    edge = np.asarray(edge_ft, dtype="float64")[p_idx] if edge_ft is not None else np.full(len(p_idx), np.nan)
    if ev.kind == FEMA_500:
        d = edge - ground
    else:
        surface = np.where(np.isfinite(bfe), bfe, wse)
        d = np.where(np.isfinite(surface), surface - ground, zdep)
        d = np.where(np.isfinite(d), d, edge - ground)
    order = np.lexsort((-np.nan_to_num(d, nan=-1e9), p_idx))
    p_sorted, d_sorted = p_idx[order], d[order]
    first = np.r_[True, p_sorted[1:] != p_sorted[:-1]]
    out[p_sorted[first]] = d_sorted[first]
    out[~(out > 0)] = np.nan
    return out


def ground_from_raster(path, points, units="feet"):
    with rasterio.open(path) as ds:
        if ds.crs is None:
            raise FreeBoardError(f"{path} has no coordinate system.")
        pts = points.to_crs(ds.crs)
        vals = np.array([v[0] for v in ds.sample(zip(pts.geometry.x, pts.geometry.y), masked=True)], dtype="float64")
        nodata = ds.nodata
    if nodata is not None:
        vals[vals == nodata] = np.nan
    return vals * (FT_PER_M if units == "meters" else 1.0)


def _subdivide(gdf, crs, max_vertices=256, cell_m=500.0):
    from .prepare import metres_per_unit

    if len(gdf) == 0:
        return gdf
    geoms = gdf.geometry.values
    big = shapely.get_num_coordinates(geoms) > max_vertices
    if not big.any():
        return gdf
    cell = cell_m / metres_per_unit(crs)
    small = gdf[~big]
    pieces, owners = [], []
    for i in np.flatnonzero(big):
        g = geoms[i]
        x0, y0, x1, y1 = g.bounds
        xs, ys = np.arange(x0, x1, cell), np.arange(y0, y1, cell)
        gx, gy = np.meshgrid(xs, ys)
        tiles = shapely.box(gx.ravel(), gy.ravel(), gx.ravel() + cell, gy.ravel() + cell)
        shapely.prepare(g)
        tiles = tiles[shapely.intersects(g, tiles)]
        cut = shapely.intersection(tiles, g)
        cut = shapely.get_parts(cut[~shapely.is_empty(cut)])
        cut = cut[np.isin(shapely.get_type_id(cut), (3, 6))]
        pieces.append(cut)
        owners.append(np.full(len(cut), i))
    owners = np.concatenate(owners)
    parts = gpd.GeoDataFrame(
        gdf.drop(columns=gdf.geometry.name).iloc[owners].reset_index(drop=True),
        geometry=list(np.concatenate(pieces)),
        crs=crs,
    )
    return gpd.GeoDataFrame(pd.concat([small, parts], ignore_index=True), geometry=gdf.geometry.name, crs=crs)


def load_wse_lines(specs, frame, crs, base_dir, log):
    from .femaprofiles import read_profiles

    out = read_profiles(specs, frame, crs, base_dir).get(100)
    if out is None:
        raise FreeBoardError(
            "The FEMA water surface lines have no 1% elevations (WSEL_REG on cross-sections, ELEV on BFE lines, "
            "or a 1 Percent Chance profile)."
        )
    log.info(f"  FEMA water surface: {len(out):,} cross-sections and BFE lines")
    return out


def _components(n, a, b):
    try:
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import connected_components

        return connected_components(coo_matrix((np.ones(len(a)), (a, b)), shape=(n, n)), directed=False)[1]
    except ImportError:
        parent = np.arange(n)

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for x, y in zip(a, b):
            rx, ry = find(x), find(y)
            if rx != ry:
                parent[rx] = ry
        return np.array([find(i) for i in range(n)])


def _surface(xy, z, pts):
    from scipy.interpolate import LinearNDInterpolator
    from scipy.spatial import QhullError

    try:
        return LinearNDInterpolator(xy, z)(pts)
    except (QhullError, ValueError):
        return np.full(len(pts), np.nan)


def interpolate_wse(points, zones, lines, max_dist_ft=3000.0, spacing_ft=30.0):
    from .prepare import metres_per_unit

    n = len(points)
    out = np.full(n, np.nan)
    if n == 0 or len(lines) == 0 or len(zones) == 0:
        return out
    if importlib.util.find_spec("scipy") is None:
        return _two_nearest(points, zones, lines, max_dist_ft)
    zgeoms = shapely.make_valid(zones.geometry.values)
    ztree = shapely.STRtree(zgeoms)
    za, zb = ztree.query(zgeoms, predicate="intersects")
    comp = _components(len(zgeoms), za, zb)
    p_i, p_z = ztree.query(points.geometry.values, predicate="intersects")
    if len(p_i) == 0:
        return out
    first = np.unique(p_i, return_index=True)[1]
    pt_blob = np.full(n, -1)
    pt_blob[p_i[first]] = comp[p_z[first]]
    l_i, l_z = ztree.query(lines.geometry.values, predicate="intersects")
    l_blob = comp[l_z]
    unit = metres_per_unit(points.crs)
    reach = max_dist_ft * 0.3048 / unit
    step = spacing_ft * 0.3048 / unit
    wse = lines["WSE_FT"].to_numpy("float64")
    pxy = shapely.get_coordinates(points.geometry.values)
    for blob in np.unique(pt_blob[pt_blob >= 0]):
        lids = np.unique(l_i[l_blob == blob])
        if len(lids) == 0:
            continue
        pid = np.flatnonzero(pt_blob == blob)
        geoms = lines.geometry.values[lids]
        tree = shapely.STRtree(geoms)
        q_p, q_l = tree.query_nearest(points.geometry.values[pid], max_distance=reach, all_matches=False)
        near = np.full(len(pid), np.nan)
        near[q_p] = wse[lids][q_l]
        xy, owner = shapely.get_coordinates(shapely.segmentize(geoms, step), return_index=True)
        tin = _surface(xy, wse[lids][owner], pxy[pid]) if len(lids) > 1 else np.full(len(pid), np.nan)
        out[pid] = np.where(np.isfinite(near), np.where(np.isfinite(tin), tin, near), np.nan)
    return out


def _two_nearest(points, zones, lines, max_dist_ft):
    from .prepare import metres_per_unit

    n = len(points)
    out = np.full(n, np.nan)
    if n == 0 or len(lines) == 0 or len(zones) == 0:
        return out
    zgeoms = shapely.make_valid(zones.geometry.values)
    ztree = shapely.STRtree(zgeoms)
    za, zb = ztree.query(zgeoms, predicate="intersects")
    comp = _components(len(zgeoms), za, zb)
    p_i, p_z = ztree.query(points.geometry.values, predicate="intersects")
    if len(p_i) == 0:
        return out
    first = np.unique(p_i, return_index=True)[1]
    pt_blob = np.full(n, -1)
    pt_blob[p_i[first]] = comp[p_z[first]]
    l_i, l_z = ztree.query(lines.geometry.values, predicate="intersects")
    nb = int(comp.max()) + 1
    line_blob_keys = np.unique(l_i.astype(np.int64) * nb + comp[l_z])
    reach = max_dist_ft * 0.3048 / metres_per_unit(points.crs)
    ltree = shapely.STRtree(lines.geometry.values)
    inside = np.flatnonzero(pt_blob >= 0)
    q_p, q_l = ltree.query(points.geometry.values[inside], predicate="dwithin", distance=reach)
    q_p = inside[q_p]
    keep = np.isin(q_l.astype(np.int64) * nb + pt_blob[q_p], line_blob_keys)
    q_p, q_l = q_p[keep], q_l[keep]
    if len(q_p) == 0:
        return out
    d = shapely.distance(points.geometry.values[q_p], lines.geometry.values[q_l])
    e = lines["WSE_FT"].to_numpy("float64")[q_l]
    order = np.lexsort((d, q_p))
    q_p, d, e = q_p[order], d[order], e[order]
    start = np.flatnonzero(np.r_[True, q_p[1:] != q_p[:-1]])
    count = np.diff(np.r_[start, len(q_p)])
    one = start[count == 1]
    out[q_p[one]] = e[one]
    two = start[count >= 2]
    d1, d2, e1, e2 = d[two], d[two + 1], e[two], e[two + 1]
    tot = d1 + d2
    out[q_p[two]] = np.where(tot > 0, (e1 * d2 + e2 * d1) / np.where(tot > 0, tot, 1), e1)
    return out
