import geopandas as gpd
import numpy as np
import shapely
from pyproj import Transformer
from shapely.geometry import Point, box

from . import terrain as T
from . import town as W

FT = 3.28084
COST = {
    "RES1": 132.0,
    "RES2": 58.0,
    "RES3A": 125.0,
    "RES3C": 135.0,
    "RES6": 205.0,
    "COM1": 118.0,
    "COM2": 85.0,
    "COM3": 130.0,
    "COM4": 150.0,
    "COM5": 175.0,
    "COM6": 420.0,
    "COM7": 190.0,
    "COM8": 165.0,
    "RES4": 150.0,
    "IND4": 115.0,
    "IND1": 120.0,
    "IND2": 95.0,
    "IND3": 105.0,
    "IND6": 110.0,
    "AGR1": 45.0,
    "REL1": 160.0,
    "EDU1": 235.0,
    "GOV1": 210.0,
    "GOV2": 225.0,
}
CONTENT = {"RES": 0.5, "COM6": 1.5, "COM7": 1.5, "IND": 1.5, "GOV": 1.5}
WORKERS = {
    "COM1": 550,
    "COM2": 900,
    "COM3": 400,
    "COM4": 300,
    "COM5": 350,
    "COM7": 280,
    "COM8": 250,
    "IND1": 600,
    "IND2": 700,
    "IND3": 650,
    "IND6": 900,
    "IND4": 800,
    "REL1": 3000,
    "GOV1": 300,
    "GOV2": 400,
    "AGR1": 5000,
}
YEARS = {
    "downtown": (1915, 1975),
    "older": (1946, 1986),
    "mobile": (1978, 2008),
    "suburban": (1993, 2025),
    "apartments": (1984, 2021),
    "highway": (1958, 2020),
    "rural": (1958, 2022),
    "strip": (1985, 2023),
    "industrial": (1972, 2016),
    "civic": (1952, 2018),
}
DAMCAT = {"RES": "RES", "COM": "COM", "IND": "IND", "AGR": "COM", "REL": "PUB", "EDU": "PUB", "GOV": "PUB"}


def _base(occ):
    return occ.split("-")[0]


def attributes(blds, ground, rng):
    to_ll = Transformer.from_crs(T.CRS, "EPSG:4326", always_xy=True)
    rows = []
    for k, b in enumerate(blds):
        fp = b["fp"]
        c = fp.centroid
        x, y = T.X0 + c.x, T.Y0 + c.y
        occ, zone, st = b["occtype"], b["zone"], int(b["num_story"])
        base = _base(occ)
        lo, hi = YEARS[zone]
        year = int(rng.integers(lo, hi + 1))
        if base == "RES1":
            if zone in ("older", "downtown") and rng.random() < 0.75 or zone == "rural" and rng.random() < 0.4:
                ftype, fht = "C", rng.uniform(2.0, 3.5)
            elif zone == "suburban":
                ftype, fht = "S", rng.uniform(1.0, 2.0)
            else:
                ftype, fht = "S", rng.uniform(0.5, 1.5)
        elif base == "RES2":
            ftype, fht = "P", rng.uniform(2.5, 4.0)
        elif base in ("RES3A", "RES3C"):
            ftype, fht = "S", rng.uniform(1.0, 2.0)
        elif base == "AGR1":
            ftype, fht = "S", 0.5
        else:
            ftype, fht = "S", rng.uniform(0.5, 1.5)
        sqft = float(b["sqft"])
        cost = COST[base] * rng.uniform(0.85, 1.15)
        if base == "RES1" and zone == "suburban":
            cost *= 1.15
        if base == "RES1" and zone in ("older", "downtown"):
            cost *= 0.9
        if base == "RES1":
            cost *= 1.0 + 0.004 * (year - 1985)
        val = round(sqft * cost, -2)
        ratio = CONTENT.get(base, CONTENT.get(base[:3], 1.0))
        cont = round(val * ratio, -2)
        if base.startswith("RES1"):
            bt = "W" if rng.random() < 0.8 else "M"
        elif base in ("RES2",):
            bt = "W"
        elif base.startswith("IND") or base == "AGR1":
            bt = "S"
        elif base == "COM6":
            bt = "C"
        else:
            bt = "M"
        u65 = o65 = du65 = do65 = 0
        students = int(b.get("students") or 0)
        units = 0
        if base in ("RES1", "RES2"):
            units = 1
            total = int(rng.choice([1, 2, 2, 2, 3, 3, 4, 4, 5]))
            share = {"older": 0.32, "suburban": 0.12, "rural": 0.3, "mobile": 0.25, "downtown": 0.3}.get(zone, 0.2)
            o65 = int(rng.binomial(total, share))
            u65 = total - o65
            du65, do65 = int(round(u65 * rng.uniform(0.2, 0.45))), int(round(o65 * rng.uniform(0.7, 0.95)))
        elif base in ("RES3A", "RES3C"):
            units = max(4, int(sqft // 950))
            total = int(round(units * rng.uniform(1.6, 2.2)))
            o65 = int(rng.binomial(total, 0.1))
            u65 = total - o65
            du65, do65 = int(u65 * 0.3), int(o65 * 0.85)
        elif base == "RES6":
            beds = int(b.get("beds") or 100)
            o65, u65, do65, du65 = beds, 25, beds, 70
        elif base == "COM6":
            beds = int(b.get("beds") or 80)
            o65, u65 = int(beds * 0.35), int(beds * 0.4) + 90
            do65, du65 = int(beds * 0.35), int(beds * 0.4) + 520
        elif base == "EDU1":
            du65 = students + max(15, students // 12)
        else:
            du65 = max(1, int(sqft / WORKERS.get(base, 500)))
            do65 = int(du65 * 0.06)
        gz = float(ground(c.x, c.y))
        lon, lat = to_ll.transform(x, y)
        rows.append(
            {
                "fd_id": 571000000 + k,
                "x": round(lon, 6),
                "y": round(lat, 6),
                "occtype": occ,
                "st_damcat": DAMCAT.get(base[:3], "COM"),
                "bldgtype": bt,
                "found_type": ftype,
                "found_ht": round(float(fht), 1),
                "num_story": st,
                "sqft": int(sqft),
                "med_yr_blt": year,
                "val_struct": val,
                "val_cont": cont,
                "val_vehic": round(float(rng.uniform(14000, 32000)) * (2 if units == 1 else units), -2) if units else 0,
                "ground_elv": round(gz * FT, 2),
                "ground_elv_m": round(gz, 2),
                "pop2amu65": u65,
                "pop2amo65": o65,
                "pop2pmu65": du65,
                "pop2pmo65": do65,
                "o65disable": round(float(rng.uniform(0.1, 0.3)), 3),
                "u65disable": round(float(rng.uniform(0.04, 0.12)), 3),
                "students": students,
                "ftprntid": f"CF{k:06d}",
                "ftprntsrc": "Synthetic",
                "source": "P",
                "units": units,
                "name": b.get("name"),
                "geometry": Point(x, y),
            }
        )
    return gpd.GeoDataFrame(rows, geometry="geometry", crs=T.CRS)


def footprints(blds, nsi):
    geoms = [shapely.affinity.translate(b["fp"], T.X0, T.Y0) for b in blds]
    df = nsi[["fd_id", "occtype", "st_damcat", "num_story", "med_yr_blt", "name"]].copy()
    df["HEIGHT_FT"] = (nsi["num_story"] * 11.0 + nsi["found_ht"]).round(1)
    return gpd.GeoDataFrame(df, geometry=geoms, crs=T.CRS)


def block_groups(nsi, rng):
    cx, cy = W.CENTER
    pts = np.c_[nsi.geometry.x - T.X0, nsi.geometry.y - T.Y0]
    night = (nsi["pop2amu65"] + nsi["pop2amo65"]).to_numpy()
    res = nsi["occtype"].str.startswith("RES").to_numpy()
    units = nsi["units"].to_numpy()
    domain = box(-1000, -1000, T.LX + 1000, T.LY + 1000)
    polys = []
    for i in range(-6, 7):
        for j in range(-6, 7):
            cell = box(cx + i * W.MILE, cy + j * W.MILE, cx + (i + 1) * W.MILE, cy + (j + 1) * W.MILE)
            if not cell.intersects(domain):
                continue
            x0, y0, x1, y1 = cell.bounds
            inside = (pts[:, 0] >= x0) & (pts[:, 0] < x1) & (pts[:, 1] >= y0) & (pts[:, 1] < y1)
            pop = night[inside & res].sum()
            parts = [cell]
            if pop > 6000:
                xm, ym = (x0 + x1) / 2, (y0 + y1) / 2
                parts = [box(x0, y0, xm, ym), box(xm, y0, x1, ym), box(x0, ym, xm, y1), box(xm, ym, x1, y1)]
            elif pop > 2800:
                ym = (y0 + y1) / 2
                parts = [box(x0, y0, x1, ym), box(x0, ym, x1, y1)]
            polys.append(((i, j), parts, pop))
    town = [p for p in polys if p[2] >= 400]
    rural = {}
    for (i, j), parts, pop in polys:
        if pop < 400:
            rural.setdefault((i // 2, j // 2), []).extend(parts)
    records = []
    tract_n = 100
    for _, parts, _ in sorted(town, key=lambda p: (-p[0][1], p[0][0])):
        tract = f"{tract_n:04d}00"
        tract_n += 100
        for n, g in enumerate(parts, 1):
            records.append((tract, n, g))
    rural_n = 9501
    for key in sorted(rural):
        g = shapely.union_all(rural[key])
        records.append((f"{rural_n}00", 1, g))
        rural_n += 1
    rows = []
    for tract, n, g in records:
        inside = shapely.contains_xy(g, pts[:, 0], pts[:, 1])
        geoid = f"48999{tract}{n}"
        rows.append(
            {
                "GEOID": geoid,
                "STATEFP": "48",
                "COUNTYFP": "999",
                "TRACTCE": tract,
                "BLKGRPCE": str(n),
                "NAME": f"Block Group {n}",
                "NAMELSAD": f"Block Group {n}, Census Tract {int(tract) / 100:g}",
                "POP100": int(night[inside & res].sum()),
                "HU100": int(units[inside].sum()),
                "ALAND": int(g.area),
                "AWATER": 0,
                "geometry": shapely.affinity.translate(g, T.X0, T.Y0),
            }
        )
    bg = gpd.GeoDataFrame(rows, geometry="geometry", crs=T.CRS)
    idx = bg.sindex.query(nsi.geometry, predicate="within")
    cb = np.full(len(nsi), "", dtype=object)
    for a, z in zip(*idx):
        cb[a] = bg["GEOID"].iat[z][:11] + bg["BLKGRPCE"].iat[z] + f"{rng.integers(0, 999):03d}"
    nsi["cbfips"] = cb
    return bg


def facility_layers(facilities, roads, rng):
    to_ll = Transformer.from_crs(T.CRS, "EPSG:4326", always_xy=True)
    out = {"hospital": [], "school": [], "fire": [], "police": []}
    for n, (kind, name, fp, road, extra) in enumerate(facilities):
        c = fp.centroid
        x, y = T.X0 + c.x, T.Y0 + c.y
        lon, lat = to_ll.transform(x, y)
        addr = W.address(rng, road, (c.x, c.y)) if road else ""
        base = {
            "NAME": name,
            "ADDRESS": addr,
            "CITY": "Cedar Fork",
            "STATE": "TX",
            "ZIP": "76999",
            "COUNTY": "Lacy",
            "LATITUDE": round(lat, 6),
            "LONGITUDE": round(lon, 6),
        }
        if kind == "hospital":
            rec = {
                "ID": f"0076{n:04d}",
                **base,
                "TYPE": extra["TYPE"],
                "STATUS": "OPEN",
                "BEDS": extra["BEDS"],
                "TRAUMA": extra["TRAUMA"],
                "HELIPAD": extra["HELIPAD"],
                "OWNER": "NON-PROFIT",
            }
        elif kind == "school":
            rec = {
                "NCESSCH": f"48999000{n:04d}",
                **base,
                "LEVEL": extra["LEVEL"],
                "ST_GRADE": extra["ST_GRADE"],
                "END_GRADE": extra["END_GRADE"],
                "ENROLLMENT": extra["ENROLLMENT"],
                "SCHOOL_TYPE": "Private" if "Catholic" in name else "Public",
            }
        elif kind == "fire":
            rec = {"ID": f"FD{n:04d}", **base, "FDTYPE": "CAREER", "STATIONS": 1}
        else:
            rec = {"ID": f"LE{n:04d}", **base, "TYPE": extra["TYPE"]}
        rec["geometry"] = Point(x, y)
        out[kind].append(rec)
    return {k: gpd.GeoDataFrame(v, geometry="geometry", crs=T.CRS) for k, v in out.items()}


def roads_layer(roads):
    rows = []
    for r in roads:
        rows.append(
            {
                "LINEARID": r["LINEARID"],
                "FULLNAME": r["FULLNAME"],
                "RTTYP": r["RTTYP"],
                "MTFCC": r["MTFCC"],
                "ROAD_CLASS": r["KIND"].title(),
                "BRIDGE": r["BRIDGE"],
                "geometry": shapely.affinity.translate(r["geom"], T.X0, T.Y0),
            }
        )
    return gpd.GeoDataFrame(rows, geometry="geometry", crs=T.CRS)


def streams_layer(streams):
    rows = []
    for k, s in enumerate(streams):
        perennial = s["order"] >= 4
        rows.append(
            {
                "GNIS_NAME": s["name"],
                "REACHCODE": f"1209020509{k:04d}",
                "FTYPE": "StreamRiver",
                "FCODE": 46006 if perennial else 46003,
                "STREAMORDE": s["order"],
                "LENGTHKM": round(float(s["s"][-1]) / 1000, 3),
                "geometry": shapely.affinity.translate(shapely.LineString(s["xy"]), T.X0, T.Y0),
            }
        )
    return gpd.GeoDataFrame(rows, geometry="geometry", crs=T.CRS)


def city_limits(town_cells):
    g = shapely.union_all([box(*c["bounds"]) for c in town_cells]).buffer(80, 8).buffer(-180, 8).buffer(100, 8)
    g = shapely.affinity.translate(g, T.X0, T.Y0)
    return gpd.GeoDataFrame(
        {"NAME": ["Cedar Fork"], "NAMELSAD": ["Cedar Fork city"], "LSAD": ["25"], "PLACEFP": ["99999"]},
        geometry=[g],
        crs=T.CRS,
    )
