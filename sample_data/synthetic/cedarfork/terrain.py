import numpy as np
import shapely
from scipy import ndimage
from scipy.spatial import cKDTree
from shapely.geometry import LineString, Point, box

CRS = "EPSG:32614"
X0, Y0 = 420000.0, 3478000.0
LX, LY = 13200.0, 11400.0
CELL = 10.0
SEED = 4317
EVENTS = {10: 3.3, 25: 3.75, 50: 4.1, 100: 4.45, 500: 5.3}
A_OUT = 40.0

STREAMS = [
    ("Cedar Fork Creek", None, (2500, 8300), (13200, 3100), 165, 1300, 0.0, 2.0),
    ("Sandy Branch", 0.17, (2900, 4300), None, 110, 700, 0.0, 0.4),
    ("Mule Creek", 0.40, (5300, 2500), None, 140, 900, 0.0, 0.5),
    ("Pecan Branch", 0.55, (7300, 8900), None, 120, 800, 0.0, 0.4),
    ("Dry Gully", 0.80, (10300, 8600), None, 90, 600, 0.0, 0.3),
]


def meander(p0, p1, amp, wavelength, rng, step=5.0):
    p0, p1 = np.asarray(p0, float), np.asarray(p1, float)
    length = np.hypot(*(p1 - p0))
    n = int(length / step) + 1
    t = np.linspace(0, 1, n)
    d = (p1 - p0) / length
    perp = np.array([-d[1], d[0]])
    s = t * length
    phase = rng.uniform(0, 2 * np.pi, 3)
    off = (
        np.sin(2 * np.pi * s / wavelength + phase[0])
        + 0.45 * np.sin(2 * np.pi * s / (wavelength * 0.43) + phase[1])
        + 0.6 * np.sin(2 * np.pi * s / (wavelength * 2.7) + phase[2])
    )
    taper = np.clip(np.minimum(s, length - s) / 400.0, 0, 1)
    xy = p0[None] + t[:, None] * (p1 - p0)[None] + (amp * off * taper)[:, None] * perp[None]
    return xy


def along(xy):
    seg = np.hypot(*np.diff(xy, axis=0).T)
    return np.r_[0.0, np.cumsum(seg)]


def network(rng):
    out = []
    main = None
    for name, at, p0, p1, amp, wl, _, a0 in STREAMS:
        if at is None:
            xy = meander(p0, p1, amp, wl, rng)
            s = along(xy)
            z = 548.0 - 0.0034 * s
            area = a0 + 1.5 * s / 1000.0
            main = {"name": name, "xy": xy, "s": s, "z": z, "area": area, "order": 4}
            out.append(main)
            continue
        k = int(at * (len(main["xy"]) - 1))
        conf = main["xy"][k]
        xy = meander(p0, conf, amp, wl, rng)
        s = along(xy)
        z = main["z"][k] + 0.0048 * (s[-1] - s)
        area = a0 + 1.1 * s / 1000.0
        main["area"][k:] += area[-1]
        out.append({"name": name, "xy": xy, "s": s, "z": z, "area": area, "order": 2 if area[-1] < 4 else 3})
    return out


def fractal(shape, rng, sigma):
    f = ndimage.gaussian_filter(rng.standard_normal(shape), sigma, mode="reflect")
    return f / f.std()


def _field(values, idx, sigma):
    f = values[idx]
    return ndimage.gaussian_filter(f, sigma) if sigma else f


def terrain(streams, rng):
    nx, ny = int(LX / CELL), int(LY / CELL)
    xs = (np.arange(nx) + 0.5) * CELL
    ys = LY - (np.arange(ny) + 0.5) * CELL
    gx, gy = np.meshgrid(xs, ys)
    q = np.c_[gx.ravel(), gy.ravel()]
    surfaces, parts = [], []
    for st in streams:
        d, idx = cKDTree(st["xy"]).query(q)
        d, idx = d.reshape(gx.shape), idx.reshape(gx.shape)
        zb = _field(st["z"], idx, 0)
        zs = _field(st["z"], idx, 25)
        r = np.clip(_field(st["area"], idx, 25) / A_OUT, 0.02, 1.2)
        wc = 4.0 + 9.0 * r**0.5
        cd = 3.0 * r**0.3
        wfp = 35.0 + 205.0 * r**0.5
        fp = np.clip((d - wc) / (wfp - wc), 0, 1)
        valley = np.where(d < wc, zb + 0.95 * cd * (d / wc) ** 2, zs + cd + 1.6 * fp**1.5)
        beyond = np.maximum(d - wfp, 0)
        valley = valley + 42.0 * (1 - np.exp(-beyond / 1300.0)) + 0.004 * beyond
        surfaces.append(valley)
        parts.append({"d": d, "zb": zb, "zs": zs, "r": r, "wc": wc, "wfp": wfp})
    stack = np.stack(surfaces)
    k = 4.0
    ground = -k * np.log(np.exp(-(stack - stack.min(0)) / k).sum(0)) + stack.min(0)
    own = stack.argmin(0)
    pick = {key: np.choose(own, [p[key] for p in parts]) for key in parts[0]}
    beyond = np.maximum(pick["d"] - pick["wfp"], 0)
    calm = np.clip(beyond / 700.0, 0, 1)
    shape = gx.shape
    ground = ground + calm * (3.0 * fractal(shape, rng, 50) + 1.1 * fractal(shape, rng, 14))
    ground = ground + (0.1 + 0.35 * calm) * fractal(shape, rng, 3) + 0.05 * fractal(shape, rng, 1)
    ground = ndimage.gaussian_filter(ground, 0.8)
    near = {
        "d": pick["d"],
        "z0": pick["zs"],
        "zb": pick["zb"],
        "r": pick["r"],
        "wc": pick["wc"],
        "wfp": pick["wfp"],
        "sid": own,
    }
    return ground.astype("float32"), ground - pick["zs"], near


def flood(ground, near, stage):
    wse = near["z0"] + stage * near["r"] ** 0.3
    wet = wse - ground > 0
    channel = near["d"] < near["wc"]
    lab, _ = ndimage.label(wet)
    keep = np.unique(lab[channel & wet])
    wet &= np.isin(lab, keep[keep > 0])
    return wet, wse


def basin(streams):
    main = streams[0]
    stop = int(np.argmax(main["xy"][:, 0] > LX - 1900.0))
    circles = []
    for i, s in enumerate(streams):
        xy = s["xy"][:stop] if i == 0 else s["xy"]
        sl = along(xy)
        for k in range(0, len(xy), 12):
            rad = 1150.0
            if i == 0:
                rad = 180.0 + 970.0 * np.clip((sl[-1] - sl[k]) / 2200.0, 0, 1)
            circles.append(Point(xy[k]).buffer(rad, 24))
    poly = shapely.union_all(circles)
    poly = poly.buffer(1100, 24).buffer(-1100, 24).buffer(-400, 24).buffer(400, 24)
    poly = poly.intersection(box(900, 900, LX - 900, LY - 900))
    if poly.geom_type == "MultiPolygon":
        poly = max(poly.geoms, key=lambda g: g.area)
    return shapely.Polygon(poly.exterior).simplify(5.0)


def hillshade(ground, az=315.0, alt=45.0):
    gy, gx = np.gradient(ground.astype("float64"), CELL)
    slope = np.arctan(np.hypot(gx, gy) * 2.0)
    aspect = np.arctan2(-gx, gy)
    a, z = np.radians(360 - az + 90), np.radians(90 - alt)
    hs = np.cos(z) * np.cos(slope) + np.sin(z) * np.sin(slope) * np.cos(a - aspect)
    return np.clip(hs * 255, 0, 255).astype("uint8")


def stream_lines(streams):
    return [LineString(s["xy"]) for s in streams]
