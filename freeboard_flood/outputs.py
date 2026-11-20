import os

import geopandas as gpd
import pandas as pd

from .errors import FreeBoardError


def check_output(path, overwrite):
    folder = os.path.dirname(os.path.abspath(path))
    if not os.path.isdir(folder):
        os.makedirs(folder, exist_ok=True)
    if not path.lower().endswith(".gpkg"):
        raise FreeBoardError("The output must be a GeoPackage file ending in .gpkg.")
    if os.path.exists(path):
        if not overwrite:
            raise FreeBoardError(f"{os.path.basename(path)} already exists. Choose a new name or turn on overwrite.")
        try:
            os.remove(path)
        except PermissionError:
            raise FreeBoardError(
                f"{os.path.basename(path)} is open in another program, probably as layers in your map. "
                "Remove those layers (or close the program using the file), or choose a new output name."
            ) from None


def long_format(layer, events, id_col, keep):
    frames = []
    for ev in events:
        flag = layer[f"FB_EXP_{ev.name}"] == 1 if f"FB_EXP_{ev.name}" in layer else layer["FB_RANK"].between(1, ev.rank)
        sub = layer.loc[flag, [id_col] + keep + ["geometry"]].copy()
        sub["FB_EVENT"] = ev.name
        sub["FB_RANK"] = ev.rank
        frames.append(sub)
    if not frames:
        return None
    return gpd.GeoDataFrame(pd.concat(frames, ignore_index=True), crs=layer.crs)


def write_gpkg(path, layers, log):
    for name, gdf in layers.items():
        if gdf is None or len(gdf) == 0:
            continue
        gdf = gdf.copy()
        seen, dupes = set(), []
        for col in gdf.columns:
            if col.upper() in seen:
                dupes.append(col)
            seen.add(col.upper())
        if dupes:
            log.warning(f"Layer {name}: dropped fields whose names differ only by case: {', '.join(dupes)}")
            gdf = gdf.drop(columns=dupes)
        for col in gdf.columns:
            if gdf[col].dtype == bool:
                gdf[col] = gdf[col].astype(int)
        gdf.to_file(path, layer=name, driver="GPKG", engine="pyogrio")
    log.info(f"Wrote {sum(1 for g in layers.values() if g is not None and len(g))} layers to {path}")


def write_tables(folder, tables, log):
    os.makedirs(folder, exist_ok=True)
    for name, df in tables.items():
        if df is not None and len(df):
            df.to_csv(os.path.join(folder, f"{name}.csv"), index=False)
    log.info(f"Wrote summary tables to {folder}")
