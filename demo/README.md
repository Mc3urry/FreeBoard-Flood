# Demo

The demo script (run of show, numbers to quote, fallbacks, likely questions) is the
"FreeBoard Demo Script" doc. This folder holds what it uses:

| Path | What |
|---|---|
| `figures/little_sugar_creek.png` | Little Sugar Creek, FEMA route: 100-yr loss by building and hospital access |
| `figures/white_rock_creek_hecras.png` | White Rock Creek, HEC-RAS 2D depth grids |
| `figures/white_rock_creek_fema.png` | White Rock Creek, FEMA route, for the comparison |
| `figures/vermilion_river_hecras.png` | Vermilion River, Lafayette LA: run straight from LWI's HEC-RAS plan files, 100-yr |
| `results/` | Pre-run GeoPackages and tables for those four runs, to open if a live run fails |
| `make_figures.py` | Redraws a figure from any results GeoPackage: `python demo/make_figures.py RESULTS.gpkg 100yr "Title" out.png` |

The results GeoPackages are git-ignored (20–145 MB each); rebuild them with the runs in `examples/`.
