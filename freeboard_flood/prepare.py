import geopandas as gpd
import numpy as np
import shapely
from pyproj import CRS

from .data import layer_crs, read_vector
from .errors import FreeBoardError

SQ_M_PER_ACRE = 4046.8564224
M_PER_MILE = 1609.344


def utm_crs_for(geom, geom_crs):
    lonlat = gpd.GeoSeries([geom], crs=geom_crs).to_crs(4326).iloc[0].centroid
    zone = int((lonlat.x + 180) // 6) + 1
    return CRS.from_epsg((32600 if lonlat.y >= 0 else 32700) + zone)


def load_study_area(src, crs_setting, log, sliver_fraction=0.001):
    gdf = read_vector(src)
    if gdf.empty:
        raise FreeBoardError(f"The study area layer {src.label} has no features.")
    if not all(gdf.geom_type.isin(["Polygon", "MultiPolygon"])):
        raise FreeBoardError(f"The study area {src.label} must be a polygon layer.")
    merged = shapely.make_valid(shapely.union_all(gdf.geometry.values))
    if crs_setting in (None, "", "auto"):
        crs = utm_crs_for(merged, gdf.crs)
    else:
        try:
            crs = CRS.from_user_input(crs_setting)
        except Exception as exc:
            raise FreeBoardError(
                f"'{crs_setting}' isn't a coordinate system FreeBoard recognizes. Use an EPSG code like EPSG:32614."
            ) from exc
        if not crs.is_projected:
            raise FreeBoardError(
                "The output coordinate system must be projected (in metres or feet), not latitude/longitude."
            )
    area = gpd.GeoSeries([merged], crs=gdf.crs).to_crs(crs).iloc[0]
    parts = [p for p in getattr(area, "geoms", [area]) if p.geom_type == "Polygon"]
    total = sum(p.area for p in parts)
    keep = [p for p in parts if p.area >= sliver_fraction * total]
    if len(keep) < len(parts):
        dropped = to_acres(sum(p.area for p in parts if p.area < sliver_fraction * total), crs)
        log.warning(f"Dropped {len(parts) - len(keep)} sliver polygon(s) from the study area ({dropped:.3f} acres).")
    area = shapely.MultiPolygon(keep) if len(keep) > 1 else keep[0]
    unit = crs.axis_info[0].unit_name if crs.axis_info else "metre"
    log.info(f"Study area: {to_acres(area.area, crs):,.0f} acres, working in {crs.name} (units: {unit}).")
    return area, crs


def _bbox_in(crs_from, area, crs_to):
    return tuple(gpd.GeoSeries([area], crs=crs_from).to_crs(crs_to).total_bounds)


def load_layer(src, area, crs, how, kind, log):
    src_crs = layer_crs(src)
    gdf = read_vector(src, bbox=_bbox_in(crs, area, src_crs) if src_crs else None)
    gdf = gdf.to_crs(crs)
    expected = {
        "point": ("Point", "MultiPoint"),
        "line": ("LineString", "MultiLineString"),
        "polygon": ("Polygon", "MultiPolygon"),
    }[kind]
    wrong = ~gdf.geom_type.isin(expected)
    if wrong.all() and len(gdf):
        raise FreeBoardError(f"{src.label} should be a {kind} layer but contains {gdf.geom_type.iloc[0]} features.")
    if wrong.any():
        log.warning(f"Skipped {int(wrong.sum())} feature(s) in {src.label} that aren't {kind}s.")
        gdf = gdf[~wrong]
    if how == "within" or how == "touch":
        gdf = gdf[gdf.intersects(area)]
    elif how == "clip":
        gdf = gdf[gdf.intersects(area)].copy()
        gdf["geometry"] = clip_to_area(gdf.geometry.values, area)
        gdf = gdf[~gdf.geometry.is_empty]
    gdf = gdf.reset_index(drop=True)
    if gdf.empty:
        log.warning(f"{src.label} has no features inside the study area.")
    return gdf


def clip_to_area(geoms, area):
    geoms = np.asarray(geoms)
    shapely.prepare(area)
    inside = shapely.contains(area, geoms)
    out = geoms.copy()
    edge = ~inside
    if edge.any():
        out[edge] = shapely.intersection(geoms[edge], area)
    return out


def metres_per_unit(crs):
    try:
        factor = crs.axis_info[0].unit_conversion_factor
        return float(factor) if factor else 1.0
    except Exception:
        return 1.0


def to_acres(area, crs):
    return area * metres_per_unit(crs) ** 2 / SQ_M_PER_ACRE


def to_miles(length, crs):
    return length * metres_per_unit(crs) / M_PER_MILE


def acres(geoms, crs):
    return to_acres(float(np.sum(shapely.area(np.asarray(geoms)))), crs)
