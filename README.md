# FreeBoard

Flood exposure, loss and hospital access for any US watershed, from ArcGIS Pro, QGIS or the
command line.

Give FreeBoard a study area and one or more flood scenarios. For each event it reports who and
what is in the floodplain, what the flooding would cost, and who loses a dry road route to a
hospital. Results are map layers and tables that open in either program.

![Little Sugar Creek, Charlotte NC: 100-yr loss by building and hospital access](demo/figures/little_sugar_creek.png)

| Stage | Question | Output |
|---|---|---|
| 1. Exposure | How many buildings, people, road miles, hospitals and schools are in each event's floodplain? | counts per event; `FB_EXP_*`, `FB_POP_*`, `FB_MI_*` fields |
| 2. Loss | What would each event cost, and what is the expected annual loss? | dollars per event; `FB_DEPTH_*`, `FB_LOSS_*`, `FB_EAL` fields |
| 3. Access | Who can't reach an open hospital on dry roads, and how much longer is everyone else's trip? | buildings and people cut off; `FB_HMI_*`, `FB_HCUT_*` fields |

## Contents

- [Who it's for](#who-its-for)
- [Quick start](#quick-start)
- [The two tools](#the-two-tools)
- [Screenshots](#screenshots)
- [How it works](#how-it-works)
- [Limits](#limits)
- [Sample data](#sample-data)
- [Repository layout](#repository-layout)
- [Tests](#tests)
- [Data sources](#data-sources)
- [Reference code and related work](#reference-code-and-related-work)
- [License](#license)

## Who it's for

Floodplain managers, emergency planners and local government GIS staff who need to repeat a
flood risk assessment for a new area, or rerun one when models or data change.

## Quick start

With Python 3.9 or later:

```
pip install -e .
python -m freeboard_flood examples/synthetic_depth.json
```

This runs all three stages on Cedar Fork Creek, the synthetic watershed that ships with the
code, in a few seconds. Results go to `outputs/`.

- **ArcGIS Pro:** follow [arcgis/SETUP.md](arcgis/SETUP.md), then add `arcgis/FreeBoard.pyt`.
- **QGIS:** follow [qgis/SETUP.md](qgis/SETUP.md), then open *Processing Toolbox → FreeBoard*.
- **Any US watershed:** download its data, then point a run file in `examples/` at it:

  ```
  python -m freeboard_flood.fetch --huc12 030501030102 --out little_sugar_creek.gpkg
  ```

Every input in both dialogs has a tooltip; the full text is in `freeboard_flood/ui_help.py`.
The engine doesn't use arcpy, so no ArcGIS license extensions are needed.

## The two tools

- **Download National Data** gets everything an assessment needs for any US study area (a
  boundary layer or HUC-12 watershed codes): National Structure Inventory buildings, FEMA flood
  zones and flood elevations, 2020 Census block groups, roads, streams, hospitals and schools.
- **Run Flood Risk Assessment** runs the three stages.

Both are in the ArcGIS Pro toolbox and the QGIS plugin, and both call the same Python engine, so
the two programs give the same numbers.

## Screenshots

From QGIS 3.44. The ArcGIS Pro toolbox has the same dialogs and inputs. All images are in
[`docs/screenshots/`](docs/screenshots/).

**Download National Data** for Little Sugar Creek, Charlotte (HUC-12 `030501030102`):

![Download National Data dialog in QGIS](docs/screenshots/qgis-download-national-data.png)

![Choosing which national data sets to download](docs/screenshots/qgis-download-datasets.png)

The downloaded layers (study area, streams, schools, roads, hospitals, FEMA flood zones,
buildings and block groups), opened in ArcGIS Pro:

![Little Sugar Creek layers from Download National Data](docs/screenshots/little-sugar-creek-download.png)

**Run Flood Risk Assessment** on Cedar Fork Creek with five HEC-RAS plans (10- to 500-yr):

![Run Flood Risk Assessment dialog in QGIS with HEC-RAS plan results](docs/screenshots/qgis-run-flood-risk-assessment.png)

<details>
<summary>Run log: flood events, exposure, dollar loss and hospital access</summary>

![Run log: flood events and Stage 1 exposure](docs/screenshots/qgis-hecras-log-exposure.png)

![Run log: Stage 2 dollar loss and Stage 3 hospital access](docs/screenshots/qgis-hecras-log-loss-access.png)

</details>

<details>
<summary>Attribute tables: each input layer keeps its own fields and gains FB_ fields per event</summary>

![Schools with FB_EXP fields for each event](docs/screenshots/qgis-schools-results.png)

![Schools layer's own attributes](docs/screenshots/qgis-schools-attributes.png)

</details>

The output GeoPackage from QGIS, opened in ArcGIS Pro:

![Cedar Fork Creek results from QGIS shown in ArcGIS Pro](docs/screenshots/cedar-fork-qgis-results.png)

## How it works

### 1. Inputs

FreeBoard reads the study area, merges it into one shape and drops slivers. It works in the
local UTM zone by default (or any projected system, in metres or feet), so areas and lengths are
right anywhere in the US. It finds the fields it needs by name (population, occupancy, value, …)
and says so when it can't.

### 2. Flood events

Floods come in by one of four routes.

**Depth rasters**, such as HEC-RAS RAS Mapper depth exports. Cells at least the minimum depth
(1 ft by default) count as flooded, and depth at each building is read from the grid.

**Flood extent polygons**, used as given. They carry no depth, so Stage 2 is skipped.

**FEMA flood zones** (National Flood Hazard Layer):

- The 1% annual-chance zones (A, AE, AH, AO, V, VE) are the 100-yr event; those plus the 0.2%
  zones are the 500-yr event.
- Depth = water surface − ground. The ground comes from a DEM or the building's NSI ground
  elevation. The water surface is the zone's base flood elevation, the AO zone's depth, or, along
  streams, a linear interpolation between FEMA cross-sections and BFE lines in the same
  floodplain.
- Where FEMA gives no flood elevation (approximate A zones, and the 0.2% flood everywhere) and a
  DEM is given, the ground at the zone's edge stands in for the water surface: the median of the
  nearest edge points, the method FEMA suggests for approximate zones. This gives the 500-yr
  event depth and dollar loss too. On Cedar Fork the estimate is within 0.7–0.9 ft of the true
  surface on average.
- **Flood profiles.** When the cross-sections also carry the Flood Insurance Study's other
  profiles and a DEM is given, FreeBoard maps every profile as its own event (10-, 25-, 50-,
  100- and 500-yr, whichever the study has). The profiles can be columns (`WSEL_10PCT`,
  `WSEL_4PCT`, `WSEL_2PCT`, `WSEL_1PCT`, `WSEL_02PCT`) or the FIRM database's `L_XS_Elev` table
  joined one row per profile (`EVENT_TYP`, `WSEL`). Each profile's water surface is interpolated
  between the cross-sections and differenced from the DEM inside the 1% zones (the 0.2% profile
  also in the 0.2% zones). A rarer flood is never lower than a more frequent one, and the
  zone-edge estimate fills places the cross-sections don't reach. The depth grids then go
  through the depth-raster route.

**HEC-RAS plan results.** Computed 2D plans (`ProjectName.pNN.hdf`) are read directly, with no
RAS Mapper step:

- FreeBoard draws each plan's maximum water surface the way RAS Mapper's "Sloping (Cell
  Corners)" surface does: a water surface on each side of every face from how the two cells
  connect hydraulically, a plane fitted at each cell corner through the connected faces around
  it, and RAS Mapper's polygon weights inside each cell.
- Storage areas are filled flat at their maximum water surface.
- Depth = surface − ground, on the model's terrain raster or, if none is given, USGS 3DEP
  downloaded for the model's area. The depth grids then go through the depth-raster route.
- On the White Rock Creek 100-yr plan the grid matches RAS Mapper's own depth export on all but
  25 of 14.3 million wet cells (mean difference 0.000003 ft), and the exposure counts are
  identical.

### 3. Stage 1, exposure

- **Buildings and facilities** are exposed if they touch the flooded area.
- **People and housing units** come from areal weighting: a block group's population times the
  share of its area that floods. Block groups that cross the boundary are kept whole.
- **Roads:** miles of road inside the flooded area. Overlapping flood polygons are counted once.

### 4. Stage 2, dollar loss

For each building and event where the water at the building is at least the minimum depth (the
same rule as exposure; set it to 0 to count any water):

- depth above the first floor = depth − foundation height;
- percent damage to the structure and its contents comes from the depth-damage curve for its
  occupancy type;
- loss = percent damage × value.

Expected annual loss (EAL) is the area under the loss-versus-annual-chance curve: trapezoids
between events, plus the rarest event's loss for anything rarer. Floods more frequent than the
most frequent event add nothing, so with only a 100-yr event (the FEMA route without a DEM) EAL
is a floor.

### 5. Stage 3, hospital access

- The roads become a network, out to 3 miles past the boundary by default.
- For each event, a road segment (usually one block) closes when one continuous stretch of at
  least 100 ft of it is flooded (a setting). Hospitals in the flood are closed.
- Bridges stay open: roads marked in a `BRIDGE` field or, without one, the 200 ft of road at
  every stream crossing (NHD flowlines), so only flooded approaches close the road.
- The shortest road distance from every building to the nearest open hospital is compared with
  a dry day. People cut off are estimated by block group: population × the share of its
  buildings cut off.
- The answer depends on the closure length, so access is also rerun at 0, 100 and 200 ft and the
  range is written out.

### 6. Outputs

One GeoPackage with the study area, flood extents and every input layer with its `FB_` fields
(`FB_RANK` = the most frequent event that floods a feature, 0 = never), plus four tables:
`summary_by_event.csv`, `facilities.csv`, `expected_annual_loss.csv` and
`access_by_closure_length.csv`.

## Limits

- Damage curves and NSI values are averages and replacement-cost estimates, not figures for any
  one building.
- Automatic bridges assume every stream crossing passes the channel, so a low-water crossing that
  floods over is missed. Roads are treated as two-way.
- FEMA routes: zone-edge water surfaces are estimates (about a foot of error), and the more
  frequent profiles (10- to 50-yr) have no estimate in approximate A zones, so they are dry
  there.
- HEC-RAS plans: 1D reaches are not read, and depths on 3DEP differ from the model's own terrain
  where that terrain was modified (channels burned in, structures).

## Sample data

[`sample_data/README.md`](sample_data/README.md) describes each data set and its expected
results.

- **Cedar Fork Creek** (in this repository): a complete synthetic watershed and town with every
  kind of input FreeBoard takes, and map styles for both programs. Use it to check an install
  and to try every flood route.
- **White Rock Creek, Dallas**: the regression test data.
- **Little Sugar Creek, Charlotte**: built entirely with Download National Data.
- **Vermilion River, Lafayette, LA**: run straight from a Louisiana Watershed Initiative HEC-RAS
  model.

The last three are too large for a normal Git commit, so they are not in this repository. Little
Sugar Creek can be rebuilt with the `fetch` command above.

## Repository layout

```
freeboard_flood/     the engine (no arcpy, no QGIS)
  run.py               runs the three stages from a run file
  fetch.py             Download National Data
  prepare.py           study area, coordinate system, layer loading
  floods.py            flood routes and depth at buildings
  femaprofiles.py      FEMA flood profiles and zone-edge water surfaces
  hecras.py            HEC-RAS plan results to depth grids
  exposure.py          Stage 1
  loss.py              Stage 2, with data/depth_damage.csv
  access.py            Stage 3
  ui_help.py           tooltip text for both tools
arcgis/              ArcGIS Pro Python toolbox and its help files
qgis/freeboard/      QGIS Processing plugin
examples/            JSON run files for the command line
sample_data/         Cedar Fork Creek and its generator; notes on the other data sets
tests/               unit tests and the White Rock Creek regression checks
demo/                figure script and example figures
docs/screenshots/    QGIS and ArcGIS Pro screenshots for this README (not needed to run)
licenses/            licenses of code FreeBoard adapts (rivia, Apache 2.0)
```

Requirements: Python 3.9+ with geopandas, shapely 2, pyogrio, rasterio, pyproj, numpy and
pandas; h5py for HEC-RAS plans (already in ArcGIS Pro; 3.15.1 in QGIS, see qgis/SETUP.md); scipy if present (faster routing, and
needed for the FEMA zone-edge estimate).

## Tests

```
python -m pytest tests/                        # exact-answer checks and the synthetic town
python tests/regression_white_rock.py extents  # White Rock Creek, against its expected results
python tests/regression_white_rock.py depth
python tests/regression_white_rock.py hecras   # plan file vs RAS Mapper's depth export, cell by cell
```

The pytest suite runs on what is in this repository. The White Rock Creek regression checks need
the White Rock Creek data.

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

- **USACE HEC go-consequences** ([github.com/USACE/go-consequences](https://github.com/USACE/go-consequences),
  MIT license). The depth-damage curves in `freeboard_flood/data/depth_damage.csv` are the mean
  values of its `structures/occtypes.json`. FreeBoard's occupancy lookup (occupancy + foundation
  type, then occupancy, then the one-story home default), depth above first floor, and the value
  adjustment for buildings taller than a curve covers follow its `structures/structure.go` and
  `structureprovider/nsi-structure-provider.go`.
- **rivia** by Gyan Basyal, WEST Consultants ([github.com/gyanz/rivia](https://github.com/gyanz/rivia),
  Apache License 2.0). `freeboard_flood/hecras.py` ports its reproduction of RAS Mapper's
  water-surface rendering (face connectivity, corner planes, polygon weights) to numpy; the
  changes are listed in that file, and rivia's license and notice are in `licenses/`. Its
  documentation also gave the HDF layout of storage areas.
- **USACE National Structure Inventory API** ([nsi.sec.usace.army.mil](https://nsi.sec.usace.army.mil)):
  request format for `fetch.py`.
- **PYT-Metadata** by Cody Scott ([github.com/cody-scott/PYT-Metadata](https://github.com/cody-scott/PYT-Metadata)):
  the `.pyt.xml` help-file layout that `arcgis/write_help_xml.py` writes.
- **Esri ArcGIS Pro** documentation on Python toolboxes, and the **QGIS** PyQGIS Processing
  documentation, for the two front ends.

## License

MIT; see [LICENSE](LICENSE). `freeboard_flood/hecras.py` includes code adapted from rivia under the
Apache License 2.0; its license and notice are in `licenses/`.
