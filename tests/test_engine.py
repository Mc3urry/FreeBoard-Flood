import importlib.util
import json
import math
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest

from freeboard_flood import FreeBoardError, run
from freeboard_flood.data import parse_source

_spec = importlib.util.spec_from_file_location("square_world", Path(__file__).resolve().parent / "square_world.py")
synthetic = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(synthetic)

X0, Y0, CRS, sq = synthetic.X0, synthetic.Y0, synthetic.CRS, synthetic.sq
MILE = 1609.344
ACRE = 4046.8564224
WET, DAMP = 23300 + 6650, 7950 + 2625


@pytest.fixture()
def world(tmp_path):
    return Path(synthetic.build(tmp_path))


def config(tmp_path, **flood):
    g = str(tmp_path / "synthetic.gpkg")
    cfg = {
        "study_area": {"path": g, "layer": "watershed"},
        "flood": {
            "events": [
                {"name": "100yr", "return_period": 100, "source": {"path": g, "layer": "flood_100yr"}},
                {"name": "10yr", "return_period": 10, "source": {"path": g, "layer": "flood_10yr"}},
            ]
        },
        "layers": {
            "buildings": {"path": g, "layer": "buildings"},
            "block_groups": {"path": g, "layer": "block_groups"},
            "roads": {"path": g, "layer": "roads"},
            "facilities": {"Hospitals": {"path": g, "layer": "hospitals"}},
        },
        "output": {"gpkg": str(tmp_path / "out" / "results.gpkg"), "overwrite": True},
    }
    cfg["flood"].update(flood)
    return cfg


def by_event(summary):
    return {r["event"]: r for _, r in summary.iterrows()}


def test_exposure_numbers(world):
    res = run(config(world), emit=lambda *a: None)
    s = by_event(res["summary"])
    assert list(res["summary"]["event"]) == ["10yr", "100yr"]
    assert s["10yr"]["buildings_exposed"] == 1 and s["100yr"]["buildings_exposed"] == 2
    assert s["10yr"]["buildings_total"] == 3
    assert s["10yr"]["people_exposed"] == 400 and s["100yr"]["people_exposed"] == 1000
    assert s["100yr"]["people_total"] == 1600
    assert s["10yr"]["housing_units_exposed"] == 160
    assert math.isclose(s["10yr"]["road_miles_flooded"], round(200 / MILE, 1))
    assert math.isclose(s["100yr"]["flooded_acres"], round(500 * 1000 / ACRE, 1))
    assert s["100yr"]["flood_input_acres"] >= s["100yr"]["flooded_acres"]
    assert s["100yr"]["Hospitals_exposed"] == 1 and s["100yr"]["Hospitals_total"] == 2
    assert any("sliver" in w for w in res["warnings"])


def test_event_rank_and_layers(world):
    res = run(config(world), emit=lambda *a: None)
    b = gpd.read_file(res["gpkg"], layer="buildings").sort_values("ID")
    assert list(b["FB_RANK"]) == [1, 2, 0]
    long = gpd.read_file(res["gpkg"], layer="buildings_long")
    assert len(long) == 1 + 2
    roads = gpd.read_file(res["gpkg"], layer="roads")
    assert math.isclose(roads["FB_MI_100yr"].iloc[0], 500 / MILE, rel_tol=1e-3)


def test_depth_raster_route(world):
    cfg = config(world)
    cfg["flood"]["events"] = [{"name": "100yr", "return_period": 100, "source": str(world / "depth_100yr.tif")}]
    cfg["flood"]["min_depth_ft"] = 1.0
    s = by_event(run(cfg, emit=lambda *a: None)["summary"])
    assert math.isclose(s["100yr"]["flooded_acres"], round(500 * 1000 / ACRE, 1), rel_tol=1e-3)
    assert s["100yr"]["buildings_exposed"] == 2


def test_depth_units_metres(world):
    cfg = config(world)
    cfg["flood"]["events"] = [{"name": "100yr", "return_period": 100, "source": str(world / "depth_100yr.tif")}]
    cfg["flood"]["depth_units"] = "meters"
    s = by_event(run(cfg, emit=lambda *a: None)["summary"])
    assert s["100yr"]["buildings_exposed"] == 3


@pytest.mark.parametrize(
    "bad, words",
    [
        (
            [{"name": "a", "return_period": 100, "source": "x"}, {"name": "b", "return_period": 100, "source": "y"}],
            "return period",
        ),
        ([{"name": "a", "return_period": 1, "source": "x"}], "greater than 1"),
        ([{"name": "a", "return_period": "nan", "source": "x"}], "greater than 1"),
        ([{"name": "a", "return_period": float("inf"), "source": "x"}], "greater than 1"),
        ([], "at least one"),
    ],
)
def test_bad_events(world, bad, words):
    cfg = config(world)
    cfg["flood"]["events"] = bad
    with pytest.raises(FreeBoardError, match=words):
        run(cfg, emit=lambda *a: None)


def test_missing_population_field(world):
    g = world / "synthetic.gpkg"
    gpd.GeoDataFrame({"NOTPOP": [1]}, geometry=[sq(0, 0, 500, 1000)], crs=CRS).to_file(g, layer="bg_nopop")
    cfg = config(world)
    cfg["layers"]["block_groups"]["layer"] = "bg_nopop"
    with pytest.raises(FreeBoardError, match="population field"):
        run(cfg, emit=lambda *a: None)


def test_existing_output_needs_overwrite(world):
    cfg = config(world)
    run(cfg, emit=lambda *a: None)
    cfg["output"]["overwrite"] = False
    with pytest.raises(FreeBoardError, match="already exists"):
        run(cfg, emit=lambda *a: None)


def test_wrong_layer_name_suggests(world):
    cfg = config(world)
    cfg["layers"]["roads"]["layer"] = "road"
    with pytest.raises(FreeBoardError, match="Did you mean: roads"):
        run(cfg, emit=lambda *a: None)


def test_wrong_layer_name_lists_layers(world):
    cfg = config(world)
    cfg["layers"]["roads"]["layer"] = "zzz"
    with pytest.raises(FreeBoardError, match="Layers in it: .*roads"):
        run(cfg, emit=lambda *a: None)


def test_flood_raster_outside_study_area(world):
    g = world / "synthetic.gpkg"
    gpd.GeoDataFrame({"NAME": ["far"]}, geometry=[sq(50000, 50000, 51000, 51000)], crs=CRS).to_file(g, layer="far")
    cfg = config(world)
    cfg["study_area"]["layer"] = "far"
    cfg["flood"]["events"] = [{"name": "100yr", "return_period": 100, "source": str(world / "depth_100yr.tif")}]
    with pytest.raises(FreeBoardError, match="doesn't overlap the study area"):
        run(cfg, emit=lambda *a: None)


def test_empty_flood_layer_is_refused(world):
    g = world / "synthetic.gpkg"
    gpd.GeoDataFrame(geometry=[], crs=CRS).to_file(g, layer="flood_empty", geometry_type="Polygon")
    cfg = config(world)
    cfg["flood"]["events"] = [
        {"name": "100yr", "return_period": 100, "source": {"path": str(g), "layer": "flood_empty"}}
    ]
    with pytest.raises(FreeBoardError, match="None of the flood layers have any flooding"):
        run(cfg, emit=lambda *a: None)


def test_optional_layers_skip(world):
    cfg = config(world)
    cfg["layers"] = {}
    res = run(cfg, emit=lambda *a: None)
    assert "flooded_acres" in res["summary"] and "buildings_exposed" not in res["summary"]


def test_parse_source_spellings(tmp_path):
    s = parse_source(r"C:\data\WhiteRock.gdb\BaseData\FC_Buildings_WS")
    assert s.path.endswith("WhiteRock.gdb") and s.layer == "FC_Buildings_WS"
    s = parse_source("/x/inputs.gpkg|layername=roads")
    assert s.path == "/x/inputs.gpkg" and s.layer == "roads"
    s = parse_source("depth.tif", base_dir=str(tmp_path))
    assert s.is_raster and s.path == str(tmp_path / "depth.tif")


def test_json_config_relative_paths(world):
    cfg = config(world)
    cfg["study_area"]["path"] = "synthetic.gpkg"
    p = world / "cfg.json"
    p.write_text(json.dumps(cfg))
    assert len(run(str(p), emit=lambda *a: None)["summary"]) == 2


def test_block_group_straddling_boundary(world):
    g = world / "synthetic.gpkg"
    gpd.GeoDataFrame({"POP_TOTAL": [500]}, geometry=[sq(900, 0, 1300, 1000)], crs=CRS).to_file(g, layer="bg_edge")
    gpd.GeoDataFrame({"E": [1]}, geometry=[sq(1100, 0, 1300, 1000)], crs=CRS).to_file(g, layer="flood_out")
    cfg = config(world)
    cfg["layers"] = {"block_groups": {"path": str(g), "layer": "bg_edge"}}
    cfg["flood"]["events"] = [{"name": "100yr", "return_period": 100, "source": {"path": str(g), "layer": "flood_out"}}]
    s = by_event(run(cfg, emit=lambda *a: None)["summary"])
    assert s["100yr"]["people_exposed"] == 250
    assert s["100yr"]["flooded_acres"] == 0
    assert s["100yr"]["flood_input_acres"] > 0


SHIPPED = {
    "depth": {"10yr": (7, 6, 27), "100yr": (641, 595, 667), "500yr": (1084, 1039, 1041)},
    "hecras": {"10yr": (7, 6, 27), "100yr": (641, 595, 667), "500yr": (1084, 1039, 1041)},
    "extents": {"10yr": (7, None, 27), "100yr": (641, None, 667), "500yr": (1084, None, 1041)},
    "fema": {"10yr": (33, 32, 39), "50yr": (267, 238, 268), "100yr": (409, 372, 437), "500yr": (887, 837, 875)},
}
SHIPPED_LOSS = {"depth": 41495250, "hecras": 41495250, "fema": 25135253}


@pytest.mark.parametrize("route", ["depth", "hecras", "extents", "fema"])
def test_shipped_synthetic_examples(route, tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[1]
    cfg = json.loads((root / "examples" / f"synthetic_{route}.json").read_text())
    cfg["output"]["gpkg"] = str(tmp_path / "out.gpkg")
    monkeypatch.chdir(root / "examples")
    s = by_event(run(cfg, emit=lambda *a: None)["summary"])
    for event, (exposed, damaged, cut) in SHIPPED[route].items():
        assert s[event]["buildings_exposed"] == exposed, (route, event)
        assert s[event]["buildings_cut_off_from_hospital"] == cut, (route, event)
        if damaged is not None:
            assert s[event]["buildings_damaged"] == damaged, (route, event)
    if route in SHIPPED_LOSS:
        assert s["100yr"]["total_loss"] == pytest.approx(SHIPPED_LOSS[route], abs=1)
    assert s["100yr"]["Schools_exposed"] == 1


def test_shipped_fema_zones_without_profiles(tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[1]
    cfg = json.loads((root / "examples" / "synthetic_fema.json").read_text())
    monkeypatch.chdir(root / "examples")
    lines = gpd.read_file(cfg["flood"]["fema_wse_lines"]["path"], layer="fema_wse_lines")
    lines[["WSE_FT", "KIND", "geometry"]].to_file(tmp_path / "xs.gpkg", layer="xs")
    cfg["flood"]["fema_wse_lines"] = {"path": str(tmp_path / "xs.gpkg"), "layer": "xs"}
    cfg["output"]["gpkg"] = str(tmp_path / "out.gpkg")
    s = by_event(run(cfg, emit=lambda *a: None)["summary"])
    assert list(s) == ["100yr", "500yr"]
    assert (s["100yr"]["buildings_exposed"], s["100yr"]["buildings_damaged"]) == (639, 455)
    assert s["100yr"]["total_loss"] == pytest.approx(26198116, abs=1)
    assert (s["500yr"]["buildings_exposed"], s["500yr"]["buildings_damaged"]) == (1124, 981)
    assert s["500yr"]["total_loss"] == pytest.approx(80810450, abs=1)


def test_feet_coordinate_system_gives_same_answers(world):
    metres = by_event(run(config(world), emit=lambda *a: None)["summary"])
    cfg = config(world)
    cfg["crs"] = "EPSG:2276"
    feet = by_event(run(cfg, emit=lambda *a: None)["summary"])
    for ev in ("10yr", "100yr"):
        for col in ("flooded_acres", "road_miles_flooded", "road_miles_total", "buildings_exposed", "people_exposed"):
            assert math.isclose(feet[ev][col], metres[ev][col], rel_tol=0.01, abs_tol=0.1), (ev, col)


def test_facility_name_uses_filled_field(world):
    g = world / "synthetic.gpkg"
    h = gpd.read_file(g, layer="hospitals")
    h["FAC_NAME"] = None
    h.to_file(g, layer="hospitals2")
    cfg = config(world)
    cfg["layers"]["facilities"] = {"Hospitals": {"path": str(g), "layer": "hospitals2"}}
    res = run(cfg, emit=lambda *a: None)
    import pandas as pd

    fac = pd.read_csv(Path(res["tables"]) / "facilities.csv")
    assert sorted(fac["name"]) == ["Dry General", "Wet General"]


def depth_config(world):
    cfg = config(world)
    cfg["flood"] = {
        "events": [
            {"name": "10yr", "return_period": 10, "source": str(world / "depth_10yr.tif")},
            {"name": "100yr", "return_period": 100, "source": str(world / "depth_100yr.tif")},
        ]
    }
    return cfg


def test_loss_from_depth_rasters(world):
    res = run(depth_config(world), emit=lambda *a: None)
    s = by_event(res["summary"])
    assert s["10yr"]["total_loss"] == WET and s["10yr"]["buildings_damaged"] == 1
    assert s["100yr"]["total_loss"] == 2 * WET and s["100yr"]["buildings_damaged"] == 2
    eal = pd.read_csv(Path(res["tables"]) / "expected_annual_loss.csv").set_index("damage_category")
    expected = 0.09 * (WET + 2 * WET) / 2 + 0.01 * 2 * WET
    assert math.isclose(eal.loc["Total", "expected_annual_loss"], expected, abs_tol=1)
    b = gpd.read_file(res["gpkg"], layer="buildings").sort_values("ID")
    assert list(b["FB_DEPTH_100yr"].fillna(-1)) == [2.0, 2.0, -1]


def test_loss_counts_shallow_water_when_min_depth_is_zero(world):
    cfg = depth_config(world)
    cfg["flood"]["min_depth_ft"] = 0
    s = by_event(run(cfg, emit=lambda *a: None)["summary"])
    assert s["10yr"]["total_loss"] == WET + 2 * DAMP
    assert s["100yr"]["total_loss"] == 2 * WET + DAMP


def test_extent_polygons_give_no_loss(world):
    res = run(config(world), emit=lambda *a: None)
    assert "total_loss" not in res["summary"]


def test_expected_annual_loss_math():
    from freeboard_flood.floods import FloodEvent
    from freeboard_flood.loss import expected_annual

    evs = [FloodEvent("a", 10, None), FloodEvent("b", 100, None), FloodEvent("c", 500, None)]
    eal = expected_annual({"a": np.array([100.0]), "b": np.array([1000.0]), "c": np.array([2000.0])}, evs)
    assert math.isclose(eal[0], 0.09 * 550 + 0.008 * 1500 + 0.002 * 2000)


def test_occupancy_lookup():
    from freeboard_flood.loss import resolve_occtype

    assert resolve_occtype("RES1-1SNB", "S") == "RES1-1SNB"
    assert resolve_occtype("RES1-1SNB-PIER") == "RES1-1SNB"
    assert resolve_occtype("COM1") == "COM1"
    assert resolve_occtype("NOT-A-TYPE") == "RES1-1SNB"


def test_fema_zone_route(world):
    cfg = config(world)
    cfg["flood"] = {"fema_zones": {"path": str(world / "synthetic.gpkg"), "layer": "fema_zones"}}
    res = run(cfg, emit=lambda *a: None)
    s = by_event(res["summary"])
    assert list(res["summary"]["event"]) == ["100yr", "500yr"]
    assert s["100yr"]["buildings_exposed"] == 2 and s["500yr"]["buildings_exposed"] == 3
    assert s["100yr"]["people_exposed"] == 1000 and s["500yr"]["people_exposed"] == 1000 + 480
    assert s["100yr"]["total_loss"] == 2 * WET
    assert pd.isna(s["500yr"]["total_loss"])
    eal = pd.read_csv(Path(res["tables"]) / "expected_annual_loss.csv").set_index("damage_category")
    assert math.isclose(eal.loc["Total", "expected_annual_loss"], 0.01 * 2 * WET, abs_tol=1)


def test_hospital_access(world):
    res = run(config(world), emit=lambda *a: None)
    s = by_event(res["summary"])
    assert s["10yr"]["buildings_cut_off_from_hospital"] == 1
    assert s["100yr"]["buildings_cut_off_from_hospital"] == 2
    assert s["10yr"]["people_cut_off_from_hospital"] == 500
    assert s["100yr"]["people_cut_off_from_hospital"] == 1000
    assert s["10yr"]["hospitals_closed_by_flood"] == 0 and s["100yr"]["hospitals_closed_by_flood"] == 1
    b = gpd.read_file(res["gpkg"], layer="buildings").sort_values("ID")
    assert np.allclose(b["FB_HMI_BASE"], [200 / MILE, 0, 0], atol=0.01)
    assert list(b["FB_HCUT_100yr"]) == [1, 1, 0]


def test_access_skipped_without_hospitals(world):
    cfg = config(world)
    cfg["layers"].pop("facilities")
    res = run(cfg, emit=lambda *a: None)
    assert "buildings_cut_off_from_hospital" not in res["summary"]


def test_fema_water_surface_from_cross_sections(world):
    from shapely.geometry import LineString

    g = world / "synthetic.gpkg"
    z = gpd.read_file(g, layer="fema_zones")
    z.loc[z["FLD_ZONE"] == "AE", "STATIC_BFE"] = -9999.0
    z.to_file(g, layer="fema_riverine")
    gpd.GeoDataFrame(
        {"WSEL_REG": [103.0, 101.0], "LEN_UNIT": ["Feet", "Feet"]},
        geometry=[LineString([(X0, Y0), (X0, Y0 + 1000)]), LineString([(X0 + 500, Y0), (X0 + 500, Y0 + 1000)])],
        crs=CRS,
    ).to_file(g, layer="xs")
    cfg = config(world)
    cfg["flood"] = {
        "fema_zones": {"path": str(g), "layer": "fema_riverine"},
        "fema_wse_lines": {"path": str(g), "layer": "xs"},
    }
    res = run(cfg, emit=lambda *a: None)
    b = gpd.read_file(res["gpkg"], layer="buildings").sort_values("ID")
    assert np.allclose(b["FB_DEPTH_100yr"].to_numpy()[:2], [2.6, 1.8])
    assert pd.isna(b["FB_DEPTH_100yr"].iloc[2])


def _profile_world(world, **extra):
    import rasterio
    from rasterio.transform import from_origin
    from shapely.geometry import LineString

    g = world / "synthetic.gpkg"
    with rasterio.open(
        world / "ground.tif",
        "w",
        driver="GTiff",
        width=100,
        height=100,
        count=1,
        dtype="float32",
        crs=CRS,
        transform=from_origin(X0, Y0 + 1000, 10, 10),
    ) as ds:
        ds.write(np.full((1, 100, 100), 100.0, dtype="float32"))
    attrs = {
        "WSEL_10PCT": [101.5, 101.5],
        "WSEL_2PCT": [102.5, 101.5],
        "WSEL_1PCT": [103.0, 101.0],
        "WSEL_02PCT": [104.0, 102.0],
        "LEN_UNIT": ["Feet", "Feet"],
    }
    attrs.update(extra)
    gpd.GeoDataFrame(
        attrs,
        geometry=[LineString([(X0, Y0), (X0, Y0 + 1000)]), LineString([(X0 + 500, Y0), (X0 + 500, Y0 + 1000)])],
        crs=CRS,
    ).to_file(g, layer="xs_profiles")
    cfg = config(world)
    cfg["flood"] = {
        "fema_zones": {"path": str(g), "layer": "fema_zones"},
        "fema_wse_lines": {"path": str(g), "layer": "xs_profiles"},
        "ground_elevation": str(world / "ground.tif"),
    }
    return cfg


def test_fema_flood_profiles(world):
    res = run(_profile_world(world), emit=lambda *a: None)
    assert list(res["summary"]["event"]) == ["10yr", "50yr", "100yr", "500yr"]
    b = gpd.read_file(res["gpkg"], layer="buildings").sort_values("ID")
    expect = {
        "10yr": [1.5, 1.5, np.nan],
        "50yr": [2.3, 1.9, np.nan],
        "100yr": [2.3, 2.0, np.nan],
        "500yr": [3.6, 2.8, 2.0],
    }
    for ev, depths in expect.items():
        assert np.allclose(b[f"FB_DEPTH_{ev}"], depths, atol=0.05, equal_nan=True), ev
    s = by_event(res["summary"])
    assert s["500yr"]["total_loss"] > s["100yr"]["total_loss"] > s["10yr"]["total_loss"] > 0


def test_fema_flood_profiles_need_ground(world):
    cfg = _profile_world(world)
    cfg["flood"].pop("ground_elevation")
    res = run(cfg, emit=lambda *a: None)
    assert list(res["summary"]["event"]) == ["100yr", "500yr"]
    assert any("ground elevation raster" in w for w in res["warnings"])


def test_fema_profiles_from_long_table(world):
    from shapely.geometry import LineString, box

    from freeboard_flood.femaprofiles import read_profiles

    g = world / "synthetic.gpkg"
    gpd.GeoDataFrame(
        {
            "EVENT_TYP": [
                "10 Percent Chance",
                "1 Percent Chance",
                "1 Percent Chance Future Conditions",
                "0.2 Percent Chance",
            ],
            "WSEL": [30.0, 31.0, 31.5, 32.0],
            "LEN_UNIT": ["Meters"] * 4,
        },
        geometry=[LineString([(X0, Y0), (X0, Y0 + 1000)])] * 4,
        crs=CRS,
    ).to_file(g, layer="l_xs_elev")
    out = read_profiles({"path": str(g), "layer": "l_xs_elev"}, box(X0, Y0, X0 + 1000, Y0 + 1000), CRS, ".")
    assert sorted(out) == [10, 100, 500]
    assert out[100]["WSE_FT"].tolist() == pytest.approx([31.0 * 3.28084])


def test_short_puddle_does_not_close_road(world):
    g = world / "synthetic.gpkg"
    gpd.GeoDataFrame({"E": [1]}, geometry=[sq(590, 0, 610, 1000)], crs=CRS).to_file(g, layer="puddle")
    h = gpd.read_file(g, layer="hospitals")
    h[h["NAME"] == "Dry General"].to_file(g, layer="dry_only")
    cfg = config(world)
    cfg["layers"]["facilities"] = {"Hospitals": {"path": str(g), "layer": "dry_only"}}
    cfg["flood"] = {"events": [{"name": "2yr", "return_period": 2, "source": {"path": str(g), "layer": "puddle"}}]}
    s = by_event(run(cfg, emit=lambda *a: None)["summary"])
    assert s["2yr"]["buildings_cut_off_from_hospital"] == 0
    cfg["access"] = {"min_closure_ft": 0}
    s = by_event(run(cfg, emit=lambda *a: None)["summary"])
    assert s["2yr"]["buildings_cut_off_from_hospital"] == 2


def test_closure_length_sensitivity_table(world):
    g = world / "synthetic.gpkg"
    gpd.GeoDataFrame({"E": [1]}, geometry=[sq(590, 0, 610, 1000)], crs=CRS).to_file(g, layer="puddle")
    h = gpd.read_file(g, layer="hospitals")
    h[h["NAME"] == "Dry General"].to_file(g, layer="dry_only")
    cfg = config(world)
    cfg["layers"]["facilities"] = {"Hospitals": {"path": str(g), "layer": "dry_only"}}
    cfg["flood"] = {"events": [{"name": "2yr", "return_period": 2, "source": {"path": str(g), "layer": "puddle"}}]}
    res = run(cfg, emit=lambda *a: None)
    t = pd.read_csv(Path(res["tables"]) / "access_by_closure_length.csv").set_index("closure_ft")
    assert t.loc[0.0, "buildings_cut_off"] == 2
    assert t.loc[100.0, "buildings_cut_off"] == 0 and t.loc[200.0, "buildings_cut_off"] == 0
    assert t.loc[0.0, "people_cut_off"] > 0


def _creek_world(world, with_stream=True):
    from shapely.geometry import LineString

    g = world / "synthetic.gpkg"
    gpd.GeoDataFrame({"E": [1]}, geometry=[sq(550, 0, 650, 1000)], crs=CRS).to_file(g, layer="creek_flood")
    gpd.GeoDataFrame(
        {"GNIS_NAME": ["Test Creek"], "FTYPE": [460]},
        geometry=[LineString([(X0 + 600, Y0), (X0 + 600, Y0 + 1000)])],
        crs=CRS,
    ).to_file(g, layer="streams")
    h = gpd.read_file(g, layer="hospitals")
    h[h["NAME"] == "Dry General"].to_file(g, layer="dry_only")
    cfg = config(world)
    cfg["layers"]["facilities"] = {"Hospitals": {"path": str(g), "layer": "dry_only"}}
    if with_stream:
        cfg["layers"]["streams"] = {"path": str(g), "layer": "streams"}
    cfg["flood"] = {"events": [{"name": "2yr", "return_period": 2, "source": {"path": str(g), "layer": "creek_flood"}}]}
    return cfg


def test_stream_crossing_counts_as_bridge(world):
    def cut(cfg):
        return by_event(run(cfg, emit=lambda *a: None)["summary"])["2yr"]["buildings_cut_off_from_hospital"]

    assert cut(_creek_world(world, with_stream=False)) == 2
    assert cut(_creek_world(world)) == 0
    cfg = _creek_world(world)
    cfg["access"] = {"bridge_span_ft": 100}
    assert cut(cfg) == 2


def test_fema_zone_edges_give_depth_where_fema_has_none(world):
    import rasterio
    from rasterio.transform import from_origin

    g = world / "synthetic.gpkg"
    z = gpd.read_file(g, layer="fema_zones")
    z["STATIC_BFE"] = -9999.0
    z.to_file(g, layer="approx_zones")
    x = np.arange(100) * 10 + 5

    def near(v, lines):
        return np.min(np.abs(v[:, None] - np.array(lines)), axis=1) < 25

    band = near(x, [0, 500, 900])[None, :] | near(1000 - x, [0, 1000])[:, None]
    with rasterio.open(
        world / "edge_dem.tif",
        "w",
        driver="GTiff",
        width=100,
        height=100,
        count=1,
        dtype="float32",
        crs=CRS,
        transform=from_origin(X0, Y0 + 1000, 10, 10),
    ) as ds:
        ds.write(np.where(band, 103.0, 100.0).astype("float32")[None])
    cfg = config(world)
    cfg["flood"] = {
        "fema_zones": {"path": str(g), "layer": "approx_zones"},
        "ground_elevation": str(world / "edge_dem.tif"),
    }
    res = run(cfg, emit=lambda *a: None)
    b = gpd.read_file(res["gpkg"], layer="buildings").sort_values("ID")
    assert np.allclose(b["FB_DEPTH_100yr"], [3.0, 3.0, np.nan], equal_nan=True)
    assert np.allclose(b["FB_DEPTH_500yr"], [3.0, 3.0, 3.0])
    s = by_event(res["summary"])
    assert s["500yr"]["total_loss"] > s["100yr"]["total_loss"] > 0


def _fake_download(monkeypatch, calls):
    from freeboard_flood import fetch as fetch_module

    def fake(url, bbox, **kwargs):
        calls.append(kwargs.get("label"))
        return gpd.GeoDataFrame(geometry=[], crs="EPSG:4326")

    monkeypatch.setattr(fetch_module, "_arcgis", fake)
    return fetch_module.fetch


def test_download_resumes_where_it_stopped(world, tmp_path, monkeypatch):
    calls = []
    fetch = _fake_download(monkeypatch, calls)
    area = gpd.read_file(world / "synthetic.gpkg", layer="watershed")
    out = tmp_path / "download.gpkg"
    area.to_crs("EPSG:4326").to_file(out, layer="study_area")
    gpd.GeoDataFrame({"NAME": ["Done"]}, geometry=[sq(0, 0, 10, 10)], crs=CRS).to_file(out, layer="hospitals")
    said = []
    counts = fetch(
        str(out), study_area=area, datasets=["hospitals", "schools"], emit=lambda level, text: said.append(text)
    )
    assert counts["hospitals"] == 1
    assert any(t.startswith("Resuming") for t in said)
    assert calls == ["public schools", "private schools"]


def test_download_refuses_a_different_area(world, tmp_path, monkeypatch):
    fetch = _fake_download(monkeypatch, [])
    out = tmp_path / "download.gpkg"
    gpd.GeoDataFrame({"NAME": ["Elsewhere"]}, geometry=[sq(5000, 5000, 6000, 6000)], crs=CRS).to_crs(
        "EPSG:4326"
    ).to_file(out, layer="study_area")
    area = gpd.read_file(world / "synthetic.gpkg", layer="watershed")
    said = []
    with pytest.raises(FreeBoardError, match="different study area"):
        fetch(str(out), study_area=area, datasets=["schools"], emit=lambda level, text: said.append(text))
    assert not any(t.startswith("Resuming") for t in said)


def test_download_refuses_an_unrelated_file(world, tmp_path, monkeypatch):
    fetch = _fake_download(monkeypatch, [])
    out = tmp_path / "other.gpkg"
    gpd.GeoDataFrame({"A": [1]}, geometry=[sq(0, 0, 10, 10)], crs=CRS).to_file(out, layer="something")
    area = gpd.read_file(world / "synthetic.gpkg", layer="watershed")
    with pytest.raises(FreeBoardError, match="isn't an earlier download"):
        fetch(str(out), study_area=area, datasets=["schools"], emit=lambda *a: None)
