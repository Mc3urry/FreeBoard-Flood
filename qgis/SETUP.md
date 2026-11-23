# Setting up FreeBoard in QGIS

## 1. Install the libraries

QGIS ships with GDAL and numpy but not geopandas, pyogrio or rasterio (or h5py, which reads
HEC-RAS plan results).

**Windows (OSGeo4W or standalone installer):** open **OSGeo4W Shell** from the Start
menu and run

```
python -m pip install geopandas pyogrio rasterio h5py
```

**macOS / Linux:** install them into the Python that QGIS uses
(QGIS → Plugins → Python Console → `import sys; sys.executable` shows which one).

## 2. Install the plugin

The plugin loads the engine from this repository, so link rather than copy it:

1. Find your QGIS profile folder: **Settings** menu (not the Options dialog) → **User Profiles → Open Active Profile Folder**.
2. Inside it, open `python/plugins/` (create `plugins` if it's missing).
3. Make a folder link named `freeboard` that points to `qgis/freeboard` in this repository.
   On Windows, from PowerShell:
   `New-Item -ItemType Junction -Path "<profile>\python\plugins\freeboard" -Target "<repo>\qgis\freeboard"`
4. Restart QGIS and enable **FreeBoard** in **Plugins → Manage and Install Plugins → Installed**.

## 3. Run it

**Processing Toolbox → FreeBoard** has two algorithms:

* **Download National Data**: a study area layer or HUC-12 codes in, one GeoPackage of national
  layers out (NSI buildings, FEMA flood zones and flood elevations, block groups, roads, streams,
  hospitals, schools). Needs internet.
* **Run Flood Risk Assessment**: choose the flood input type. For depth rasters or extent polygons,
  add the flood layers and type their return periods in the same order, for example
  `10, 50, 100, 500`. For FEMA flood zones, choose the zones layer and the cross-sections / BFE
  lines (`fema_wse_lines` from the download); if the cross-sections carry the flood study's 10-, 50-
  and 500-yr profiles, add a ground elevation raster and each profile runs as its own event. Add
  the downloaded `streams` layer so road-stream crossings count as bridges. For HEC-RAS plan
  results, add the computed plans'
  `ProjectName.pNN.hdf` files and their return periods in the same order, plus the model's terrain
  raster as the ground elevation raster (leave it blank to download USGS 3DEP).

Hover over any input for a description; the panel on the right lists them all.

To check the install, run it on the synthetic Cedar Fork Creek data in `sample_data/synthetic/` and
compare with the expected results in `sample_data/README.md`. Its layers and rasters open already
styled.
