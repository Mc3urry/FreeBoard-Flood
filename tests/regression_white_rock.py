import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

EXPECTED = {
    "flood_input_acres": {"10yr": 9868, "50yr": 12290, "100yr": 13479, "500yr": 16162},
    "buildings_exposed": {"10yr": 1778, "50yr": 3050, "100yr": 3766, "500yr": 6018},
    "people_exposed": {"100yr": 69913},
    "road_miles_flooded": {"100yr": 398.3},
    "Hospitals_exposed": {"100yr": 2},
    "Schools_exposed": {"100yr": 4},
}
TOTALS = {
    "buildings_total": 110168,
    "people_total": 508251,
    "road_miles_total": 1757.6,
    "Hospitals_total": 11,
    "Schools_total": 101,
}
TOLERANCE = {"extents": 0.005, "depth": 0.05}


def main(route="extents"):
    from freeboard_flood import run

    here = ROOT
    cfg = route if route.endswith(".json") else os.path.join(here, "examples", f"white_rock_creek_{route}.json")
    TOL = TOLERANCE["depth" if "depth" in os.path.basename(cfg) else "extents"]
    res = run(cfg)
    s = res["summary"].set_index("event")
    bad = 0
    print(f"\n{'metric':22} {'event':6} {'expected':>10} {'FreeBoard':>10} {'diff':>8}")
    for metric, per_event in EXPECTED.items():
        for ev, exp in per_event.items():
            got = float(s.loc[ev, metric])
            diff = (got - exp) / exp if exp else 0
            flag = "" if abs(diff) <= TOL or abs(got - exp) <= 1 else "  <-- off"
            bad += bool(flag)
            print(f"{metric:22} {ev:6} {exp:10,.1f} {got:10,.1f} {diff:8.2%}{flag}")
    for metric, exp in TOTALS.items():
        got = float(s.iloc[0][metric])
        diff = (got - exp) / exp
        flag = "" if abs(diff) <= TOL else "  <-- off"
        bad += bool(flag)
        print(f"{metric:22} {'all':6} {exp:10,.1f} {got:10,.1f} {diff:8.2%}{flag}")
    print("\nPASS" if not bad else f"\n{bad} value(s) outside {TOL:.1%}")
    return 1 if bad else 0


def hecras_check(folder=None):
    import tempfile

    import numpy as np
    import rasterio
    from rasterio.windows import from_bounds

    from freeboard_flood import hecras

    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    folder = folder or os.path.join(here, "..", "WhiteRock_source", "Data", "HECRAS")
    terrain = os.path.join(folder, "Terrain", "Terrain.DEM_HECRAS.tif")
    with rasterio.open(terrain) as t:
        crs = t.crs.to_wkt()
    plan = hecras.read_plan(os.path.join(folder, "WhiteRock_FloodRisk.p03.hdf"), crs_hint=crs)
    out = os.path.join(tempfile.mkdtemp(), "depth_100yr.tif")
    hecras.depth_raster(plan, terrain, out, "feet")
    with (
        rasterio.open(out) as a,
        rasterio.open(os.path.join(folder, "Exports", "Depth_HECRAS_100yr.Terrain.DEM_HECRAS.tif")) as b,
    ):
        A = a.read(1)
        B = b.read(1, window=from_bounds(*a.bounds, transform=b.transform).round_offsets().round_lengths()).astype(
            "float32"
        )
        B[(b.nodata == B) | (B <= 0)] = np.nan
    wa, wb = np.isfinite(A), np.isfinite(B)
    both = wa & wb
    d = np.abs(A[both] - B[both])
    disagree = (wa ^ wb).sum() / wb.sum()
    close = np.mean(d <= 0.01)
    print(f"wet cells: FreeBoard {wa.sum():,}, RAS Mapper {wb.sum():,}; wet/dry disagree on {disagree:.4%}")
    print(f"depth difference: mean {d.mean():.6f} ft, within 0.01 ft on {close:.4%} of cells, largest {d.max():.2f} ft")
    ok = disagree <= 0.0001 and close >= 0.999
    print("\nPASS" if ok else "\nFAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.path.insert(0, ROOT)
    if len(sys.argv) > 1 and sys.argv[1] == "hecras":
        sys.exit(hecras_check(sys.argv[2] if len(sys.argv) > 2 else None))
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "extents"))
