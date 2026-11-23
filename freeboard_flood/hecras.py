# Portions adapted from rivia (https://github.com/gyanz/rivia), Copyright 2025 Gyan Basyal and
# WEST Consultants, Inc., under the Apache License 2.0 (licenses/rivia-LICENSE.txt, licenses/rivia-NOTICE.txt).
# Modified: rewritten with numpy, vectorized, corners-only surface as the default.

import glob
import os
import re

import numpy as np
import shapely
from pyproj import CRS, Transformer

from .errors import FreeBoardError

FT_PER_M = 3.28084
SUMMARY_ROOT = "Results/Unsteady/Output/Output Blocks/Base Output/Summary Output"
SUMMARY = f"{SUMMARY_ROOT}/2D Flow Areas"
SA_SUMMARY = f"{SUMMARY_ROOT}/Storage Areas"
SA_GEOMETRY = "Geometry/Storage Areas"
NODATA = -9999.0
TOL = 0.001
HC_NONE, HC_BACKFILL, HC_DEEP, HC_INTERMEDIATE, HC_SHALLOW, HC_LEVEE = range(6)


def _h5py():
    try:
        import h5py

        return h5py
    except ImportError:
        raise FreeBoardError("Reading HEC-RAS results needs the h5py library: python -m pip install h5py") from None


def _text(v):
    return v.decode("utf-8", "replace").strip() if isinstance(v, (bytes, np.bytes_)) else str(v).strip()


def _rasmap_crs(plan_path):
    folder = os.path.dirname(os.path.abspath(plan_path))
    for rasmap in glob.glob(os.path.join(folder, "*.rasmap")):
        try:
            with open(rasmap, encoding="utf-8", errors="replace") as fh:
                m = re.search(r'<RASProjectionFilename\s+Filename="([^"]+)"', fh.read())
            if m:
                prj = os.path.normpath(os.path.join(folder, m.group(1).replace("\\", os.sep)))
                with open(prj, encoding="utf-8", errors="replace") as fh:
                    return CRS.from_wkt(fh.read())
        except Exception:
            continue
    return None


def read_plan(path, crs_hint=None):
    h5py = _h5py()
    if not os.path.isfile(path):
        raise FreeBoardError(f"Can't find the HEC-RAS results file {path}.")
    try:
        f = h5py.File(path, "r")
    except OSError as exc:
        raise FreeBoardError(
            f"{os.path.basename(path)} isn't a readable HDF5 file ({exc}). Choose the plan results "
            "file, ProjectName.pNN.hdf, after the plan has been computed."
        ) from None
    with f:
        if _text(f.attrs.get("File Type", b"")) != "HEC-RAS Results":
            raise FreeBoardError(
                f"{os.path.basename(path)} isn't a HEC-RAS results file. Choose ProjectName.pNN.hdf "
                "(plan results), not the geometry (.gNN.hdf) or terrain file."
            )
        has_2d = "Geometry/2D Flow Areas/Attributes" in f
        if not has_2d and f"{SA_GEOMETRY}/Attributes" not in f:
            raise FreeBoardError(
                f"{os.path.basename(path)} has no 2D flow areas or storage areas. FreeBoard reads 2D (or combined "
                "1D/2D) models; for a 1D-only model export depth grids from RAS Mapper instead."
            )
        if SUMMARY_ROOT not in f:
            raise FreeBoardError(f"{os.path.basename(path)} has no results. Compute the plan in HEC-RAS first.")
        wkt = _text(f.attrs.get("Projection", b""))
        crs = CRS.from_wkt(wkt) if wkt else (_rasmap_crs(path) or (CRS.from_user_input(crs_hint) if crs_hint else None))
        if crs is None:
            raise FreeBoardError(
                f"{os.path.basename(path)} doesn't record its coordinate system and no .rasmap file "
                "is beside it. Give the model's terrain raster (FreeBoard uses its coordinate system), "
                "or set the projection in RAS Mapper and recompute the plan."
            )
        units = "meters" if "SI" in _text(f.attrs.get("Units System", b"US Customary")) else "feet"
        title = (
            _text(f["Plan Data/Plan Information"].attrs.get("Plan Title", b""))
            if "Plan Data/Plan Information" in f
            else ""
        )
        areas = []
        attrs = f["Geometry/2D Flow Areas/Attributes"][()] if has_2d else []
        for row in attrs:
            name = _text(row["Name"])
            n = int(row["Cell Count"])
            geo = f[f"Geometry/2D Flow Areas/{name}"]
            res = f.get(f"{SUMMARY}/{name}/Maximum Water Surface")
            if res is None:
                continue
            need = (
                "Cells Center Coordinate",
                "Cells Minimum Elevation",
                "Perimeter",
                "FacePoints Coordinate",
                "Faces Cell Indexes",
                "Faces FacePoint Indexes",
                "Faces Minimum Elevation",
                "Cells Face and Orientation Info",
                "Cells Face and Orientation Values",
                "FacePoints Face and Orientation Info",
                "FacePoints Face and Orientation Values",
            )
            missing = [k for k in need if k not in geo]
            if missing:
                raise FreeBoardError(
                    f"{os.path.basename(path)}: 2D area {name} lacks {missing[0]}. Open the project in "
                    "HEC-RAS 6.x, recompute the geometry and the plan, and try again."
                )
            centers_all = geo["Cells Center Coordinate"][()]
            wse_all = np.asarray(res[0], dtype="float64")
            min_all = np.asarray(geo["Cells Minimum Elevation"][()], dtype="float64")
            wse, min_el = wse_all[:n], min_all[:n]
            wet = np.isfinite(wse) & np.isfinite(min_el) & (wse > min_el + TOL)
            perimeter = shapely.make_valid(shapely.Polygon(geo["Perimeter"][()]))
            area = {
                "name": name,
                "n": n,
                "centers": centers_all[:n],
                "wse": wse,
                "wet": wet,
                "perimeter": perimeter,
                "centers_all": centers_all,
                "wse_all": wse_all,
                "min_all": min_all,
                "fp_xy": geo["FacePoints Coordinate"][()],
                "face_cells": geo["Faces Cell Indexes"][()].astype(np.int64),
                "face_fps": geo["Faces FacePoint Indexes"][()].astype(np.int64),
                "face_min": geo["Faces Minimum Elevation"][()].astype("float64"),
                "cell_info": geo["Cells Face and Orientation Info"][()],
                "cell_faces": geo["Cells Face and Orientation Values"][()],
                "fp_info": geo["FacePoints Face and Orientation Info"][()],
                "fp_faces": geo["FacePoints Face and Orientation Values"][()],
            }
            areas.append(area)
        storage = _storage_areas(f)
    if not areas and not storage:
        raise FreeBoardError(f"{os.path.basename(path)} has no maximum water surface results.")
    return {"title": title, "crs": crs, "units": units, "areas": areas, "storage": storage}


def _storage_areas(f):
    if f"{SA_GEOMETRY}/Attributes" not in f:
        return []
    root = f[SA_GEOMETRY]
    names = [_text(r["Name"]) for r in root["Attributes"][()]]
    info = np.asarray(root["Polygon Info"][()]) if "Polygon Info" in root else None
    pts = np.asarray(root["Polygon Points"][()]) if "Polygon Points" in root else None
    flat = f.get(f"{SA_SUMMARY}/Maximum Water Surface")
    out = []
    for i, name in enumerate(names):
        if info is None or pts is None:
            break
        if flat is not None:
            vals = np.asarray(flat[()], dtype="float64")
            wse = vals[0, i] if vals.ndim == 2 else vals[i]
        else:
            per = f.get(f"{SA_SUMMARY}/{name}/Maximum Water Surface")
            if per is None:
                continue
            wse = float(np.asarray(per[()], dtype="float64").ravel()[0])
        start, count = int(info[i, 0]), int(info[i, 1])
        if count < 3 or not np.isfinite(wse):
            continue
        poly = shapely.make_valid(shapely.Polygon(pts[start : start + count, :2]))
        out.append({"name": name, "wse": float(wse), "polygon": poly})
    return out


def face_wse(cell_wse, cell_min, face_min, face_cells, cell_nfaces):
    a, b = face_cells[:, 0], face_cells[:, 1]
    ok = (a >= 0) & (b >= 0)
    a, b = np.where(ok, a, 0), np.where(ok, b, 0)
    wa, wb = cell_wse[a], cell_wse[b]
    ma, mb = cell_min[a], cell_min[b]
    fmin = face_min.astype("float64")
    virt_a, virt_b = cell_nfaces[a] == 1, cell_nfaces[b] == 1
    with np.errstate(invalid="ignore", divide="ignore"):
        dry_a = ~np.isfinite(ma) | (wa <= ma + TOL)
        dry_b = ~np.isfinite(mb) | (wb <= mb + TOL)
        edge = ~ok | dry_a | dry_b | virt_b
        below = ~edge & (wa <= fmin) & (wb <= fmin)
        hi_a = wa > wb
        hw, lw = np.where(hi_a, wa, wb), np.where(hi_a, wb, wa)
        hme = np.where(hi_a, ma, mb)
        dsig = mb - ma
        backfill = (wb - wa) * dsig <= 0.0
        dme = np.abs(dsig)
        dh = hw - hme
        eff_lower = np.maximum(fmin, lw)
        dref = eff_lower - hme
        dabove = hw - fmin
        crit_used = ~((wa + wb) * 0.5 > (hw - fmin) * (2.0 / 3.0) + fmin)
        levee = crit_used & (dabove > 0) & (dh / np.where(dabove > 0, dabove, 1.0) > 2.0)
        num9 = np.where(dme > 1e-12, eff_lower + (dh**2 - dref**2) / (2.0 * np.where(dme > 1e-12, dme, 1.0)), hw)
        inter = (dh > dme) & (dme > 1e-12)
        num9 = np.where(inter, ((2.0 * dme - dh) * num9 + (dh - dme) * hw) / np.where(dme > 1e-12, dme, 1.0), num9)
    hc = np.select(
        [edge | below, levee, backfill, dh >= 2.0 * dme, inter],
        [HC_NONE, HC_LEVEE, HC_BACKFILL, HC_DEEP, HC_INTERMEDIATE],
        HC_SHALLOW,
    )
    same = np.select([levee, backfill, dh >= 2.0 * dme], [np.nan, hw, hw], num9)
    va = np.where(hc == HC_LEVEE, wa, same)
    vb = np.where(hc == HC_LEVEE, wb, same)
    va = np.where(below, wa, va)
    vb = np.where(below, wb, vb)
    va = np.where(edge, np.where(dry_a | virt_a, NODATA, wa), va)
    vb = np.where(edge, np.where(dry_b | virt_b, NODATA, wb), vb)
    va[~ok] = NODATA
    vb[~ok] = NODATA
    connected = (hc >= HC_BACKFILL) & (hc <= HC_SHALLOW)
    return va, vb, connected


def face_midsides(fp_xy, face_fps, face_cells, centers):
    pa, pb = fp_xy[face_fps[:, 0]], fp_xy[face_fps[:, 1]]
    mid = (pa + pb) * 0.5
    ca, cb = face_cells[:, 0], face_cells[:, 1]
    ok = (ca >= 0) & (cb >= 0) & (ca < len(centers)) & (cb < len(centers))
    c1, c2 = centers[np.where(ok, ca, 0)], centers[np.where(ok, cb, 0)]
    d1, d2, r = c2 - c1, pb - pa, pa - c1
    den = d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0]
    with np.errstate(invalid="ignore", divide="ignore"):
        s = (r[:, 0] * d1[:, 1] - r[:, 1] * d1[:, 0]) / den
    use = ok & (np.abs(den) >= 1e-12) & (s > 0.05) & (s < 0.95)
    out = mid.copy()
    out[use] = pa[use] + s[use, None] * d2[use]
    return out


def _plane_at_origin(dx, dy, z):
    n = len(z)
    if n == 0:
        return NODATA
    if n == 1:
        return z[0]
    if n == 2:
        return (z[0] + z[1]) * 0.5
    sx2, sx, sy2, sy, sz = (dx * dx).sum(), dx.sum(), (dy * dy).sum(), dy.sum(), z.sum()
    sxy, syz, sxz = (dx * dy).sum(), (dy * z).sum(), (dx * z).sum()
    det = sx2 * (sy2 * n - sy * sy) - sxy * (sxy * n - sy * sx) + sx * (sxy * sy - sy2 * sx)
    if det == 0.0:
        return sz / n
    return (sx2 * (sy2 * sz - syz * sy) - sxy * (sxy * sz - syz * sx) + sxz * (sxy * sy - sy2 * sx)) / det


def corner_wse(fp_xy, fp_info, fp_faces, face_fps, va, vb, connected, mids):
    nfaces = len(face_fps)
    out = np.full((nfaces, 2), NODATA)
    start, count = fp_info[:, 0].astype(np.int64), fp_info[:, 1].astype(np.int64)
    nfp = len(fp_info)
    owner = np.repeat(np.arange(nfp), count)
    fi = fp_faces[:, 0].astype(np.int64)
    ori = fp_faces[:, 1]
    own = np.where(ori == -1, va[fi], vb[fi])
    other = np.where(ori == -1, vb[fi], va[fi])
    side = np.where(ori == -1, 0, 1)
    wet_any = np.bincount(owner, weights=((va[fi] != NODATA) | (vb[fi] != NODATA)).astype(float), minlength=nfp) > 0
    n_conn = np.bincount(owner, weights=connected[fi].astype(float), minlength=nfp)
    full = wet_any & (n_conn == count)

    sel = full[owner]
    o = owner[sel]
    dx = mids[fi[sel], 0] - fp_xy[o, 0]
    dy = mids[fi[sel], 1] - fp_xy[o, 1]
    z = own[sel]

    def total(v):
        return np.bincount(o, weights=v, minlength=nfp)

    n = total(np.ones_like(z))
    sx2, sx, sy2, sy, sz = total(dx * dx), total(dx), total(dy * dy), total(dy), total(z)
    sxy, syz, sxz = total(dx * dy), total(dy * z), total(dx * z)
    det = sx2 * (sy2 * n - sy * sy) - sxy * (sxy * n - sy * sx) + sx * (sxy * sy - sy2 * sx)
    with np.errstate(invalid="ignore", divide="ignore"):
        c = (sx2 * (sy2 * sz - syz * sy) - sxy * (sxy * sz - syz * sx) + sxz * (sxy * sy - sy2 * sx)) / det
        c = np.where(det == 0.0, sz / n, c)
        c = np.where(n == 1, sz, np.where(n == 2, sz / 2, c))
    out[fi[sel], side[sel]] = c[o]

    conn_l = connected[fi]
    for k in np.nonzero(wet_any & ~full)[0]:
        s0, cnt = start[k], count[k]
        bx, by = fp_xy[k]
        done = np.zeros(cnt, bool)
        for j in range(cnt):
            if done[j]:
                continue
            n4 = j
            while True:
                n4 = (n4 + 1) % cnt
                if not conn_l[s0 + n4] or n4 == j:
                    break
            n5 = j
            if n5 != n4:
                while conn_l[s0 + n5]:
                    n5 = (n5 - 1) % cnt
            arc, n6 = [], n5
            while True:
                arc.append(n6)
                n6 = (n6 + 1) % cnt
                if n6 == n4:
                    break
            idx = s0 + np.array(arc)
            zs = own[idx]
            good = zs != NODATA
            xs, ys = mids[fi[idx[good]], 0] - bx, mids[fi[idx[good]], 1] - by
            zz = zs[good]
            if not conn_l[s0 + n4] and other[s0 + n4] != NODATA:
                xs = np.append(xs, mids[fi[s0 + n4], 0] - bx)
                ys = np.append(ys, mids[fi[s0 + n4], 1] - by)
                zz = np.append(zz, other[s0 + n4])
            res = _plane_at_origin(xs, ys, zz)
            vals = np.full(len(idx), res) if res != NODATA else zs
            keep = vals != NODATA
            out[fi[idx[keep]], side[idx[keep]]] = vals[keep]
            done[np.array(arc)] = True
            if n5 == n4:
                break
    return out


def _cross(ax, ay, bx, by):
    return ax * by - ay * bx


def pixel_weights(px, py, vx, vy, faces=False):
    p, nv = vx.shape
    nxt = np.roll(np.arange(nv), -1)
    prv = np.roll(np.arange(nv), 1)
    xp = _cross(vx - px[:, None], vy - py[:, None], vx[:, nxt] - px[:, None], vy[:, nxt] - py[:, None])
    xp[xp == 0.0] = 1e-5
    w = np.empty((p, nv))
    for j in range(nv):
        keep = [k for k in range(nv) if k != j and k != prv[j]]
        prod = np.prod(xp[:, keep], axis=1) if keep else np.ones(p)
        cp = _cross(
            vx[:, j] - vx[:, prv[j]],
            vy[:, j] - vy[:, prv[j]],
            vx[:, nxt[j]] - vx[:, prv[j]],
            vy[:, nxt[j]] - vy[:, prv[j]],
        )
        w[:, j] = prod * cp
    tot = w.sum(axis=1, keepdims=True)
    w = np.where(np.abs(tot) > 1e-20, w / np.where(np.abs(tot) > 1e-20, tot, 1.0), w)
    w = np.maximum(w, 0.0)
    tot = w.sum(axis=1, keepdims=True)
    w = np.where(tot > 1e-20, w / np.where(tot > 1e-20, tot, 1.0), w)
    if not faces:
        return w
    den = w[:, prv] + w[:, nxt]
    ratio = np.where(den > 1e-20, w / np.where(den > 1e-20, den, 1.0), 0.0)
    cw_give, ccw_give = ratio * w[:, prv], ratio * w[:, nxt]
    give = np.minimum(ccw_give, cw_give[:, nxt])
    out = np.concatenate([w, 2.0 * give], axis=1)
    out[:, :nv] -= give
    out[:, nxt] -= give
    return out


class _Surface:
    def __init__(self, area, method="sloping"):
        self.area = a = area
        self.method = method
        n = a["n"]
        nf = a["cell_info"][:n, 1].astype(np.int64)
        st = a["cell_info"][:n, 0].astype(np.int64)
        self.nv = nf
        maxn = int(nf.max()) if n else 0
        k = np.arange(maxn)
        has = k[None, :] < nf[:, None]
        idx = np.where(has, st[:, None] + k[None, :], 0)
        fi = a["cell_faces"][idx, 0].astype(np.int64)
        ori = a["cell_faces"][idx, 1]
        col = np.where(ori > 0, 0, 1)
        self.verts = np.where(has, a["face_fps"][fi, col], -1)
        if method != "horizontal":
            cw = a["wse_all"]
            va, vb, conn = face_wse(
                cw, a["min_all"], a["face_min"], a["face_cells"], a["cell_info"][:, 1].astype(np.int64)
            )
            mids = face_midsides(a["fp_xy"], a["face_fps"], a["face_cells"], a["centers_all"])
            fpw = corner_wse(a["fp_xy"], a["fp_info"], a["fp_faces"], a["face_fps"], va, vb, conn, mids)
            own_cell = np.arange(n)[:, None]
            corner = fpw[fi, col]
            facev = np.where(a["face_cells"][fi, 0] == own_cell, va[fi], vb[fi])
            corner = np.where(has, corner, NODATA)
            facev = np.where(has, facev, NODATA)
            self.sloped = ((corner != NODATA) | (facev != NODATA)).any(axis=1)
            cwn = a["wse"][:, None]
            self.corner = np.where(corner == NODATA, cwn, corner)
            self.face = np.where(facev == NODATA, cwn, facev)

    def polygons(self, to_out=None):
        a = self.area
        cells = np.nonzero(a["wet"] & (self.nv >= 3))[0]
        v = self.verts[cells]
        has = v >= 0
        xy = a["fp_xy"][v[has]]
        if to_out is not None:
            xy = np.column_stack(to_out.transform(xy[:, 0], xy[:, 1]))
        ring_id = np.repeat(np.arange(len(cells)), has.sum(axis=1))
        rings = shapely.linearrings(xy, indices=ring_id)
        return cells, shapely.make_valid(shapely.polygons(rings))

    def __call__(self, ci, px, py):
        a = self.area
        z = a["wse"][ci].astype("float64")
        if self.method == "horizontal":
            return z
        for nv in np.unique(self.nv[ci]):
            m = (self.nv[ci] == nv) & self.sloped[ci]
            if nv < 3 or not m.any():
                continue
            c = ci[m]
            v = self.verts[c, :nv]
            faces = self.method == "sloping_faces"
            w = pixel_weights(px[m], py[m], a["fp_xy"][v, 0], a["fp_xy"][v, 1], faces)
            vals = np.concatenate([self.corner[c, :nv], self.face[c, :nv]], axis=1) if faces else self.corner[c, :nv]
            base = vals[:, :1]
            z[m] = ((vals - base) * w).sum(axis=1) + base[:, 0]
        return z


def depth_raster(plan, terrain_path, out_path, ground_units="meters", log=None, chunk_rows=256, method="sloping"):
    import rasterio
    import rasterio.features
    import rasterio.windows

    with rasterio.open(terrain_path) as dem:
        if dem.crs is None:
            raise FreeBoardError(f"{terrain_path} has no coordinate system.")
        to_dem = Transformer.from_crs(plan["crs"], dem.crs, always_xy=True)
        to_plan = Transformer.from_crs(dem.crs, plan["crs"], always_xy=True)

        def reproject(g):
            return shapely.transform(g, lambda xy: np.column_stack(to_dem.transform(xy[:, 0], xy[:, 1])))

        perims = [reproject(a["perimeter"]) for a in plan["areas"]]
        pools = [(reproject(sa["polygon"]), sa["wse"]) for sa in plan.get("storage", [])]
        perims_all = perims + [p for p, _ in pools]
        win = rasterio.windows.from_bounds(*shapely.total_bounds(perims_all), transform=dem.transform)
        win = win.round_offsets().round_lengths().intersection(rasterio.windows.Window(0, 0, dem.width, dem.height))
        transform = dem.window_transform(win)
        h, w = int(win.height), int(win.width)
        out = np.full((h, w), np.nan, dtype="float32")
        g_scale = FT_PER_M if ground_units == "meters" else 1.0
        w_scale = 1.0 if plan["units"] == "feet" else FT_PER_M
        tol_ft = TOL * w_scale
        nodata = dem.nodata
        for a in plan["areas"]:
            surface = _Surface(a, method)
            cells, polys = surface.polygons(to_dem)
            ymin, ymax = shapely.bounds(polys)[:, 1], shapely.bounds(polys)[:, 3]
            for r0 in range(0, h, chunk_rows):
                r1 = min(h, r0 + chunk_rows)
                ctr = rasterio.windows.transform(rasterio.windows.Window(0, r0, w, r1 - r0), transform)
                top, bot = ctr.f, ctr.f + ctr.e * (r1 - r0)
                pick = np.nonzero((ymax >= min(top, bot)) & (ymin <= max(top, bot)))[0]
                if len(pick) == 0:
                    continue
                ids = rasterio.features.rasterize(
                    zip(polys[pick], (cells[pick] + 1).tolist()),
                    out_shape=(r1 - r0, w),
                    transform=ctr,
                    fill=0,
                    dtype="int32",
                )
                rows, cols = np.nonzero(ids)
                if len(rows) == 0:
                    continue
                ci = ids[rows, cols] - 1
                xs, ys = rasterio.transform.xy(ctr, rows, cols)
                px, py = to_plan.transform(np.asarray(xs), np.asarray(ys))
                wse = surface(ci, np.asarray(px), np.asarray(py))
                ground = dem.read(
                    1, window=rasterio.windows.Window(win.col_off, win.row_off + r0, w, r1 - r0), masked=False
                ).astype("float64")[rows, cols]
                bad = ~np.isfinite(ground) | ((ground == nodata) if nodata is not None else False)
                depth = wse * w_scale - ground * g_scale
                depth[bad | (depth < tol_ft)] = np.nan
                out[rows + r0, cols] = depth
        if pools:
            ground = dem.read(1, window=win, masked=False).astype("float64")
            bad = ~np.isfinite(ground) | ((ground == nodata) if nodata is not None else False)
            in_2d = (
                rasterio.features.rasterize(
                    [(p, 1) for p in perims], out_shape=(h, w), transform=transform, fill=0, dtype="uint8"
                ).astype(bool)
                if perims
                else np.zeros((h, w), bool)
            )
            for poly, level in pools:
                inside = rasterio.features.rasterize(
                    [(poly, 1)], out_shape=(h, w), transform=transform, fill=0, dtype="uint8"
                ).astype(bool)
                depth = level * w_scale - ground * g_scale
                take = inside & ~in_2d & ~bad & (depth >= tol_ft)
                out[take] = depth[take]
        profile = {
            "driver": "GTiff",
            "width": w,
            "height": h,
            "count": 1,
            "dtype": "float32",
            "crs": dem.crs,
            "transform": transform,
            "nodata": np.nan,
            "compress": "deflate",
            "predictor": 3,
            "tiled": True,
        }
    with rasterio.open(out_path, "w", **profile) as ds:
        ds.write(out, 1)
    if log:
        wet = np.isfinite(out)
        log.info(
            f"  {plan['title'] or os.path.basename(out_path)}: depth grid {w:,} x {h:,} cells "
            f"({method} water surface), water on {wet.mean():.0%} of the grid, "
            f"deepest {np.nanmax(out) if wet.any() else 0:,.1f} ft"
        )
    return out_path


def prepare_events(cfg_flood, base_dir, work_dir, log):
    from .data import parse_source

    spec = cfg_flood["hecras"]
    plans = spec.get("plans") or []
    if not plans:
        raise FreeBoardError("Add at least one HEC-RAS plan results file and its return period.")
    os.makedirs(work_dir, exist_ok=True)
    terrain = spec.get("terrain")
    ground_units = str(spec.get("ground_units", "meters")).lower()
    crs_hint = spec.get("crs")
    if terrain:
        import rasterio

        terrain = parse_source(terrain, base_dir).path
        with rasterio.open(terrain) as dem:
            crs_hint = crs_hint or (dem.crs.to_wkt() if dem.crs else None)
    read = []
    for p in plans:
        path = parse_source(p["path"], base_dir).path
        plan = read_plan(path, crs_hint)
        try:
            rp = float(p.get("return_period"))
        except (TypeError, ValueError):
            raise FreeBoardError(
                f"HEC-RAS plan {os.path.basename(path)} needs a numeric return period, such as 100."
            ) from None
        read.append((p, path, plan, rp))
        log.info(
            f'HEC-RAS plan {os.path.basename(path)} "{plan["title"]}": {len(plan["areas"])} 2D area(s), '
            f"{sum(len(a['centers']) for a in plan['areas']):,} cells"
            + (f", {len(plan['storage'])} storage area(s)" if plan["storage"] else "")
            + f", {plan['units']}"
        )
    if not terrain:
        from .fetch import dem_3dep

        crs = read[0][2]["crs"]
        bounds = shapely.total_bounds(
            [a["perimeter"] for _, _, pl, _ in read for a in pl["areas"]]
            + [sa["polygon"] for _, _, pl, _ in read for sa in pl["storage"]]
        )
        cell = 10.0 if read[0][2]["units"] == "feet" else 3.0
        terrain = os.path.join(work_dir, "terrain_3dep.tif")
        dem_3dep(bounds, crs, cell, terrain, log)
        ground_units = "meters"
    events = []
    for p, _, plan, rp in read:
        name = str(p.get("name") or f"{rp:g}yr")
        out = os.path.join(work_dir, f"depth_{name}.tif")
        depth_raster(plan, terrain, out, ground_units, log)
        events.append({"name": name, "return_period": rp, "source": out})
    new = {k: v for k, v in cfg_flood.items() if k != "hecras"}
    new["events"] = events
    new["depth_units"] = "feet"
    return new
