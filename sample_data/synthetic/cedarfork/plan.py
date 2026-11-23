import h5py
import numpy as np
import shapely
from pyproj import CRS
from scipy import ndimage

from . import terrain as T

SIZE = 30.0
STEP = int(SIZE / T.CELL)
SUMMARY = "Results/Unsteady/Output/Output Blocks/Base Output/Summary Output/2D Flow Areas"
AREA = "Cedar Fork"


def mesh(ground, wet500):
    ny, nx = int(T.LY / SIZE), int(T.LX / SIZE)
    blocks = wet500[: ny * STEP, : nx * STEP].reshape(ny, STEP, nx, STEP).any(axis=(1, 3))
    active = ndimage.binary_dilation(blocks, iterations=4)
    active = ndimage.binary_fill_holes(active)
    active[[0, -1], :] = False
    active[:, [0, -1]] = False
    lab, n = ndimage.label(active)
    sizes = ndimage.sum(active, lab, range(1, n + 1))
    active = lab == (1 + int(np.argmax(sizes)))
    g = ground[: ny * STEP, : nx * STEP].reshape(ny, STEP, nx, STEP)
    cell_min = g.min(axis=(1, 3)).astype("float64")
    return active, cell_min


def _corner(r, c, ny):
    return (c * SIZE, (ny - r) * SIZE)


def build(active, cell_min, ground):
    ny, nx = active.shape
    rows, cols = np.nonzero(active)
    cid = -np.ones(active.shape, dtype=np.int64)
    cid[rows, cols] = np.arange(len(rows))
    n = len(rows)
    fp_index = {}
    fp_xy = []

    def fp(r, c):
        key = (r, c)
        if key not in fp_index:
            fp_index[key] = len(fp_xy)
            fp_xy.append(_corner(r, c, ny))
        return fp_index[key]

    faces, ghosts, fmin = [], [], []

    def ghost(x, y):
        ghosts.append((x, y))
        return n + len(ghosts) - 1

    def edge_min(r0, c0, horizontal, which):
        if horizontal:
            above = ground[r0 * STEP - 1, c0 * STEP : (c0 + 1) * STEP] if r0 > 0 else None
            below = ground[r0 * STEP, c0 * STEP : (c0 + 1) * STEP] if r0 < ny else None
            pair = [v for v, use in ((above, which != "below"), (below, which != "above")) if v is not None and use]
        else:
            left = ground[r0 * STEP : (r0 + 1) * STEP, c0 * STEP - 1] if c0 > 0 else None
            right = ground[r0 * STEP : (r0 + 1) * STEP, c0 * STEP] if c0 < nx else None
            pair = [v for v, use in ((left, which != "right"), (right, which != "left")) if v is not None and use]
        return float(np.max(np.vstack(pair), axis=0).min())

    for r in range(ny + 1):
        for c in range(nx):
            up = cid[r - 1, c] if r > 0 else -1
            dn = cid[r, c] if r < ny else -1
            if up < 0 and dn < 0:
                continue
            a, b = fp(r, c), fp(r, c + 1)
            x = (c + 0.5) * SIZE
            y = (ny - r) * SIZE
            if up >= 0 and dn >= 0:
                faces.append((a, b, up, dn))
                fmin.append(edge_min(r, c, True, "both"))
            elif up >= 0:
                faces.append((a, b, up, ghost(x, y - SIZE / 2)))
                fmin.append(edge_min(r, c, True, "above"))
            else:
                faces.append((b, a, dn, ghost(x, y + SIZE / 2)))
                fmin.append(edge_min(r, c, True, "below"))
    for c in range(nx + 1):
        for r in range(ny):
            lf = cid[r, c - 1] if c > 0 else -1
            rt = cid[r, c] if c < nx else -1
            if lf < 0 and rt < 0:
                continue
            bot, top = fp(r + 1, c), fp(r, c)
            x = c * SIZE
            y = (ny - r - 0.5) * SIZE
            if lf >= 0 and rt >= 0:
                faces.append((bot, top, lf, rt))
                fmin.append(edge_min(r, c, False, "both"))
            elif lf >= 0:
                faces.append((bot, top, lf, ghost(x + SIZE / 2, y)))
                fmin.append(edge_min(r, c, False, "left"))
            else:
                faces.append((top, bot, rt, ghost(x - SIZE / 2, y)))
                fmin.append(edge_min(r, c, False, "right"))
    faces = np.array(faces, dtype=np.int64)
    fp_xy = np.array(fp_xy) + np.array([T.X0, T.Y0])
    centers = np.r_[np.c_[(cols + 0.5) * SIZE, (ny - rows - 0.5) * SIZE], np.array(ghosts).reshape(-1, 2)]
    centers = centers + np.array([T.X0, T.Y0])
    nall = len(centers)

    per_cell = [[] for _ in range(nall)]
    for f, (_, _, ca, cb) in enumerate(faces):
        per_cell[ca].append((f, 1))
        per_cell[cb].append((f, -1))
    for k in range(n):
        cx, cy = centers[k]
        per_cell[k].sort(key=lambda it: np.arctan2(*(fp_xy[faces[it[0], 0 if it[1] > 0 else 1]] - (cx, cy))[::-1]))
    cinfo = np.array([(0, len(x)) for x in per_cell])
    cinfo[1:, 0] = np.cumsum(cinfo[:-1, 1])
    cvals = np.array([it for x in per_cell for it in x])

    per_fp = [[] for _ in range(len(fp_xy))]
    for f, (a, b, _, _) in enumerate(faces):
        per_fp[a].append((f, -1))
        per_fp[b].append((f, 1))
    for k, items in enumerate(per_fp):
        x, y = fp_xy[k]
        items.sort(
            key=lambda it: np.arctan2(*(fp_xy[faces[it[0], 1] if it[1] == -1 else faces[it[0], 0]] - (x, y))[::-1])
        )
    finfo = np.array([(0, len(x)) for x in per_fp])
    finfo[1:, 0] = np.cumsum(finfo[:-1, 1])
    fvals = np.array([it for x in per_fp for it in x])

    cmin = np.r_[cell_min[rows, cols], np.full(len(ghosts), np.nan)]
    boxes = [shapely.box(c * SIZE, (ny - r - 1) * SIZE, (c + 1) * SIZE, (ny - r) * SIZE) for r, c in zip(rows, cols)]
    perim = shapely.union_all(boxes).simplify(0.01)
    perim = shapely.affinity.translate(shapely.Polygon(perim.exterior), T.X0, T.Y0)
    return {
        "n": n,
        "rows": rows,
        "cols": cols,
        "centers": centers,
        "cmin": cmin,
        "fp_xy": fp_xy,
        "faces": faces,
        "fmin": np.array(fmin),
        "cinfo": cinfo,
        "cvals": cvals,
        "finfo": finfo,
        "fvals": fvals,
        "perimeter": perim,
        "nall": nall,
    }


def cell_wse(m, wse, wet):
    ny = int(T.LY / SIZE)
    nx = int(T.LX / SIZE)
    w = np.where(wet, wse, -np.inf)[: ny * STEP, : nx * STEP].reshape(ny, STEP, nx, STEP).max(axis=(1, 3))
    out = w[m["rows"], m["cols"]]
    dry = ~np.isfinite(out) | (out <= m["cmin"][: m["n"]] + 0.001)
    out = np.where(dry, m["cmin"][: m["n"]], out)
    return np.r_[out, np.full(m["nall"] - m["n"], np.nan)]


def write(path, m, wse_all, title, plan_name):
    with h5py.File(path, "w") as f:
        f.attrs["File Type"] = np.bytes_("HEC-RAS Results")
        f.attrs["File Version"] = np.bytes_("HEC-RAS 6.6 May 2026")
        f.attrs["Units System"] = np.bytes_("SI Units")
        f.attrs["Projection"] = np.bytes_(CRS(T.CRS).to_wkt("WKT1_ESRI").encode())
        info = f.create_group("Plan Data/Plan Information")
        info.attrs["Plan Title"] = np.bytes_(title)
        info.attrs["Plan Name"] = np.bytes_(plan_name)
        info.attrs["Geometry Title"] = np.bytes_("Cedar Fork 2D")
        info.attrs["Flow Title"] = np.bytes_(f"{plan_name} design storm")
        attrs = np.array([(AREA.encode(), m["n"])], dtype=[("Name", "S16"), ("Cell Count", "<i4")])
        f["Geometry/2D Flow Areas/Attributes"] = attrs
        g = f.create_group(f"Geometry/2D Flow Areas/{AREA}")
        datasets = {
            "Cells Center Coordinate": m["centers"],
            "Cells Minimum Elevation": m["cmin"].astype("float32"),
            "Perimeter": np.array(m["perimeter"].exterior.coords)[:-1],
            "FacePoints Coordinate": m["fp_xy"],
            "Faces Cell Indexes": m["faces"][:, 2:].astype("int32"),
            "Faces FacePoint Indexes": m["faces"][:, :2].astype("int32"),
            "Faces Minimum Elevation": m["fmin"].astype("float32"),
            "Cells Face and Orientation Info": m["cinfo"].astype("int32"),
            "Cells Face and Orientation Values": m["cvals"].astype("int32"),
            "FacePoints Face and Orientation Info": m["finfo"].astype("int32"),
            "FacePoints Face and Orientation Values": m["fvals"].astype("int32"),
        }
        for key, value in datasets.items():
            g.create_dataset(key, data=value, compression="gzip", shuffle=True)
        res = np.vstack([wse_all, np.zeros(m["nall"])]).astype("float32")
        f.create_dataset(f"{SUMMARY}/{AREA}/Maximum Water Surface", data=res, compression="gzip")
