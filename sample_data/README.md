# Sample data

Four datasets for trying FreeBoard and checking that it gives the right answers.

## synthetic/

A 1 km × 1 km square watershed in UTM zone 14N where every answer can be worked out by
hand. Small enough to run in a few seconds, so use it to check that the toolbox or plugin
works before running a real watershed.

| File | Contents |
|---|---|
| `synthetic.gpkg` | `watershed`, `flood_10yr`, `flood_100yr`, `fema_zones`, `buildings`, `block_groups`, `roads`, `hospitals` |
| `depth_10yr.tif`, `depth_100yr.tif` | The same two floods as depth grids, in feet: 2 ft inside the flood, 0.5 ft outside |
| `make_synthetic.py` | Rebuilds the files above. The unit tests use it too |

The three buildings are one-story homes without basements (NSI occupancy `RES1-1SNB`) worth
$100,000 plus $50,000 contents, first floor 1 ft above ground. The watershed layer includes a
tiny sliver polygon on purpose, so a run should warn that it was dropped. `flood_100yr` is two
overlapping polygons on purpose, so the overlap must be counted once.

**Stage 1, exposure** (extent polygons or depth grids, minimum depth 1 ft):

| Event | Buildings | People | Housing units | Road miles | Hospitals | Flooded acres |
|---|---|---|---|---|---|---|
| 10-yr | 1 of 3 | 400 of 1,600 | 160 | 0.1 | 0 of 2 | 49.4 |
| 100-yr | 2 of 3 | 1,000 of 1,600 | 400 | 0.3 | 1 of 2 | 123.6 |

**Stage 2, loss** (depth grids). Loss counts water at least the minimum depth (1 ft), like
exposure. Two feet of water is 1 ft above the floor: 23.3% structure and 13.3% contents damage,
$29,950 per building. The 0.5 ft cells don't count (with minimum depth 0 they would: 7.95% and
5.25% damage, $10,575 each).

| Event | Buildings damaged | Total loss |
|---|---|---|
| 10-yr | 1 | $29,950 |
| 100-yr | 2 | $59,900 |

Expected annual loss: 0.09 × ($29,950 + $59,900) / 2 + 0.01 × $59,900 = **$4,642 per year**.

**Stage 3, hospital access.** Main St runs along y = 500 m. Wet General sits by the road at
x = 300 m and Dry General at x = 800 m.

| Event | Buildings cut off | People cut off | Hospitals flooded |
|---|---|---|---|
| 10-yr | 1 (the building at x = 100 m) | 500 | 0 |
| 100-yr | 2 | 1,000 | 1 (Wet General) |

**FEMA route** (`fema_zones`: zone AE with base flood elevation 102 ft over x 0–500, a 0.2% zone
over x 500–900; ground at 100 ft): 100-yr 2 buildings and 1,000 people exposed, 2 ft of water,
$59,900 loss; 500-yr 3 buildings and 1,480 people exposed; expected annual loss $599 per year.

To try it in ArcGIS Pro or QGIS, add the layers to a map and run the tool with:
* Study area: `watershed`
* Flood layers: `flood_10yr`, `flood_100yr` (or the two depth grids), return periods `10, 100`;
  or flood input type FEMA flood zones with `fema_zones`
* Buildings `buildings`, block groups `block_groups`, roads `roads`, hospitals `hospitals`

From the command line: `python -m freeboard_flood examples/synthetic_depth.json`
(or `synthetic_extents.json`, `synthetic_fema.json`).

## white_rock_creek/

White Rock Creek, Dallas, TX: about 110,000 buildings, with HEC-RAS 2D depth grids for the 10-,
50-, 100- and 500-yr floods. Used as the regression test (`tests/regression_white_rock.py`).

| File | Contents |
|---|---|
| `wrc_base_layers.gpkg` | `FC_Watershed_Boundary`, `FC_Buildings_WS`, `FC_BlockGroups_WS`, `FC_Roads_WS`, `FC_Hospitals_WS`, `FC_Schools_WS`, `FC_FireStations_WS`, `FC_PoliceStations_WS` |
| `wrc_flood_extents_10_50yr.gpkg` | `FloodExtent_10yr`, `FloodExtent_50yr` (HEC-RAS 2D, depth ≥ 1 ft) |
| `wrc_flood_extents_100_500yr.gpkg` | `FloodExtent_100yr`, `FloodExtent_500yr` |
| `wrc_national.gpkg` | From Download National Data: NSI `buildings` (with values, for loss), `roads` and `hospitals` to 3 mi past the boundary (for access), `fema_zones`, `fema_wse_lines` |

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
| `hospitals` | 6 | HIFLD, same reach |
| `schools` | 60 | NCES |

Run it with `python -m freeboard_flood examples/little_sugar_creek_fema.json` (about 25 s). The
Mecklenburg County flood map shows no separate 0.2% annual-chance zone along Little Sugar Creek,
so the 500-yr results repeat the 100-yr ones.

**Expected 100-yr results:** 842 of 58,099 buildings and 14,128 people in the floodplain; 591
buildings damaged, $163.8M; expected annual loss $1.64M per year (a floor: FEMA gives the 100-yr
flood elevation only); 1,078 buildings (about 4,900 people) without a dry road to a hospital.

## vermilion_river/

The HEC-RAS plan route on someone else's model: the Louisiana Watershed Initiative (LWI) HEC-RAS 2D
model of the Isaac Verot Coulee, Darby Coulee and Bayou Parc Perdu area of the Vermilion River,
Lafayette, LA (48 square miles, 35,339 cells, Louisiana South State Plane feet). Its three plans are
24-hour NOAA Atlas 14 design storms run as rain on the grid. No RAS Mapper step and no model terrain:
FreeBoard reads the plan files and downloads USGS 3DEP ground itself.

| File | Contents |
|---|---|
| `VE.p10.hdf`, `VE.p13.hdf`, `VE.p15.hdf` | Computed plans `24HR_A14_Nested_010yr`, `_100yr`, `_500yr` (about 80 MB each), from LWI's public model data |
| `vermilion_river.gpkg` | `study_area` (the model's 2D flow area) and Download National Data layers for it: 19,607 NSI buildings, 78 block groups, roads and 4 hospitals to 3 mi past the boundary, 7 schools, FEMA zones and flood elevations |

Run it with `python -m freeboard_flood examples/vermilion_river_hecras.json` (about 1 minute,
including the 3DEP download).

**Expected results** (depth at least 1 ft):

| Event | Flooded acres | Buildings | People | Road miles | Loss | Buildings cut off |
|---|---|---|---|---|---|---|
| 10-yr | 3,028 | 121 | 1,690 | 8.8 | $15.3M | 580 |
| 100-yr | 3,179 | 125 | 1,979 | 10.8 | $15.8M | 1,141 |
| 500-yr | 3,262 | 129 | 2,162 | 12.4 | $16.2M | 1,447 |

Expected annual loss $1.56M per year. On the FEMA route the same area has 4,519 buildings in the 1%
zones and a $134.6M 100-yr loss: across this flat ground FEMA's 1% zones cover about 9,000 acres,
almost three times what these design storms put 1 ft of water on. The two describe different
things (a regulatory floodplain against one modeled storm), which is why FreeBoard takes either.

These files are too large for a normal Git commit, so `.gitignore` leaves the White Rock Creek,
Little Sugar Creek and Vermilion River data out. Publish them as a zip on a GitHub release if
others need them.
