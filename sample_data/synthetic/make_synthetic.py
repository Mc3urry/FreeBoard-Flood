import os
import sys

import geopandas as gpd
import numpy as np
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import LineString, Point, box

X0, Y0 = 700000.0, 3630000.0
CRS = "EPSG:32614"
GPKG = "synthetic.gpkg"


def sq(x1, y1, x2, y2):
    return box(X0 + x1, Y0 + y1, X0 + x2, Y0 + y2)


def _depth_tif(path, flooded_to_x):
    cols = np.arange(100)[None, :] * 10
    depth = np.where(cols < flooded_to_x, 2.0, 0.5).repeat(100, axis=0).astype("float32")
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
        nodata=-9999,
    ) as ds:
        ds.write(depth, 1)


def build(folder):
    folder = str(folder)
    os.makedirs(folder, exist_ok=True)
    g = os.path.join(folder, GPKG)
    if os.path.exists(g):
        os.remove(g)
    layers = {
        "watershed": ({"NAME": ["Synthetic Creek", "sliver"]}, [sq(0, 0, 1000, 1000), sq(2000, 2000, 2000.5, 2000.5)]),
        "flood_10yr": ({"EVENT": ["10yr"]}, [sq(0, 0, 200, 1000)]),
        "flood_100yr": ({"EVENT": ["100yr", "100yr"]}, [sq(0, 0, 500, 1000), sq(100, 0, 300, 1000)]),
        "buildings": (
            {
                "ID": [1, 2, 3],
                "OCCTYPE": ["RES1-1SNB"] * 3,
                "VAL_STRUCT": [100000.0] * 3,
                "VAL_CONT": [50000.0] * 3,
                "FOUND_HT": [1.0] * 3,
                "NUM_STORY": [1] * 3,
                "GROUND_ELV": [100.0] * 3,
                "ST_DAMCAT": ["RES"] * 3,
            },
            [Point(X0 + 100, Y0 + 500), Point(X0 + 300, Y0 + 500), Point(X0 + 800, Y0 + 500)],
        ),
        "block_groups": (
            {"GEOID": ["a", "b"], "POP_TOTAL": [1000, 600], "HU_TOTAL": [400, 200]},
            [sq(0, 0, 500, 1000), sq(500, 0, 1000, 1000)],
        ),
        "roads": ({"FULLNAME": ["Main St"]}, [LineString([(X0 + x, Y0 + 500) for x in range(0, 1001, 50)])]),
        "hospitals": ({"NAME": ["Wet General", "Dry General"]}, [Point(X0 + 300, Y0 + 400), Point(X0 + 800, Y0 + 400)]),
        "fema_zones": (
            {
                "FLD_ZONE": ["AE", "X"],
                "ZONE_SUBTY": [None, "0.2 PCT ANNUAL CHANCE FLOOD HAZARD"],
                "SFHA_TF": ["T", "F"],
                "STATIC_BFE": [102.0, -9999.0],
                "DEPTH": [-9999.0, -9999.0],
                "V_DATUM": ["NAVD88", None],
            },
            [sq(0, 0, 500, 1000), sq(500, 0, 900, 1000)],
        ),
    }
    for name, (attrs, geoms) in layers.items():
        gpd.GeoDataFrame(attrs, geometry=geoms, crs=CRS).to_file(g, layer=name)
    _depth_tif(os.path.join(folder, "depth_10yr.tif"), 200)
    _depth_tif(os.path.join(folder, "depth_100yr.tif"), 500)
    return folder


if __name__ == "__main__":
    out = build(sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__)))
    print("Synthetic sample written to", out)
