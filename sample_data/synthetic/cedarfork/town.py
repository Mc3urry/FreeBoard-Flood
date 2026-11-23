import math

import numpy as np
import shapely
from shapely.geometry import LineString, Point, Polygon

MILE = 1609.344
CENTER = (8650.0, 7000.0)
TOWN_R = 4000.0
ROAD_PAD = 5600.0

TREES = [
    "Pecan",
    "Elm",
    "Live Oak",
    "Mesquite",
    "Hackberry",
    "Cedar",
    "Walnut",
    "Willow",
    "Magnolia",
    "Sycamore",
    "Chestnut",
    "Juniper",
    "Redbud",
    "Cypress",
    "Ash",
    "Hickory",
    "Persimmon",
    "Laurel",
    "Mulberry",
    "Catalpa",
]
ORDINALS = [
    "1st",
    "2nd",
    "3rd",
    "4th",
    "5th",
    "6th",
    "7th",
    "8th",
    "9th",
    "10th",
    "11th",
    "12th",
    "13th",
    "14th",
    "15th",
    "16th",
    "17th",
    "18th",
    "19th",
    "20th",
]
SUBURB = [
    "Bluebonnet",
    "Quail Run",
    "Ridgeview",
    "Sunset",
    "Meadowlark",
    "Prairie Rose",
    "Saddle Club",
    "Windmill",
    "Indian Blanket",
    "Arrowhead",
    "Stonegate",
    "Canyon Creek",
    "Brushy Hollow",
    "Coyote Ridge",
    "Shady Oaks",
    "Wildflower",
    "Lone Star",
    "Silver Spur",
    "Cottonwood",
    "Lantana",
    "Agarita",
    "Buffalo Grass",
    "Sotol",
    "Yucca",
    "Bur Oak",
    "Comanche Trace",
    "Hill Country",
    "Redtail",
    "Painted Bunting",
    "Kestrel",
    "Turkey Creek",
    "Spanish Oak",
    "Shin Oak",
    "Sage Brush",
    "Wagon Wheel",
    "Old Mill",
    "Fox Run",
    "Deer Trail",
    "Thistle",
    "Primrose",
    "Verbena",
    "Coneflower",
    "Black-eyed Susan",
    "Firewheel",
    "Larkspur",
    "Winecup",
    "Gayfeather",
]
SUFFIX = ["Dr", "Ln", "Ct", "Trl", "Way", "Cv", "Pl", "Loop"]


def _taper(v, lo, hi, w=220.0):
    return np.clip(np.minimum(v - lo, hi - v) / w, 0, 1)


def _dense(xy, step=10.0):
    line = LineString(xy)
    n = max(int(line.length / step), 1)
    return np.array([line.interpolate(i / n, normalized=True).coords[0] for i in range(n + 1)])


def _warp(xy, cell, phase, amp=(38.0, 30.0)):
    x0, y0, x1, y1 = cell
    x, y = xy[:, 0], xy[:, 1]
    t = _taper(x, x0, x1) * _taper(y, y0, y1)
    dx = amp[0] * np.sin(2 * np.pi * y / 760.0 + phase[0]) * t
    dy = amp[1] * np.sin(2 * np.pi * x / 690.0 + phase[1]) * t
    return np.c_[x + dx, y + dy]


def arterial_lines(extent):
    x0, y0, x1, y1 = extent
    cx, cy = CENTER
    out = []
    ns_names = {
        0: ("Main St", "S1400", "M"),
        -1: ("Lamar Ave", "S1400", "M"),
        1: ("Travis Ave", "S1400", "M"),
        -2: ("FM 2131", "S1200", "S"),
        2: ("FM 1172", "S1200", "S"),
        3: ("County Road 214", "S1400", "C"),
        -3: ("County Road 208", "S1400", "C"),
        4: ("County Road 220", "S1400", "C"),
        -4: ("County Road 202", "S1400", "C"),
        5: ("County Road 226", "S1400", "C"),
        -5: ("County Road 196", "S1400", "C"),
    }
    ew_names = {
        0: ("Commerce St", "S1400", "M"),
        1: ("Pecan Valley Rd", "S1400", "M"),
        -1: ("Bowie St", "S1400", "M"),
        2: ("FM 3084", "S1200", "S"),
        -2: ("FM 2558", "S1200", "S"),
        3: ("County Road 311", "S1400", "C"),
        -3: ("County Road 305", "S1400", "C"),
        4: ("County Road 317", "S1400", "C"),
        -4: ("County Road 299", "S1400", "C"),
    }
    for k in range(-6, 7):
        x = cx + k * MILE
        if x0 < x < x1:
            name, mt, rt = ns_names.get(k, (f"County Road {200 + 6 * k}", "S1400", "C"))
            out.append(
                {"geom": LineString([(x, y0), (x, y1)]), "FULLNAME": name, "MTFCC": mt, "RTTYP": rt, "KIND": "arterial"}
            )
        y = cy + k * MILE
        if y0 < y < y1:
            name, mt, rt = ew_names.get(k, (f"County Road {311 + 6 * k}", "S1400", "C"))
            out.append(
                {"geom": LineString([(x0, y), (x1, y)]), "FULLNAME": name, "MTFCC": mt, "RTTYP": rt, "KIND": "arterial"}
            )
    hwy = [
        (x0, cy - 2.6 * MILE),
        (cx - 2.2 * MILE, cy - 1.35 * MILE),
        (cx - 0.5 * MILE, cy - 0.62 * MILE),
        (cx + 1.4 * MILE, cy - 0.25 * MILE),
        (cx + 3.2 * MILE, cy + 0.9 * MILE),
        (x1, cy + 1.7 * MILE),
    ]
    out.append(
        {
            "geom": LineString(_smooth(np.array(hwy))),
            "FULLNAME": "State Hwy 158",
            "MTFCC": "S1200",
            "RTTYP": "S",
            "KIND": "highway",
        }
    )
    return out


def _smooth(xy, n=6):
    for _ in range(n):
        q = 0.75 * xy[:-1] + 0.25 * xy[1:]
        r = 0.25 * xy[:-1] + 0.75 * xy[1:]
        xy = np.vstack([xy[:1], np.column_stack([q, r]).reshape(-1, 2), xy[-1:]])
    return xy


def cells(extent):
    x0, y0, x1, y1 = extent
    cx, cy = CENTER
    half = MILE / 2
    out = []
    for i in range(-14, 15):
        for j in range(-14, 15):
            c = (cx + i * half, cy + j * half, cx + (i + 1) * half, cy + (j + 1) * half)
            if c[2] <= x0 or c[0] >= x1 or c[3] <= y0 or c[1] >= y1:
                continue
            mid = ((c[0] + c[2]) / 2, (c[1] + c[3]) / 2)
            out.append({"bounds": c, "i": i, "j": j, "dist": math.hypot(mid[0] - cx, mid[1] - cy)})
    return out


COLLECTORS_NS = [
    "Oak Grove Rd",
    "Bluff St",
    "Ranch Rd 12",
    "Fairview Dr",
    "College Ave",
    "Old Mill Rd",
    "Pioneer Pkwy",
    "Stagecoach Rd",
]
COLLECTORS_EW = [
    "Mesquite Blvd",
    "Hillcrest Dr",
    "Church St",
    "Market St",
    "Bell Rd",
    "Shady Grove Rd",
    "Rolling Hills Dr",
    "Sunrise Blvd",
]


def collectors(developed):
    cx, cy = CENTER
    seen = {}
    for c in developed:
        x0, y0, x1, y1 = c["bounds"]
        for edge, vertical in (
            ((x0, y0, x0, y1), True),
            ((x1, y0, x1, y1), True),
            ((x0, y0, x1, y0), False),
            ((x0, y1, x1, y1), False),
        ):
            pos = edge[0] if vertical else edge[1]
            ref = cx if vertical else cy
            k = round((pos - ref) / (MILE / 2))
            if k % 2 == 0:
                continue
            key = tuple(round(v, 1) for v in edge)
            if key in seen:
                continue
            names = COLLECTORS_NS if vertical else COLLECTORS_EW
            seen[key] = {
                "geom": LineString([edge[:2], edge[2:]]),
                "FULLNAME": names[(k // 2) % len(names)],
                "MTFCC": "S1400",
                "RTTYP": "M",
                "KIND": "collector",
            }
    return list(seen.values())


def local_streets(cell, style, rng):
    x0, y0, x1, y1 = cell["bounds"]
    lines = []
    if style == "grid":
        nx, ny = 4, 7
    else:
        nx, ny = 3, 5
    xs = np.linspace(x0, x1, nx + 1)[1:-1]
    ys = np.linspace(y0, y1, ny + 1)[1:-1]
    phase = rng.uniform(0, 2 * np.pi, 2)
    ext = 6.0

    def add(xy, name, kind="local"):
        xy = _dense(np.asarray(xy, float))
        if style == "warp":
            xy = _warp(xy, cell["bounds"], phase)
        lines.append({"geom": LineString(xy), "FULLNAME": name, "MTFCC": "S1400", "RTTYP": "M", "KIND": kind})

    if style == "grid":
        cx, cy = CENTER
        for y in ys:
            k = int(round((y - cy) / (MILE / 2 / ny)))
            name = f"{'N' if k >= 0 else 'S'} {ORDINALS[min(abs(k), 19)]} St" if k != 0 else "Bowie Spur"
            add([(x0 - ext, y), (x1 + ext, y)], name)
        for x in xs:
            k = int(round((x - cx) / (MILE / 2 / nx)))
            add([(x, y0 - ext), (x, y1 + ext)], f"{TREES[k % len(TREES)]} St")
        return lines
    names = rng.permutation(SUBURB)
    for n, y in enumerate(ys):
        add([(x0 - ext, y), (x1 + ext, y)], f"{names[n % len(names)]} {SUFFIX[n % 3]}")
    yy = np.r_[y0 - ext, ys, y1 + ext]
    for m, x in enumerate(xs):
        nm = f"{names[(len(ys) + m) % len(names)]} {SUFFIX[3 + m % 5]}"
        for a, b in zip(yy[:-1], yy[1:]):
            edge = a < y0 or b > y1
            if not edge and rng.random() < 0.28:
                cut = rng.uniform(0.35, 0.6)
                if rng.random() < 0.5:
                    add([(x, a), (x, a + cut * (b - a))], nm)
                else:
                    add([(x, b - cut * (b - a)), (x, b)], nm)
                continue
            add([(x, a), (x, b)], nm)
    return lines


def node(lines):
    geoms = [r["geom"] for r in lines]
    merged = shapely.union_all(geoms, grid_size=0.01)
    pieces = list(shapely.get_parts(merged))
    tree = shapely.STRtree(geoms)
    out = []
    for p in pieces:
        if p.length < 0.05:
            continue
        mid = p.interpolate(0.5, normalized=True)
        k = tree.nearest(mid)
        rec = {key: v for key, v in lines[int(k)].items() if key != "geom"}
        rec["geom"] = p
        out.append(rec)
    return out


def drop_dangles(roads, min_len=12.0):
    for _ in range(3):
        ends = {}
        for r in roads:
            for c in (r["geom"].coords[0], r["geom"].coords[-1]):
                key = (round(c[0], 1), round(c[1], 1))
                ends[key] = ends.get(key, 0) + 1
        keep = []
        for r in roads:
            a, b = r["geom"].coords[0], r["geom"].coords[-1]
            deg_a = ends[(round(a[0], 1), round(a[1], 1))]
            deg_b = ends[(round(b[0], 1), round(b[1], 1))]
            if r["geom"].length < min_len and (deg_a == 1 or deg_b == 1):
                continue
            keep.append(r)
        if len(keep) == len(roads):
            break
        roads = keep
    return roads


def footprint(center, angle, w, d):
    c, s = math.cos(angle), math.sin(angle)
    pts = [(-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, d / 2), (-w / 2, d / 2)]
    return Polygon([(center[0] + x * c - y * s, center[1] + x * s + y * c) for x, y in pts])


class Grid:
    def __init__(self, size=60.0):
        self.size = size
        self.items = {}

    def _keys(self, geom):
        x0, y0, x1, y1 = geom.bounds
        s = self.size
        for i in range(int(x0 // s), int(x1 // s) + 1):
            for j in range(int(y0 // s), int(y1 // s) + 1):
                yield (i, j)

    def free(self, geom, gap=2.0):
        g = geom.buffer(gap, 4) if gap else geom
        for k in self._keys(g):
            for other in self.items.get(k, ()):
                if g.intersects(other):
                    return False
        return True

    def add(self, geom):
        for k in self._keys(geom):
            self.items.setdefault(k, []).append(geom)


def lots_along(line, spacing, setback, start=18.0):
    out = []
    length = line.length
    pos = start
    while pos < length - start:
        p = np.array(line.interpolate(pos).coords[0])
        q = np.array(line.interpolate(min(pos + 2.0, length)).coords[0])
        d = q - p
        n = np.hypot(*d)
        if n == 0:
            pos += spacing
            continue
        d /= n
        normal = np.array([-d[1], d[0]])
        ang = math.atan2(d[1], d[0])
        for side in (1, -1):
            out.append((tuple(p + side * setback * normal), ang, tuple(p)))
        pos += spacing
    return out


def street_point(roads_tree, roads, pt, kinds=("local",)):
    idx = roads_tree.query(Point(pt).buffer(400))
    best, bd = None, 1e18
    for k in idx:
        r = roads[int(k)]
        if r["KIND"] not in kinds:
            continue
        d = r["geom"].distance(Point(pt))
        if d < bd:
            best, bd = r, d
    return best


def address(rng, road, pt):
    pos = road["geom"].project(Point(pt))
    num = 100 + int(pos / 6.0) * 2 + int(rng.integers(0, 2))
    return f"{num} {road['FULLNAME']}"


def in_box(pt, b):
    return b[0] <= pt[0] <= b[2] and b[1] <= pt[1] <= b[3]
