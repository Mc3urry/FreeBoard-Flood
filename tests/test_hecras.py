import functools
import importlib.util
from pathlib import Path

import numpy as np
import pytest
import rasterio
from pyproj import CRS as ProjCRS
from rasterio.transform import from_origin

from freeboard_flood import FreeBoardError, hecras, run

h5py = pytest.importorskip("h5py")

_spec = importlib.util.spec_from_file_location("square_world", Path(__file__).resolve().parent / "square_world.py")
synthetic = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(synthetic)
X0, Y0, CRS = synthetic.X0, synthetic.Y0, synthetic.CRS

GROUND_M = 100 / 3.28084
WATER_M = 2 / 3.28084


def write_plan(path, wet_to_x, nx=10, ny=10, size=100.0, projection=True, title="TEST"):
    def fp(i, j):
        return j * (nx + 1) + i

    def cell(i, j):
        return j * nx + i

    fp_xy = np.array([(X0 + i * size, Y0 + j * size) for j in range(ny + 1) for i in range(nx + 1)])
    faces, ghosts = [], []
    n = nx * ny

    def ghost(x, y):
        ghosts.append((x, y))
        return n + len(ghosts) - 1

    for j in range(ny + 1):
        for i in range(nx):
            a, b = fp(i, j), fp(i + 1, j)
            if j == 0:
                faces.append((a, b, cell(i, 0), ghost(X0 + (i + 0.5) * size, Y0 - size / 2)))
            elif j == ny:
                faces.append((b, a, cell(i, ny - 1), ghost(X0 + (i + 0.5) * size, Y0 + (ny + 0.5) * size)))
            else:
                faces.append((a, b, cell(i, j), cell(i, j - 1)))
    for i in range(nx + 1):
        for j in range(ny):
            a, b = fp(i, j), fp(i, j + 1)
            if i == 0:
                faces.append((b, a, cell(0, j), ghost(X0 - size / 2, Y0 + (j + 0.5) * size)))
            elif i == nx:
                faces.append((a, b, cell(nx - 1, j), ghost(X0 + (nx + 0.5) * size, Y0 + (j + 0.5) * size)))
            else:
                faces.append((a, b, cell(i - 1, j), cell(i, j)))
    faces = np.array(faces)
    nall = n + len(ghosts)

    centers = np.array([(X0 + (i + 0.5) * size, Y0 + (j + 0.5) * size) for j in range(ny) for i in range(nx)] + ghosts)
    cell_faces = [[] for _ in range(nall)]
    for f, (_, _, ca, cb) in enumerate(faces):
        cell_faces[ca].append((f, 1))
        cell_faces[cb].append((f, -1))

    def ccw(c, items):
        cx, cy = centers[c]

        def start(it):
            return fp_xy[faces[it[0], 0 if it[1] > 0 else 1]]

        return sorted(items, key=lambda it: np.arctan2(start(it)[1] - cy, start(it)[0] - cx))

    cell_faces = [ccw(c, items) if c < n else items for c, items in enumerate(cell_faces)]
    cinfo = np.array([(sum(len(x) for x in cell_faces[:c]), len(cell_faces[c])) for c in range(nall)])
    cvals = np.array([it for items in cell_faces for it in items])

    fp_faces = [[] for _ in range(len(fp_xy))]
    for f, (a, b, _, _) in enumerate(faces):
        fp_faces[a].append((f, -1))
        fp_faces[b].append((f, 1))

    def angle(k, it):
        other = faces[it[0], 1] if it[1] == -1 else faces[it[0], 0]
        return np.arctan2(fp_xy[other, 1] - fp_xy[k, 1], fp_xy[other, 0] - fp_xy[k, 0])

    for k, items in enumerate(fp_faces):
        items.sort(key=functools.partial(angle, k))
    finfo = np.array([(sum(len(x) for x in fp_faces[:k]), len(fp_faces[k])) for k in range(len(fp_xy))])
    fvals = np.array([it for items in fp_faces for it in items])

    min_el = np.r_[np.full(n, GROUND_M), np.full(len(ghosts), np.nan)]
    wse = np.full(nall, GROUND_M)
    wet = centers[:, 0] - X0 < wet_to_x
    wse[:n][wet[:n]] = GROUND_M + WATER_M

    with h5py.File(path, "w") as f:
        f.attrs["File Type"] = np.bytes_("HEC-RAS Results")
        f.attrs["Units System"] = np.bytes_("SI Units")
        if projection:
            f.attrs["Projection"] = np.bytes_(ProjCRS(CRS).to_wkt("WKT1_ESRI").encode())
        f.create_group("Plan Data/Plan Information").attrs["Plan Title"] = np.bytes_(title)
        attrs = np.array([(b"Test Area", n)], dtype=[("Name", "S16"), ("Cell Count", "<i4")])
        f["Geometry/2D Flow Areas/Attributes"] = attrs
        g = f.create_group("Geometry/2D Flow Areas/Test Area")
        g["Cells Center Coordinate"] = centers
        g["Cells Minimum Elevation"] = min_el.astype("float32")
        g["Perimeter"] = np.array(
            [(X0, Y0), (X0 + nx * size, Y0), (X0 + nx * size, Y0 + ny * size), (X0, Y0 + ny * size)]
        )
        g["FacePoints Coordinate"] = fp_xy
        g["Faces Cell Indexes"] = faces[:, 2:].astype("int32")
        g["Faces FacePoint Indexes"] = faces[:, :2].astype("int32")
        g["Faces Minimum Elevation"] = np.full(len(faces), GROUND_M, dtype="float32")
        g["Cells Face and Orientation Info"] = cinfo.astype("int32")
        g["Cells Face and Orientation Values"] = cvals.astype("int32")
        g["FacePoints Face and Orientation Info"] = finfo.astype("int32")
        g["FacePoints Face and Orientation Values"] = fvals.astype("int32")
        f[f"{hecras.SUMMARY}/Test Area/Maximum Water Surface"] = np.vstack([wse, np.zeros(nall)]).astype("float32")
    return str(path)


def write_ground(path, value=GROUND_M):
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=100,
        height=100,
        count=1,
        dtype="float32",
        crs=CRS,
        transform=from_origin(X0, Y0 + 1000, 10, 10),
    ) as ds:
        ds.write(np.full((100, 100), value, dtype="float32"), 1)
    return str(path)


@pytest.fixture()
def model(tmp_path):
    synthetic.build(tmp_path)
    return {
        "p10": write_plan(tmp_path / "Test.p01.hdf", 200),
        "p100": write_plan(tmp_path / "Test.p02.hdf", 500),
        "ground": write_ground(tmp_path / "ground.tif"),
        "dir": tmp_path,
    }


def test_read_plan(model):
    plan = hecras.read_plan(model["p100"])
    assert plan["title"] == "TEST" and plan["units"] == "meters" and plan["crs"].to_epsg() == 32614
    area = plan["areas"][0]
    assert area["n"] == 100 and area["wet"].sum() == 50


@pytest.mark.parametrize("method", ["sloping", "horizontal", "sloping_faces"])
def test_depth_grid_is_two_feet_where_wet(model, method):
    out = str(model["dir"] / f"d_{method}.tif")
    hecras.depth_raster(hecras.read_plan(model["p100"]), model["ground"], out, "meters", method=method)
    with rasterio.open(out) as ds:
        d = ds.read(1)
    x = np.arange(100) * 10 + 5
    wet = np.broadcast_to(x < 500, d.shape)
    assert np.allclose(d[wet], 2.0, atol=1e-3)
    assert np.isnan(d[~wet]).all()


def test_full_run_matches_depth_raster_answers(model):
    t = model["dir"]
    g = str(t / "synthetic.gpkg")
    cfg = {
        "study_area": {"path": g, "layer": "watershed"},
        "flood": {
            "hecras": {
                "plans": [{"path": model["p10"], "return_period": 10}, {"path": model["p100"], "return_period": 100}],
                "terrain": model["ground"],
                "ground_units": "meters",
            }
        },
        "layers": {
            "buildings": {"path": g, "layer": "buildings"},
            "block_groups": {"path": g, "layer": "block_groups"},
            "roads": {"path": g, "layer": "roads"},
            "facilities": {"Hospitals": {"path": g, "layer": "hospitals"}},
        },
        "stages": ["exposure", "loss"],
        "output": {"gpkg": str(t / "out" / "r.gpkg"), "overwrite": True},
    }
    s = run(cfg)["summary"].set_index("event")
    assert s.loc["10yr", "buildings_exposed"] == 1 and s.loc["100yr", "buildings_exposed"] == 2
    assert s.loc["10yr", "total_loss"] == pytest.approx(29950, abs=1)
    assert s.loc["100yr", "total_loss"] == pytest.approx(59900, abs=1)
    assert s.loc["100yr", "road_miles_flooded"] == pytest.approx(500 / 1609.344, abs=0.05)


def add_storage_area(path, level_m, flat=True):
    with h5py.File(path, "a") as f:
        kinds = [("Name", "S16"), ("Mode", "S32")]
        f[f"{hecras.SA_GEOMETRY}/Attributes"] = np.array([(b"Pond", b"Elevation Volume")], dtype=kinds)
        f[f"{hecras.SA_GEOMETRY}/Polygon Info"] = np.array([[0, 4, 0, 1]], dtype="int32")
        f[f"{hecras.SA_GEOMETRY}/Polygon Points"] = np.array(
            [(X0 + 600, Y0), (X0 + 900, Y0), (X0 + 900, Y0 + 300), (X0 + 600, Y0 + 300)]
        )
        if flat:
            f[f"{hecras.SA_SUMMARY}/Maximum Water Surface"] = np.array([[level_m], [12.0]], dtype="float32")
        else:
            f[f"{hecras.SA_SUMMARY}/Pond/Maximum Water Surface"] = np.array([level_m, 12.0], dtype="float32")


@pytest.mark.parametrize("flat", [True, False])
def test_storage_area_depth(model, flat):
    path = write_plan(model["dir"] / "Pond.p04.hdf", 500, nx=5)
    add_storage_area(path, GROUND_M + 3 / 3.28084, flat)
    plan = hecras.read_plan(path)
    assert [sa["name"] for sa in plan["storage"]] == ["Pond"]
    out = str(model["dir"] / f"pond_{flat}.tif")
    hecras.depth_raster(plan, model["ground"], out, "meters")
    with rasterio.open(out) as ds:
        d = ds.read(1)
        xs, ys = [X0 + 750, X0 + 250, X0 + 750], [Y0 + 150, Y0 + 150, Y0 + 600]
        rows, cols = rasterio.transform.rowcol(ds.transform, xs, ys)
    vals = d[np.asarray(rows), np.asarray(cols)]
    assert vals[0] == pytest.approx(3.0, abs=1e-3) and vals[1] == pytest.approx(2.0, abs=1e-3)
    assert np.isnan(vals[2])


def test_plan_without_projection_uses_terrain_or_asks(model):
    bare = write_plan(model["dir"] / "Bare.p03.hdf", 500, projection=False)
    with pytest.raises(FreeBoardError, match="coordinate system"):
        hecras.read_plan(bare)
    assert hecras.read_plan(bare, crs_hint=CRS)["crs"].to_epsg() == 32614


def test_wrong_files_explain_themselves(model):
    with pytest.raises(FreeBoardError, match="readable HDF5"):
        hecras.read_plan(model["ground"])
    with h5py.File(model["dir"] / "Test.g01.hdf", "w") as f:
        f.attrs["File Type"] = np.bytes_("HEC-RAS Geometry")
    with pytest.raises(FreeBoardError, match="isn't a HEC-RAS results file"):
        hecras.read_plan(str(model["dir"] / "Test.g01.hdf"))


def test_polygon_weights_reproduce_linear_functions():
    rng = np.random.default_rng(1)
    ang = np.arange(6) * np.pi / 3 + rng.uniform(-0.3, 0.3, 6)
    vx, vy = np.cos(ang) * 50 + 10, np.sin(ang) * 40 - 5
    px, py = rng.uniform(-10, 10, 200) + 10, rng.uniform(-8, 8, 200) - 5
    w = hecras.pixel_weights(px, py, np.tile(vx, (200, 1)), np.tile(vy, (200, 1)))
    assert np.allclose(w.sum(axis=1), 1)
    assert np.allclose((w * vx).sum(axis=1), px) and np.allclose((w * vy).sum(axis=1), py)
    wf = hecras.pixel_weights(px, py, np.tile(vx, (200, 1)), np.tile(vy, (200, 1)), faces=True)
    assert wf.shape == (200, 12) and np.allclose(wf.sum(axis=1), 1) and (wf >= -1e-12).all()
