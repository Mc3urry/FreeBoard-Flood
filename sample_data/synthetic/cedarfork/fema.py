import geopandas as gpd
import numpy as np
import shapely
from rasterio import features
from rasterio.transform import from_origin
from scipy import ndimage
from scipy.spatial import cKDTree
from shapely.geometry import LineString

from . import terrain as T

FT = 3.28084
DETAILED = {0, 2, 3}
STUDY = {10: 0.93, 50: 0.93, 100: 0.93, 500: 0.95}
PROFILE_FIELDS = {10: "WSEL_10PCT", 50: "WSEL_2PCT", 100: "WSEL_1PCT", 500: "WSEL_02PCT"}
ZONES = {
    1: ("AE", "FLOODWAY", "T"),
    2: ("AE", None, "T"),
    3: ("A", None, "T"),
    4: ("X", "0.2 PCT ANNUAL CHANCE FLOOD HAZARD", "F"),
    5: ("X", "AREA OF MINIMAL FLOOD HAZARD", "F"),
}


def zones(ground, near):
    study = {rp: T.flood(ground, near, T.EVENTS[rp] * f) for rp, f in STUDY.items()}
    wet100, wet500 = study[100][0], study[500][0]
    detailed = np.isin(near["sid"], list(DETAILED))
    floodway = wet100 & detailed & (near["d"] < near["wc"] + 0.42 * (near["wfp"] - near["wc"]))
    code = np.full(ground.shape, 5, dtype="uint8")
    code[wet500] = 4
    code[wet100 & ~detailed] = 3
    code[wet100 & detailed] = 2
    code[floodway] = 1
    code = ndimage.median_filter(code, 3)
    tr = from_origin(T.X0, T.Y0 + T.LY, T.CELL, T.CELL)
    geoms, vals = [], []
    for g, v in features.shapes(code, transform=tr):
        geoms.append(shapely.geometry.shape(g))
        vals.append(int(v))
    geoms = shapely.coverage_simplify(np.array(geoms, dtype=object), 6.0)
    rows = []
    for k, (g, v) in enumerate(zip(geoms, vals)):
        if g.is_empty or g.area < 500:
            continue
        zone, sub, sfha = ZONES[v]
        rows.append(
            {
                "DFIRM_ID": "48999C",
                "FLD_AR_ID": f"48999C_{k + 1}",
                "STUDY_TYP": "NP",
                "FLD_ZONE": zone,
                "ZONE_SUBTY": sub,
                "SFHA_TF": sfha,
                "STATIC_BFE": -9999.0,
                "V_DATUM": "NAVD88" if zone == "AE" else None,
                "DEPTH": -9999.0,
                "LEN_UNIT": "Feet",
                "SOURCE_CIT": "48999C_STUDY1",
                "geometry": shapely.make_valid(g),
            }
        )
    return gpd.GeoDataFrame(rows, geometry="geometry", crs=T.CRS), {rp: wse for rp, (_, wse) in study.items()}


def _sample(arr, x, y):
    c = int(np.clip(x / T.CELL, 0, arr.shape[1] - 1))
    r = int(np.clip((T.LY - y) / T.CELL, 0, arr.shape[0] - 1))
    return arr[r, c]


def _across(xy, k, half):
    a, b = xy[max(k - 3, 0)], xy[min(k + 3, len(xy) - 1)]
    d = (b - a) / np.hypot(*(b - a))
    n = np.array([-d[1], d[0]])
    return LineString([xy[k] - half * n, xy[k] + half * n])


def wse_lines(streams, zones_gdf, profiles):
    wse100 = profiles[100]
    ae = shapely.union_all(zones_gdf[zones_gdf["FLD_ZONE"] == "AE"].geometry.values)
    ae = shapely.affinity.translate(ae, -T.X0, -T.Y0)
    shaded = zones_gdf["ZONE_SUBTY"] == ZONES[4][1]
    studied = shapely.union_all(zones_gdf[(zones_gdf["FLD_ZONE"] == "AE") | shaded].geometry.values)
    studied = shapely.affinity.translate(studied.buffer(1.0), -T.X0, -T.Y0)
    allxy = np.vstack([st["xy"] for st in streams])
    owner = np.concatenate([np.full(len(st["xy"]), i) for i, st in enumerate(streams)])
    station = np.concatenate([st["s"] for st in streams])
    tree = cKDTree(allxy)
    rows = []
    for sid, st in enumerate(streams):
        if sid not in DETAILED:
            continue
        xy, s = st["xy"], st["s"]
        letter = 0
        for target in np.arange(200.0, s[-1] - 120.0, 200.0):
            k = int(np.searchsorted(s, target))
            if _keep_center(_across(xy, k, 700.0).intersection(ae), xy[k]) is None:
                continue
            part = _keep_center(_across(xy, k, 900.0).intersection(studied), xy[k])
            part = _own_reach(part, xy[k], tree, owner, station, sid, s[k])
            w = {rp: _sample(g, *xy[k]) for rp, g in profiles.items()}
            if part is None or not np.isfinite(w[100]):
                continue
            rows.append(
                {
                    "WSE_FT": round(float(w[100]) * FT, 1),
                    **{f: round(float(w[rp]) * FT, 1) for rp, f in PROFILE_FIELDS.items()},
                    "KIND": "cross-section",
                    "V_DATUM": "NAVD88",
                    "XS_LTR": _letters(letter),
                    "STREAM": st["name"],
                    "geometry": part,
                }
            )
            letter += 1
        vals = np.array([_sample(wse100, x, y) for x, y in xy[::4]]) * FT
        pos = np.arange(0, len(xy), 4)
        for e in range(int(np.nanmin(vals)) + 1, int(np.nanmax(vals)) + 1):
            if e % 2:
                continue
            hit = np.nonzero((vals[:-1] - e) * (vals[1:] - e) <= 0)[0]
            if len(hit) == 0:
                continue
            k = pos[hit[0]]
            part = _keep_center(_across(xy, k, 700.0).intersection(ae), xy[k])
            part = _own_reach(part, xy[k], tree, owner, station, sid, s[k])
            if part is not None:
                rows.append(
                    {
                        "WSE_FT": float(e),
                        **dict.fromkeys(PROFILE_FIELDS.values()),
                        "KIND": "BFE line",
                        "V_DATUM": "NAVD88",
                        "XS_LTR": None,
                        "STREAM": st["name"],
                        "geometry": part,
                    }
                )
    gdf = gpd.GeoDataFrame(rows, geometry="geometry", crs=T.CRS)
    gdf["geometry"] = gdf.geometry.translate(T.X0, T.Y0)
    return gdf


def _own_reach(line, center, tree, owner, station, sid, s0, slack=160.0):
    if line is None:
        return None
    n = max(int(line.length / 5.0), 2)
    pts = np.array([line.interpolate(t).coords[0] for t in np.linspace(0, line.length, n + 1)])
    _, j = tree.query(pts)
    ok = (owner[j] == sid) & (np.abs(station[j] - s0) < slack)
    mid = int(np.argmin(np.hypot(*(pts - center).T)))
    if not ok[mid]:
        return None
    lo = mid
    while lo > 0 and ok[lo - 1]:
        lo -= 1
    hi = mid
    while hi < n and ok[hi + 1]:
        hi += 1
    return LineString(pts[[lo, hi]]) if hi > lo else None


def _keep_center(geom, pt):
    p = shapely.Point(pt)
    parts = [g for g in shapely.get_parts(geom) if g.length > 20]
    if not parts:
        return None
    best = min(parts, key=lambda g: g.distance(p))
    return best if best.distance(p) < 15 else None


def _letters(n):
    s = ""
    n += 1
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s
