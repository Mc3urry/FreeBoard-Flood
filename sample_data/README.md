# Sample data

Four datasets for trying FreeBoard and checking that it gives the right answers.

## synthetic/

Cedar Fork Creek, a fictional watershed and town in Lacy County, Texas: a full, realistic data set
for every input FreeBoard takes, built from scratch so it can be shared freely and rebuilt exactly.
It sits in UTM zone 14N on open rangeland, so a basemap under it shows nothing that matches. Use it
to check an install, to learn the tools, and to demo every route without downloading anything.

![Cedar Fork Creek overview](synthetic/overview.png)

**The place.** A 65 km² (16,000-acre) watershed: Cedar Fork Creek and four tributaries in valleys cut
into rolling uplands, with a downtown on the high bank, older gridded neighborhoods reaching down
toward the creek, newer curving subdivisions on higher ground, a mobile home park, a state highway with
commercial and industrial frontage, rural homes and barns, and three hospitals within reach.

| File | Contents |
|---|---|
| `cedar_fork.gpkg` | 20 layers, listed below, with map styles QGIS applies automatically |
| `depth_10yr.tif` … `depth_500yr.tif` | Maximum depth (feet) for the 10-, 25-, 50-, 100- and 500-yr floods, rendered from the HEC-RAS plans the way RAS Mapper exports them |
| `hecras/CedarFork.p01.hdf` … `p05.hdf` | HEC-RAS 2D plan results for the same five floods (18,437 cells of 30 m, SI units, projection recorded) |
| `ground_dem.tif`, `hillshade.tif` | 10 m terrain in meters (like USGS 3DEP) and its hillshade |
| `*.qml` | QGIS styles for the rasters, loaded automatically |
| `arcgis_layers/*.lyrx` | ArcGIS Pro layer files with the same symbology |
| `overview.png` | The map above |
| `make_synthetic.py`, `cedarfork/` | Rebuild everything: `python sample_data/synthetic/make_synthetic.py` (about a minute; needs scipy, h5py and shapely 2.1 or later) |

| Layer | Features | Modeled on |
|---|---|---|
| `study_area` | 1 | USGS Watershed Boundary Dataset (HUC-12) |
| `buildings` | 23,245 | USACE National Structure Inventory: occupancy, foundation type and height, stories, square feet, year built, structure and content value, ground elevation, day and night population, FEMA zone, census block |
| `building_footprints` | 23,245 | Building outlines linked by `fd_id`, for mapping |
| `block_groups` | 56 | 2020 Census block groups (`POP100`, `HU100`, 68,325 people) |
| `roads` | 3,602 | Census TIGER/Line edges, split at intersections, with `BRIDGE` = Y on 39 creek crossings |
| `hospitals`, `schools`, `fire_stations`, `police_stations` | 3, 9, 4, 2 | HIFLD and NCES points with names, addresses, beds and enrollment |
| `fema_zones`, `fema_wse_lines` | 115, 280 | FEMA National Flood Hazard Layer: floodway, Zones AE, A and X, 125 cross-sections with the 10-, 50-, 100- and 500-yr flood profiles (`WSEL_10PCT`, `WSEL_2PCT`, `WSEL_1PCT`, `WSEL_02PCT`), and 155 BFE lines |
| `flood_10yr` … `flood_500yr` | 1 each | Flood extent polygons (depth ≥ 1 ft) |
| `streams`, `city_limits`, `parks`, `hecras_2d_area` | | NHD flowlines and reference layers for maps |

The FEMA map is deliberately an older, lower study than the HEC-RAS model (its 100-yr flood stage,
measured from the creek bed, is 7% lower), as in many real towns, so the two routes disagree in a
realistic way.

**Expected results** (`examples/synthetic_depth.json`; depth at least 1 ft, 100 ft road closure):

| Event | Buildings | People | Road miles | Loss | Buildings cut off from a hospital |
|---|---|---|---|---|---|
| 10-yr | 7 | 2,849 | 7.9 | $1.7M | 27 |
| 25-yr | 252 | 4,071 | 12.7 | $7.3M | 273 |
| 50-yr | 456 | 4,959 | 16.0 | $23.3M | 476 |
| 100-yr | 641 | 5,744 | 19.0 | $41.5M | 667 |
| 500-yr | 1,084 | 7,179 | 24.4 | $103.6M | 1,041 |

Expected annual loss $1.69M per year. Lamar Middle School is in the 50-yr floodplain; no hospital
floods. The HEC-RAS route (`synthetic_hecras.json`) gives the same numbers, the extent polygons
(`synthetic_extents.json`) the same exposure and access. People exposed comes from areal weighting
of block groups, so it counts everyone in a block group's flooded share of land, not only the 641
flooded buildings.

**FEMA route** (`examples/synthetic_fema.json`): the cross-sections carry the flood study's four
profiles, so FreeBoard maps a depth grid for each from `ground_dem.tif`:

| Event | Buildings | Loss | Buildings cut off from a hospital |
|---|---|---|---|
| 10-yr | 33 | $2.6M | 39 |
| 50-yr | 267 | $12.5M | 268 |
| 100-yr | 409 | $25.1M | 437 |
| 500-yr | 887 | $81.6M | 875 |

Expected annual loss $1.38M per year. About 130 acres of approximate A zone and 190 acres of the
0.2% zone lie beyond the cross-sections; there the ground at the zone edge stands in for the water
surface. With only the 1% elevations (drop the `WSEL_` columns), the FEMA route falls back to the
zones: 639 buildings in the 1% zones, 455 damaged, $26.2M; 1,124 in the 1% and 0.2% zones, 981
damaged, $80.8M (depth from the zone edges). Leave out the ground elevation raster too and the
500-yr has exposure only.

To try it in ArcGIS Pro or QGIS, add the layers and run the tool with:
* Study area: `study_area`
* Flood input: the five `depth_*.tif` grids (return periods 10, 25, 50, 100, 500); or the `flood_*yr`
  layers; or FEMA flood zones with `fema_zones`, `fema_wse_lines` and `ground_dem.tif` (meters); or
  HEC-RAS plan results with the five `.hdf` files and `ground_dem.tif` (meters)
* Buildings `buildings`, block groups `block_groups`, roads `roads`, facilities `hospitals`, `schools`,
  `fire_stations`, `police_stations`

In QGIS the GeoPackage layers and rasters open already styled. In ArcGIS Pro, add the `.lyrx` files
from `arcgis_layers/` (or use *Apply Symbology From Layer* with one of them on a layer you already added).

The unit tests use a separate 1 km square in `tests/square_world.py` whose answers can be checked
by hand.

## white_rock_creek/

White Rock Creek, Dallas, TX: about 110,000 buildings, with HEC-RAS 2D depth grids for the 10-,
50-, 100- and 500-yr floods. Used as the regression test (`tests/regression_white_rock.py`).

| File | Contents |
|---|---|
| `wrc_base_layers.gpkg` | `FC_Watershed_Boundary`, `FC_Buildings_WS`, `FC_BlockGroups_WS`, `FC_Roads_WS`, `FC_Hospitals_WS`, `FC_Schools_WS`, `FC_FireStations_WS`, `FC_PoliceStations_WS` |
| `wrc_flood_extents_10_50yr.gpkg` | `FloodExtent_10yr`, `FloodExtent_50yr` (HEC-RAS 2D, depth ≥ 1 ft) |
| `wrc_flood_extents_100_500yr.gpkg` | `FloodExtent_100yr`, `FloodExtent_500yr` |
| `wrc_national.gpkg` | From Download National Data: NSI `buildings` (with values, for loss), `roads` and `hospitals` to 3 mi past the boundary (for access), `fema_zones`, `fema_wse_lines`, and NHD `streams` (not used by the regression runs) |

The four HEC-RAS depth grids (about 180 MB each) are not in this folder;
`examples/white_rock_creek_depth.json` reads them from
`../WhiteRock_source/Data/GIS/BaseData/`.

**Expected 100-yr exposure** (original layers): 3,763 of 110,168 buildings, 69,913 people, 398.4
road miles, 2 of 11 hospitals, 4 of 101 schools.

**HEC-RAS plan route** (`examples/white_rock_creek_hecras.json`, and
`python tests/regression_white_rock.py hecras`): reads the 100-yr plan file
`../WhiteRock_source/Data/HECRAS/WhiteRock_FloodRisk.p03.hdf` with the model's terrain. The depth
grid matches RAS Mapper's depth export of the same plan on all but 25 of 14.3 million wet cells,
and the exposure is the same as running that export through the depth route: 3,875 buildings,
70,750 people, 401.9 road miles. (This plan file doesn't record its projection, so FreeBoard takes
it from the terrain raster.)

**All three stages** (`examples/white_rock_creek_full.json`: HEC-RAS depth grids, NSI buildings,
TIGER roads and HIFLD hospitals to 3 mi): 100-yr loss $1.00B, expected annual loss $70.7M per
year over the four events. This model puts at least 1 ft of water on 23% of the road network, so
hospital access is near-total loss of dry routes; on FEMA zones the same watershed has 4,914
buildings cut off.

## little_sugar_creek/

Little Sugar Creek, Charlotte, NC (HUC-12 030501030102), built entirely from national data with
Download National Data. There is no HEC-RAS model here, so it runs on the FEMA route. Rebuild it
with

```
python -m freeboard_flood.fetch --huc12 030501030102 --out sample_data/little_sugar_creek/little_sugar_creek.gpkg
```

| Layer | Features | Source |
|---|---|---|
| `study_area` | 1 (32,648 acres) | USGS Watershed Boundary Dataset |
| `buildings` | 58,099 | USACE National Structure Inventory |
| `block_groups` | 188 | 2020 Census |
| `fema_zones` | 6,697 | FEMA National Flood Hazard Layer |
| `fema_wse_lines` | 5,407 | FEMA cross-sections (1,979) and BFE lines (3,428) |
| `roads` | 10,550 | Census TIGER/Line, to 3 mi past the boundary |
| `streams` | 2,816 | USGS NHD flowlines, same reach (for bridges) |
| `hospitals` | 6 | HIFLD, same reach |
| `schools` | 60 | NCES |

Run it with `python -m freeboard_flood examples/little_sugar_creek_fema.json` (about 1 minute). The
Mecklenburg County flood map shows no separate 0.2% annual-chance zone along Little Sugar Creek,
so the 500-yr results repeat the 100-yr ones.

**Expected 100-yr results:** 842 of 58,099 buildings and 14,128 people in the floodplain; 594
buildings damaged, $166.2M; expected annual loss $1.66M per year (a floor: FEMA gives the 100-yr
flood elevation only); 955 buildings (about 3,300 people) without a dry road to a hospital, with
the 2,259 road-stream crossings kept open as bridges (1,088 at a 0 ft closure length, 832 at 200 ft).

## vermilion_river/

The HEC-RAS plan route on someone else's model: the Louisiana Watershed Initiative (LWI) HEC-RAS 2D
model of the Isaac Verot Coulee, Darby Coulee and Bayou Parc Perdu area of the Vermilion River,
Lafayette, LA (48 square miles, 35,339 cells, Louisiana South State Plane feet). Its three plans are
24-hour NOAA Atlas 14 design storms run as rain on the grid. No RAS Mapper step and no model terrain:
FreeBoard reads the plan files and downloads USGS 3DEP ground itself.

| File | Contents |
|---|---|
| `VE.p10.hdf`, `VE.p13.hdf`, `VE.p15.hdf` | Computed plans `24HR_A14_Nested_010yr`, `_100yr`, `_500yr` (about 80 MB each), from LWI's public model data |
| `vermilion_river.gpkg` | `study_area` (the model's 2D flow area) and Download National Data layers for it: 19,607 NSI buildings, 78 block groups, roads, streams and 4 hospitals to 3 mi past the boundary, 7 schools, FEMA zones and flood elevations |

Run it with `python -m freeboard_flood examples/vermilion_river_hecras.json` (about 1 minute,
including the 3DEP download).

**Expected results** (depth at least 1 ft):

| Event | Flooded acres | Buildings | People | Road miles | Loss | Buildings cut off |
|---|---|---|---|---|---|---|
| 10-yr | 3,028 | 121 | 1,690 | 8.8 | $15.3M | 567 |
| 100-yr | 3,179 | 125 | 1,979 | 10.8 | $15.8M | 1,129 |
| 500-yr | 3,262 | 129 | 2,162 | 12.4 | $16.2M | 1,431 |

Expected annual loss $1.56M per year. On the FEMA route the same area has 4,519 buildings in the 1%
zones and a $123.6M 100-yr loss: across this flat ground FEMA's 1% zones cover about 9,000 acres,
almost three times what these design storms put 1 ft of water on. The two describe different
things (a regulatory floodplain against one modeled storm), which is why FreeBoard takes either.

These files are too large for a normal Git commit, so `.gitignore` leaves the White Rock Creek,
Little Sugar Creek and Vermilion River data out; the synthetic data ships with the code. Publish them as a zip on a GitHub release if
others need them.
