# FreeBoard

Flood exposure, loss, and access for any US watershed, from ArcGIS Pro or QGIS.

Give FreeBoard a study area and one or more flood scenarios. For each event it reports
who and what is in the floodplain, what the flooding would cost, and who loses a dry road
route to a hospital. Results are map layers and tables that open in either program.

| Stage | Question | Output |
|---|---|---|
| 1. Exposure | How many buildings, people, road miles, hospitals and schools are in each event's floodplain? | counts per event, `FB_EXP_*`, `FB_POP_*`, `FB_MI_*` fields |
| 2. Loss | What would each event cost, and what is the expected annual loss? | dollars per event, `FB_DEPTH_*`, `FB_LOSS_*`, `FB_EAL` |
| 3. Access | Who can't reach an open hospital on dry roads, and how much longer is everyone else's trip? | buildings and people cut off, `FB_HMI_*`, `FB_HCUT_*` |

## Who it's for

Floodplain managers, emergency planners and local government GIS staff who need to
repeat a flood risk assessment for a new area, or rerun one when models or data change.

## Two tools

* **Download National Data** gets everything an assessment needs for any US study area
  (a boundary layer or HUC-12 watershed codes): USACE National Structure Inventory buildings,
  FEMA flood zones, 2020 Census block groups, roads, streams, hospitals and schools.
* **Run Flood Risk Assessment** runs the three stages.

Both are in the ArcGIS Pro toolbox and the QGIS plugin, and both call the same Python engine,
so the two programs give the same numbers.

## How it works

1. **Prepare inputs.** Reads the study area, merges it into one shape and drops slivers.
   Works in the local UTM zone by default (or any projected system, in metres or feet), so
   areas and lengths are right anywhere in the US. Finds the fields it needs by name
   (population, occupancy, value, …) and says so when it can't.
2. **Flood events**, by one of four routes:
   * **Depth rasters**, such as HEC-RAS RAS Mapper depth exports: cells at least the minimum
     depth (1 ft by default) count as flooded, and depth at each building is read from the grid.
   * **Flood extent polygons**: used as given. They carry no depth, so Stage 2 is skipped.
   * **FEMA flood zones** (National Flood Hazard Layer): the 1% annual-chance zones (A, AE, AH, AO,
     V, VE) become the 100-yr event and those plus the 0.2% zones the 500-yr event. Depth at a
     building is the zone's base flood elevation minus the ground elevation (from a DEM, or the
     building's NSI ground elevation), or the zone's depth in AO zones. Along streams the 1% water
     surface comes from FEMA cross-sections and BFE lines, interpolated linearly between them (a
     triangulated surface through the lines in the same floodplain). Where FEMA gives no flood
     elevation (approximate A zones, and the 0.2% flood everywhere) and a ground elevation raster is
     given, the ground at the zone's edge stands in for the water surface (the median of the nearest
     edge points, the method FEMA suggests for approximate zones), so the 500-yr event gets depth and
     dollar loss too. On Cedar Fork this estimate is within 0.7–0.9 ft of the true surface on average.
     When the cross-sections also carry the flood study's other profiles (the 10%, 4%, 2% and 0.2%
     annual-chance water surfaces from the Flood Insurance Study, as columns `WSEL_10PCT`,
     `WSEL_4PCT`, `WSEL_2PCT`, `WSEL_1PCT`, `WSEL_02PCT`, or as the FIRM database's `L_XS_Elev`
     table joined to the cross-sections, one row per profile with `EVENT_TYP` and `WSEL`) and a
     ground elevation raster is given, FreeBoard maps every profile: water surface interpolated
     between the cross-sections, minus the DEM, inside the 1% zones (the 0.2% profile also in the
     0.2% zones), never lower than the more frequent profile, with the zone-edge estimate filling
     places the cross-sections don't reach. The resulting depth grids (10-, 25-, 50-, 100- and
     500-yr, whichever the study has) then go through the depth-raster route.
   * **HEC-RAS plan results**: computed 2D plans (`ProjectName.pNN.hdf`) read directly, with no
     RAS Mapper step. FreeBoard draws each plan's maximum water surface the way RAS Mapper's
     "Sloping (Cell Corners)" surface does: a water surface on each side of every face from how
     the two cells connect hydraulically, a plane fitted at each cell corner through the connected
     faces around it, and RAS Mapper's polygon weights inside each cell. Depth = surface − ground,
     on the model's terrain raster or, if none is given, USGS 3DEP downloaded for the model's area.
     Storage areas are filled flat at their maximum water surface. The depth grids then go through
     the depth-raster route. On the White Rock Creek 100-yr plan the
     grid matches RAS Mapper's own depth export on all but 25 of 14.3 million wet cells (mean
     difference 0.000003 ft), and the exposure counts are identical.
3. **Stage 1, exposure.**
   * Buildings and facilities: exposed if they touch the flooded area.
   * People and housing units: areal weighting, a block group's population times the share of its
     area that floods. Block groups that cross the boundary are kept whole.
   * Roads: miles of road inside the flooded area. Overlapping flood polygons are counted once.
4. **Stage 2, dollar loss.** For each building and event where the water at the building is at
   least the minimum depth (the same rule as exposure; set it to 0 to count any water): depth above
   the first floor = depth − foundation height; percent damage to the structure and its contents from the depth-damage
   curve for its occupancy type; loss = percent damage × value. Expected annual loss (EAL) is the
   area under the loss-versus-annual-chance curve: trapezoids between events, plus the rarest
   event's loss for anything rarer. Floods more frequent than the most frequent event add
   nothing, so with only a 100-yr event (the FEMA route without flood profiles) EAL is a floor.
5. **Stage 3, hospital access.** The roads become a network (out to 3 miles past the boundary by
   default). For each event, a road segment (usually one block) is closed when one continuous
   stretch of at least 100 ft of it is in the flood (a setting), and hospitals in the flood are
   treated as closed; the shortest road distance from every building to the nearest
   open hospital is then compared with a dry day. Bridges stay open: roads marked in a `BRIDGE`
   field, or, without one, the 200 ft of road at every place a road crosses a stream (NHD
   flowlines), so only flooded approaches close it. People cut off are estimated by block group:
   population × the share of its buildings cut off. Because the result depends on the closure
   length, access is rerun at 0, 100 and 200 ft and the range is written out.
6. **Outputs.** One GeoPackage with the study area, flood extents and every layer with its `FB_`
   fields (`FB_RANK` = the most frequent event that floods a feature, 0 = never), plus
   `summary_by_event.csv`, `facilities.csv`, `expected_annual_loss.csv` and
   `access_by_closure_length.csv`.

### Limits to keep in mind

* Damage curves and NSI values are averages and replacement-cost estimates, not figures for any one
  building.
* Automatic bridges assume every stream crossing passes the channel; a low-water crossing that
  floods over is missed. Roads are treated as two-way.
* FEMA routes: zone-edge water surfaces are estimates (about a foot of error), and the more
  frequent profiles (10- to 50-yr) have no estimate in approximate A zones, so they are dry there.
* HEC-RAS plans: 1D reaches are not read, and depths on 3DEP differ from the model's own terrain
  where it was modified (channels burned in, structures).

## Running it

**ArcGIS Pro:** see [arcgis/SETUP.md](arcgis/SETUP.md), then add `arcgis/FreeBoard.pyt`.

**QGIS:** see [qgis/SETUP.md](qgis/SETUP.md), then use *Processing Toolbox → FreeBoard*.

**Command line:**

```
python -m freeboard_flood.fetch --huc12 030501030102 --out little_sugar_creek.gpkg
python -m freeboard_flood examples/synthetic_depth.json
```

Every input in both dialogs has a tooltip; the full text is in `freeboard_flood/ui_help.py`.

## Sample data

[`sample_data/`](sample_data/README.md) holds Cedar Fork Creek, a complete synthetic watershed and town
with every kind of input FreeBoard takes and map styles for both programs (use it to check an install
and to try every flood route), the White Rock Creek, Dallas layers used for the regression test, Little Sugar Creek, Charlotte, built entirely from national data, and the
Vermilion River, Lafayette, LA, run straight from a Louisiana Watershed Initiative HEC-RAS model.
Expected results are in its README.

## Repository layout

```
freeboard_flood/   the engine (no arcpy, no QGIS)
  fetch.py           Download National Data
  floods.py          flood routes and depth at buildings
  hecras.py          HEC-RAS plan results to depth grids
  exposure.py        Stage 1
  loss.py            Stage 2, with data/depth_damage.csv
  access.py          Stage 3
arcgis/            ArcGIS Pro Python toolbox and its help files
qgis/freeboard/    QGIS Processing plugin
examples/          JSON run files for the command line
sample_data/       synthetic, White Rock Creek, Little Sugar Creek and Vermilion River inputs
licenses/          licenses of code FreeBoard adapts (rivia, Apache 2.0)
tests/             unit tests and the White Rock Creek regression checks
demo/              figure script, figures and pre-run results for the demo
```

## Environment

Python 3.9+, geopandas, shapely 2, pyogrio, rasterio, pyproj, numpy, pandas; h5py for HEC-RAS
plans (already in ArcGIS Pro); scipy if present (faster routing). No ArcGIS license extensions are needed; the engine doesn't use arcpy.

## Tests

```
python -m pytest tests/                        # exact-answer checks and the synthetic town
python tests/regression_white_rock.py extents  # White Rock Creek, against the published tables
python tests/regression_white_rock.py depth
python tests/regression_white_rock.py hecras   # plan file vs RAS Mapper's depth export, cell by cell
```

## Data sources

All public US government data, downloaded by Download National Data or supplied by the user:

| Data | Source |
|---|---|
| Buildings, values, occupancy, foundation height, ground elevation | USACE National Structure Inventory (NSI) API |
| Flood zones and base flood elevations | FEMA National Flood Hazard Layer |
| Population and housing units | US Census Bureau, 2020 Census block groups (TIGERweb) |
| Roads | US Census Bureau, TIGER/Line roads (TIGERweb) |
| Streams (for bridges) | USGS National Hydrography Dataset flowlines |
| Hospitals | HIFLD Hospitals |
| Schools | NCES EDGE public and private school locations |
| Watershed boundaries | USGS Watershed Boundary Dataset (HUC-12) |
| Flood depth (optional) | HEC-RAS 2D plan results or RAS Mapper depth exports |
| Ground elevation (HEC-RAS and FEMA routes, optional) | USGS 3D Elevation Program (3DEP) |

## Reference code and related work

* **USACE HEC go-consequences** (https://github.com/USACE/go-consequences, MIT license). The
  depth-damage curves in `freeboard_flood/data/depth_damage.csv` are the mean values of its
  `structures/occtypes.json`. FreeBoard's occupancy lookup (occupancy + foundation type, then
  occupancy, then the one-story home default), depth above first floor, and the value adjustment
  for buildings taller than a curve covers follow its `structures/structure.go` and
  `structureprovider/nsi-structure-provider.go`.
* **rivia** by Gyan Basyal, WEST Consultants (https://github.com/gyanz/rivia, Apache License 2.0).
  `freeboard_flood/hecras.py` ports its reproduction of RAS Mapper's water-surface rendering (face
  connectivity, corner planes, polygon weights) to numpy; changes are listed in that file, and
  rivia's license and notice are in `licenses/`.
* **USACE National Structure Inventory API** (https://nsi.sec.usace.army.mil): request format for
  `fetch.py`.
* **PYT-Metadata** by Cody Scott (https://github.com/cody-scott/PYT-Metadata): the `.pyt.xml`
  help-file layout that `arcgis/write_help_xml.py` writes.
* **Esri ArcGIS Pro** documentation on Python toolboxes, and the **QGIS** PyQGIS Processing
  documentation, for the two front ends.
