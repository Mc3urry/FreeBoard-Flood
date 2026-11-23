import math

import numpy as np
import shapely
from rasterio import features
from rasterio.transform import from_origin
from shapely.geometry import Point, Polygon, box

from . import terrain as T
from . import town as W

FT = 3.28084
SQFT = 10.7639

HOSPITALS = [
    ("Cedar Fork Regional Medical Center", (420, 160), 168, "GENERAL ACUTE CARE", "LEVEL III", "Y"),
    ("St. Brendan Medical Center", (-1150, -2150), 112, "GENERAL ACUTE CARE", "LEVEL IV", "Y"),
    ("Mesquite Valley Hospital", (6300, -900), 74, "GENERAL ACUTE CARE", "NOT AVAILABLE", "N"),
]
SCHOOLS = [
    ("Cedar Fork High School", "High", "09", "12", 1650, (1900, 1250), (120, 90)),
    ("Travis Middle School", "Middle", "06", "08", 820, (-1550, 950), (95, 70)),
    ("Lamar Middle School", "Middle", "06", "08", 760, (350, -1950), (95, 70)),
    ("Crockett Elementary School", "Elementary", "PK", "05", 480, (-520, 330), (70, 50)),
    ("Bluebonnet Elementary School", "Elementary", "PK", "05", 560, (2650, -850), (72, 52)),
    ("Mule Creek Elementary School", "Elementary", "PK", "05", 520, (-2450, -1350), (72, 52)),
    ("Pecan Valley Elementary School", "Elementary", "PK", "05", 590, (850, 2650), (72, 52)),
    ("Saddle Club Elementary School", "Elementary", "PK", "05", 540, (-2950, 2350), (72, 52)),
    ("St. Mary's Catholic School", "Elementary", "PK", "08", 210, (180, 720), (45, 35)),
]
FIRE = [
    ("Cedar Fork Fire Department Central Station 1", (140, 200)),
    ("Cedar Fork Fire Station 2", (2550, 1850)),
    ("Cedar Fork Fire Station 3", (-2150, -1650)),
    ("Cedar Fork Fire Station 4", (2950, -2350)),
]
POLICE = [
    ("Cedar Fork Police Department", (-170, 260), "LOCAL POLICE DEPARTMENT"),
    ("Lacy County Sheriff's Office", (290, 420), "SHERIFF'S OFFICE"),
]
CIVIC = [
    ("Cedar Fork City Hall", "GOV1", (-60, 130), (34, 26), 2),
    ("Lacy County Courthouse", "GOV1", (70, 120), (40, 40), 3),
    ("Live Oak Manor Nursing Center", "RES6", (-330, -480), (60, 40), 1),
    ("Prairie Rose Senior Living", "RES6", (2150, 320), (70, 45), 2),
    ("Cedar Fork Public Library", "GOV1", (-260, 520), (40, 28), 1),
]
PARKS = [
    ("Bowie Park", (-900, 1300)),
    ("Comanche Trace Park", (-2600, 400)),
    ("Windmill Park", (1500, -1500)),
    ("Heritage Park", (500, 1500)),
    ("Agarita Park", (2900, 1000)),
    ("Quail Run Park", (-1800, -2600)),
]


class Raster:
    def __init__(self, arr):
        self.arr = arr
        self.ny, self.nx = arr.shape

    def at(self, pts):
        pts = np.atleast_2d(np.asarray(pts, float))
        c = np.clip((pts[:, 0] / T.CELL).astype(int), 0, self.nx - 1)
        r = np.clip(((T.LY - pts[:, 1]) / T.CELL).astype(int), 0, self.ny - 1)
        inside = (pts[:, 0] >= 0) & (pts[:, 0] < T.LX) & (pts[:, 1] >= 0) & (pts[:, 1] < T.LY)
        return np.where(inside, self.arr[r, c], np.nan)


def polygonize(mask, min_area=2000.0):
    tr = from_origin(0, T.LY, T.CELL, T.CELL)
    geoms = [shapely.geometry.shape(g) for g, v in features.shapes(mask.astype("uint8"), mask=mask, transform=tr)]
    geoms = [g for g in geoms if g.area >= min_area]
    return shapely.union_all(geoms) if geoms else Polygon()


def build_roads(streams, basin_poly, fp_core, fp100, rng):
    b = basin_poly.bounds
    extent = (b[0] - W.ROAD_PAD, b[1] - W.ROAD_PAD, b[2] + W.ROAD_PAD, b[3] + W.ROAD_PAD)
    lines = W.arterial_lines(extent)
    town_cells = []
    for c in W.cells(extent):
        if c["dist"] < 2100:
            style = "grid"
        elif c["dist"] < W.TOWN_R and rng.random() < 0.95 - 0.6 * (c["dist"] - 2100) / (W.TOWN_R - 2100):
            style = "warp"
        else:
            continue
        c["style"] = style
        town_cells.append(c)
        lines += W.local_streets(c, style, rng)
    lines += W.collectors(town_cells)
    stream_geoms = T.stream_lines(streams)
    stream_union = shapely.union_all(stream_geoms)
    kept = []
    for r in lines:
        g = r["geom"]
        if r["KIND"] != "local":
            kept.append(r)
            continue
        old = r["geom"].centroid.distance(Point(W.CENTER)) < 2300
        if g.intersects(stream_union):
            if rng.random() < (0.32 if old else 0.12):
                r["CROSSING"] = True
                kept.append(r)
                continue
            g = g.difference(stream_union.buffer(45))
        g = g.difference(fp_core if old else fp100.buffer(15))
        for part in shapely.get_parts(g):
            if part.length > 25:
                kept.append({**r, "geom": part})
    roads = W.drop_dangles(W.node(kept))
    out = []
    for r in roads:
        g = r["geom"]
        if r["KIND"] != "local" and g.intersects(stream_union):
            deck = g.intersection(stream_union.buffer(28))
            rest = g.difference(stream_union.buffer(28))
            for part in shapely.get_parts(deck):
                if part.length > 1:
                    out.append({**r, "geom": part, "BRIDGE": "Y" if part.length < 140 else "N"})
            for part in shapely.get_parts(rest):
                if part.length > 1:
                    out.append({**r, "geom": part, "BRIDGE": "N"})
            continue
        out.append({**r, "BRIDGE": "N"})
    for k, r in enumerate(out):
        r["LINEARID"] = f"11030{7000000 + k:08d}"
    return out, town_cells, extent


def _rec(fp, occ, rng, zone, stories=1, name=None, extra=None):
    area_m2 = fp.area
    sqft = area_m2 * SQFT * stories
    d = {"occtype": occ, "num_story": stories, "sqft": round(sqft), "name": name, "zone": zone}
    if extra:
        d.update(extra)
    return {"fp": fp, **d}


def place_facility(grid, roads, tree, pt, size, rng, kinds=("local", "arterial"), setback=None, tries=14):
    w, dpt = size
    setback = setback or (dpt / 2 + 14)
    for t in range(tries):
        jitter = (rng.uniform(-60, 60) * min(t, 1), rng.uniform(-60, 60) * min(t, 1))
        p = (pt[0] + jitter[0] * t / 2, pt[1] + jitter[1] * t / 2)
        r = W.street_point(tree, roads, p, kinds)
        if r is None:
            continue
        g = r["geom"]
        pos = g.project(Point(p))
        a = np.array(g.interpolate(pos).coords[0])
        q = np.array(g.interpolate(min(pos + 2, g.length)).coords[0])
        dv = q - a
        if np.hypot(*dv) == 0:
            continue
        dv /= np.hypot(*dv)
        nrm = np.array([-dv[1], dv[0]])
        side = 1 if np.dot(np.array(p) - a, nrm) >= 0 else -1
        c = a + side * setback * nrm
        fp = W.footprint(c, math.atan2(dv[1], dv[0]), w, dpt)
        if not grid.free(fp, 3.0):
            continue
        if len(tree.query(fp, predicate="dwithin", distance=4.0)):
            continue
        grid.add(fp)
        return fp, r
    return None, None


def buildings(roads, town_cells, basin_poly, depth, rng):
    cx, cy = W.CENTER
    geoms = [r["geom"] for r in roads]
    tree = shapely.STRtree(geoms)
    grid = W.Grid()
    d10, d25, d100 = Raster(depth[10]), Raster(depth[25]), Raster(depth[100])
    region = basin_poly.buffer(2200)
    out, facilities, parks = [], [], []

    def wet(r, p, limit=0.0):
        v = r.at(p)[0]
        return np.isfinite(v) and v > limit

    for name, off, beds, typ, trauma, heli in HOSPITALS:
        fp, r = place_facility(
            grid,
            roads,
            tree,
            (cx + off[0], cy + off[1]),
            (95, 70),
            rng,
            kinds=("local", "arterial", "highway"),
            setback=70,
        )
        if fp is None:
            raise RuntimeError(name)
        out.append(_rec(fp, "COM6", rng, "civic", 4 if beds > 100 else 3, name, {"beds": beds}))
        facilities.append(("hospital", name, fp, r, {"BEDS": beds, "TYPE": typ, "TRAUMA": trauma, "HELIPAD": heli}))
    for name, level, lo, hi, enr, off, size in SCHOOLS:
        for k in range(8):
            fp, r = place_facility(
                grid, roads, tree, (cx + off[0] + 90 * k, cy + off[1] - 60 * k), size, rng, setback=size[1] / 2 + 35
            )
            if fp is not None and not wet(d10, fp.centroid.coords[0]):
                break
        out.append(_rec(fp, "EDU1", rng, "civic", 2 if level == "High" else 1, name, {"students": enr}))
        facilities.append(("school", name, fp, r, {"LEVEL": level, "ST_GRADE": lo, "END_GRADE": hi, "ENROLLMENT": enr}))
    for name, off in FIRE:
        fp, r = place_facility(
            grid, roads, tree, (cx + off[0], cy + off[1]), (30, 26), rng, kinds=("arterial", "local")
        )
        out.append(_rec(fp, "GOV2", rng, "civic", 1, name))
        facilities.append(("fire", name, fp, r, {}))
    for name, off, typ in POLICE:
        fp, r = place_facility(grid, roads, tree, (cx + off[0], cy + off[1]), (36, 28), rng)
        out.append(_rec(fp, "GOV2", rng, "civic", 2, name))
        facilities.append(("police", name, fp, r, {"TYPE": typ}))
    for name, occ, off, size, st in CIVIC:
        fp, r = place_facility(grid, roads, tree, (cx + off[0], cy + off[1]), size, rng)
        if fp is not None:
            extra = {"beds": 110} if occ == "RES6" else None
            out.append(_rec(fp, occ, rng, "civic", st, name, extra))
    for name, off in PARKS:
        c = (cx + off[0], cy + off[1])
        r = W.street_point(tree, roads, c)
        if r is None:
            continue
        g = r["geom"]
        a = np.array(g.interpolate(g.project(Point(c))).coords[0])
        poly = box(a[0] + 12, a[1] + 12, a[0] + 190, a[1] + 150)
        if grid.free(poly, 0) and not len(tree.query(poly, predicate="intersects")):
            grid.add(poly)
            parks.append((name, poly))

    inter = _intersections(roads)
    for p in inter:
        dist = math.hypot(p[0] - cx, p[1] - cy)
        if dist < 700 or dist > W.TOWN_R - 300:
            continue
        for _ in range(int(rng.integers(2, 6))):
            big = rng.random() < 0.3
            size = (rng.uniform(70, 110), rng.uniform(60, 90)) if big else (rng.uniform(20, 40), rng.uniform(18, 30))
            ang = rng.uniform(0, 2 * np.pi)
            q = (p[0] + 160 * math.cos(ang), p[1] + 160 * math.sin(ang))
            fp, rr = place_facility(
                grid, roads, tree, q, size, rng, kinds=("arterial",), setback=size[1] / 2 + 40, tries=3
            )
            if fp is None or wet(d25, fp.centroid.coords[0]):
                continue
            occ = "COM1" if big else str(rng.choice(["COM1", "COM8", "COM8", "COM3", "COM4", "COM1"]))
            out.append(_rec(fp, occ, rng, "strip", 1, None))

    hwy = [r for r in roads if r["KIND"] == "highway" and r["BRIDGE"] == "N"]
    for r in hwy:
        g = r["geom"]
        for pos in np.arange(40, g.length - 40, 70):
            p = g.interpolate(pos).coords[0]
            dist = math.hypot(p[0] - cx, p[1] - cy)
            if dist > W.TOWN_R + 900 or rng.random() < 0.35:
                continue
            industrial = dist > 1900
            if industrial:
                size = (rng.uniform(45, 120), rng.uniform(40, 85))
                occ = str(rng.choice(["IND2", "IND3", "COM2", "IND2", "COM2", "IND1", "IND6", "IND4"]))
            else:
                size = (rng.uniform(18, 45), rng.uniform(16, 35))
                occ = str(rng.choice(["COM1", "COM8", "RES4", "COM1", "COM3", "COM8", "COM5"]))
            fp, _ = place_facility(
                grid, roads, tree, p, size, rng, kinds=("highway",), setback=size[1] / 2 + 30, tries=4
            )
            if fp is None or wet(d10, fp.centroid.coords[0], 0.1):
                continue
            out.append(_rec(fp, occ, rng, "industrial" if industrial else "highway", 2 if occ == "RES4" else 1))

    crossings = [r["geom"].centroid for r in roads if r["BRIDGE"] == "Y" and r["KIND"] in ("highway", "arterial")]
    for b in crossings:
        if math.hypot(b.x - cx, b.y - cy) > W.TOWN_R:
            continue
        for _ in range(4):
            ang = rng.uniform(0, 2 * np.pi)
            q = (b.x + rng.uniform(110, 260) * math.cos(ang), b.y + rng.uniform(110, 260) * math.sin(ang))
            size = (rng.uniform(20, 45), rng.uniform(18, 32))
            fp, _ = place_facility(
                grid, roads, tree, q, size, rng, kinds=("highway", "arterial"), setback=size[1] / 2 + 25, tries=3
            )
            if fp is None or wet(d10, fp.centroid.coords[0], 0.3):
                continue
            occ = str(rng.choice(["COM1", "COM8", "COM2", "COM3", "IND2", "COM1", "IND3"]))
            out.append(_rec(fp, occ, rng, "highway", 1))

    warp_cells = [c for c in town_cells if c["style"] == "warp"]
    for c in warp_cells:
        if rng.random() < 0.7:
            continue
        x0, y0, x1, y1 = c["bounds"]
        corner = (x0 + 130, y0 + 120) if rng.random() < 0.5 else (x1 - 130, y1 - 120)
        for k in range(int(rng.integers(5, 10))):
            q = (
                corner[0] + (k % 3) * 60 * (1 if corner[0] < x1 - 200 else -1),
                corner[1] + (k // 3) * 55 * (1 if corner[1] < y1 - 200 else -1),
            )
            fp = W.footprint(q, 0.0, 48, 17)
            if (
                grid.free(fp, 6)
                and not len(tree.query(fp, predicate="dwithin", distance=8))
                and not wet(d100, q)
                and region.contains(fp)
            ):
                grid.add(fp)
                out.append(_rec(fp, "RES3C", rng, "apartments", 3, None))

    grid_cells = [c for c in town_cells if c["style"] == "grid"]
    share = [
        d25.at([((c["bounds"][0] + c["bounds"][2]) / 2, (c["bounds"][1] + c["bounds"][3]) / 2)])[0] for c in grid_cells
    ]
    mh_cell = grid_cells[int(np.argmax([0 if np.isnan(v) else 1 for v in share]))] if grid_cells else None
    for r in roads:
        if r["KIND"] != "local":
            continue
        g = r["geom"]
        mid = g.interpolate(0.5, normalized=True).coords[0]
        dist = math.hypot(mid[0] - cx, mid[1] - cy)
        cell = next((c for c in town_cells if W.in_box(mid, c["bounds"])), None)
        if cell is None:
            continue
        mobile = cell is mh_cell
        if dist < 520:
            spacing, setback, size, zone = 23.0, 21.0, (20, 22), "downtown"
        elif mobile:
            spacing, setback, size, zone = 12.0, 19.0, (5.2, 20), "mobile"
        elif cell["style"] == "grid":
            spacing, setback, size, zone = 19.0, 15.0, (11.5, 14.5), "older"
        else:
            spacing, setback, size, zone = 21.5, 16.5, (15.5, 17.0), "suburban"
        for c, ang, _ in W.lots_along(g, spacing, setback):
            if not region.contains(Point(c)):
                continue
            if zone == "downtown" and wet(d10, c, 0.3):
                continue
            if zone in ("older", "mobile") and wet(d10, c, 0.15):
                continue
            if zone == "suburban" and wet(d100, c) and rng.random() < 0.93:
                continue
            w, d = size
            if zone == "older":
                w, d = w * rng.uniform(0.85, 1.2), d * rng.uniform(0.85, 1.2)
            if zone == "suburban":
                two = rng.random() < 0.35
                w, d = (w * 0.85, d * 0.9) if two else (w * rng.uniform(0.9, 1.15), d * rng.uniform(0.9, 1.15))
            fp = W.footprint(c, ang, w, d)
            if not grid.free(fp, 2.5):
                continue
            if len(tree.query(fp, predicate="dwithin", distance=6.0)):
                continue
            grid.add(fp)
            if zone == "downtown":
                occ = str(rng.choice(["COM1", "COM1", "COM4", "COM8", "COM3", "RES3A", "REL1", "COM5", "COM7"]))
                st = int(rng.choice([1, 1, 2, 2, 3]))
            elif zone == "mobile":
                occ, st = "RES2", 1
            elif rng.random() < 0.0035:
                occ, st = "REL1", 1
            elif zone == "older":
                occ, st = ("RES1-2SNB", 2) if rng.random() < 0.12 else ("RES1-1SNB", 1)
            else:
                occ, st = ("RES1-2SNB", 2) if two else ("RES1-1SNB", 1)
            out.append(_rec(fp, occ, rng, zone, st, None))

    rural = [r for r in roads if r["KIND"] in ("arterial", "highway") and r["BRIDGE"] == "N"]
    for r in rural:
        g = r["geom"]
        pos = rng.uniform(80, 400)
        while pos < g.length - 60:
            p = g.interpolate(pos).coords[0]
            pos += rng.uniform(140, 650)
            if math.hypot(p[0] - cx, p[1] - cy) < W.TOWN_R + 250 or not region.contains(Point(p)):
                continue
            q = np.array(g.interpolate(min(pos + 2, g.length)).coords[0]) - np.array(p)
            if np.hypot(*q) == 0:
                continue
            q /= np.hypot(*q)
            nrm = np.array([-q[1], q[0]]) * (1 if rng.random() < 0.5 else -1)
            c = np.array(p) + nrm * rng.uniform(35, 80)
            if wet(d100, c):
                continue
            ang = math.atan2(q[1], q[0])
            fp = W.footprint(c, ang, rng.uniform(13, 18), rng.uniform(14, 20))
            if not grid.free(fp, 4) or len(tree.query(fp, predicate="dwithin", distance=15)):
                continue
            grid.add(fp)
            out.append(_rec(fp, "RES1-1SNB", rng, "rural", 1, None))
            if rng.random() < 0.55:
                bc = c + nrm * rng.uniform(45, 90) + q * rng.uniform(-30, 30)
                bf = W.footprint(bc, ang, rng.uniform(12, 25), rng.uniform(15, 30))
                if grid.free(bf, 4) and not wet(d100, bc):
                    grid.add(bf)
                    out.append(_rec(bf, "AGR1", rng, "rural", 1, None))
    return out, facilities, parks


def _intersections(roads):
    big = [r["geom"] for r in roads if r["KIND"] in ("arterial", "highway")]
    ends = {}
    for g in big:
        for c in (g.coords[0], g.coords[-1]):
            k = (round(c[0], 1), round(c[1], 1))
            ends[k] = ends.get(k, 0) + 1
    return [k for k, v in ends.items() if v >= 3]
