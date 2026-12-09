# Example figures

Figures from four example runs, and the script that draws them:

| Path | What |
|---|---|
| `figures/little_sugar_creek.png` | Little Sugar Creek, FEMA route: 100-yr loss by building and hospital access |
| `figures/white_rock_creek_hecras.png` | White Rock Creek, HEC-RAS 2D depth grids |
| `figures/white_rock_creek_fema.png` | White Rock Creek, FEMA route, for the comparison |
| `figures/vermilion_river_hecras.png` | Vermilion River, Lafayette LA: run straight from LWI's HEC-RAS plan files, 100-yr |
| `make_figures.py` | Redraws a figure from any results GeoPackage: `python demo/make_figures.py RESULTS.gpkg 100yr "Title" out.png` |

Each figure is drawn from a FreeBoard results GeoPackage; pass one to `make_figures.py` to redraw it.
