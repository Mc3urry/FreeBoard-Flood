# Setting up FreeBoard in ArcGIS Pro

FreeBoard's engine uses open-source libraries that ArcGIS Pro doesn't ship with
by default (geopandas, pyogrio, rasterio; h5py, which reads HEC-RAS plan results, is already in
Pro). Install them once into a **clone** of
Pro's Python environment; never into the default `arcgispro-py3`.

## 1. Clone the environment

1. In ArcGIS Pro: **Project → Package Manager**.
2. Next to *Active Environment*, click the gear, then **Clone** `arcgispro-py3`.
   Name it `arcgispro-py3-freeboard`.
3. Make the clone active and restart ArcGIS Pro.

## 2. Install the libraries

Close ArcGIS Pro and run `arcgis/install_libs.py` with the **clone's** Python. From PowerShell:

```powershell
cd "$env:LOCALAPPDATA\ESRI\conda\envs\arcgispro-py3-freeboard"   # your clone's name
.\python.exe "<repo>\arcgis\install_libs.py"
```

Use `.\python.exe`, not plain `python`: if Anaconda is also installed (a `(base)` prompt),
plain `python` is Anaconda's. The script ends with **FreeBoard libraries ready**.

Why a script: the libraries have to come from pip, because ArcGIS Pro pins its own Python
and GDAL versions and conda can't find builds of pyogrio or rasterio that fit them
("LibMambaUnsatisfiableError"). The script runs pip while holding every package Pro already
has at its current version, so arcpy keeps the numpy and pandas it was built against. The
pip builds carry their own copy of GDAL and don't touch Pro's.

## 3. Add the toolbox

In the Catalog pane: **Toolboxes → right-click → Add Toolbox**, then pick
`arcgis/FreeBoard.pyt` from this repository. Keep the `.pyt` inside the
repository folder: it loads the `freeboard_flood` engine from the folder above it.

## 4. Run it

The toolbox has two tools:

* **Download National Data**: give a study area layer or HUC-12 codes and an output `.gpkg`.
  It downloads NSI buildings, FEMA flood zones and flood elevations, Census block groups,
  roads, streams, hospitals and schools (needs internet; a 50-square-mile watershed takes 5–15 minutes).
  If a download is interrupted, run it again with the same output and it resumes.
* **Run Flood Risk Assessment**: choose the study area and the flood input (depth rasters,
  extent polygons, FEMA flood zones, or HEC-RAS plan results), add whichever exposure layers you have, and pick an
  output `.gpkg`. Dollar loss and hospital access run when their inputs are there; turn them
  off under *Stages*. Add the downloaded `streams` layer so road-stream crossings count as bridges. Results are added to the map; summary CSVs are written next to the
  GeoPackage.
* For **HEC-RAS plan results**, add one row per event: the return period and the computed plan's
  `ProjectName.pNN.hdf`. Give the model's terrain raster (the `.tif` in its `Terrain` folder) as
  the ground elevation raster to match RAS Mapper exactly, or leave it blank to download USGS 3DEP.
* For **FEMA flood zones**, add the zones and the cross-sections / BFE lines. If the cross-sections
  carry the flood study's 10-, 50- and 500-yr profiles, add a ground elevation raster and each
  profile runs as its own event.

To check the install, run it first on the synthetic Cedar Fork Creek data in `sample_data/synthetic/`
(a few seconds) and compare with the expected results in `sample_data/README.md`. Add the layer files in
`sample_data/synthetic/arcgis_layers/` to see the data with its intended symbology.

## Troubleshooting

| Message | Fix |
|---|---|
| "FreeBoard needs the 'geopandas' library…" | The clone isn't active, or step 2 didn't finish. |
| "Layer 'X' isn't in …" | The layer was renamed or moved; re-add it to the map. |
| "… already exists" | Turn on *Allow geoprocessing tools to overwrite existing datasets*, or pick a new output name. |
| "… is open in the map" | Remove the earlier run's layers from the map, or pick a new output name. |
| "Couldn't download from …" | A national service is busy or offline. Run Download National Data again with the same output; it keeps what it already has. |
