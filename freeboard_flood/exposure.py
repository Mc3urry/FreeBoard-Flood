import numpy as np
import pandas as pd
import shapely

from .prepare import metres_per_unit, to_miles


def _hits(geoms, extent):
    hit = np.zeros(len(geoms), dtype=bool)
    if len(geoms) == 0 or len(extent) == 0:
        return hit
    tree = shapely.STRtree(extent.geometry.values)
    idx, _ = tree.query(np.asarray(geoms), predicate="intersects")
    hit[np.unique(idx)] = True
    return hit


def _measure_inside(geoms, extent, measure):
    out = np.zeros(len(geoms))
    grid = 0.001 / metres_per_unit(extent.crs) if extent.crs is not None else 0.001
    if len(geoms) == 0 or len(extent) == 0:
        return out
    ext = extent.geometry.values
    tree = shapely.STRtree(ext)
    g = np.asarray(geoms)
    a_idx, b_idx = tree.query(g, predicate="intersects")
    if len(a_idx) == 0:
        return out
    pieces = shapely.intersection(g[a_idx], ext[b_idx])
    order = np.argsort(a_idx, kind="stable")
    a_sorted, pieces = a_idx[order], pieces[order]
    starts = np.flatnonzero(np.r_[True, a_sorted[1:] != a_sorted[:-1]])
    ends = np.r_[starts[1:], len(a_sorted)]
    if getattr(extent, "attrs", {}).get("disjoint"):
        sizes = shapely.area(pieces) if measure == "area" else shapely.length(pieces)
        np.add.at(out, a_sorted, sizes)
        return out
    for s0, e0 in zip(starts, ends):
        if e0 - s0 == 1:
            merged = pieces[s0]
        elif measure == "length":
            merged = shapely.union_all(pieces[s0:e0], grid_size=grid)
        else:
            merged = shapely.union_all(pieces[s0:e0])
        out[a_sorted[s0]] = shapely.area(merged) if measure == "area" else shapely.length(merged)
    return out


def flooded_area(region, extent, cell=2000.0):
    if region.is_empty or len(extent) == 0:
        return 0.0
    x0, y0, x1, y1 = region.bounds
    tiles = np.array(
        [shapely.box(x, y, x + cell, y + cell) for x in np.arange(x0, x1, cell) for y in np.arange(y0, y1, cell)],
        dtype=object,
    )
    shapely.prepare(region)
    tiles = tiles[shapely.intersects(region, tiles)]
    tiles = shapely.intersection(tiles, region)
    return float(_measure_inside(tiles, extent, "area").sum())


def _rank(flags, events):
    rank = np.zeros(len(next(iter(flags.values()))) if flags else 0, dtype=int)
    for ev in sorted(events, key=lambda e: e.rank, reverse=True):
        rank[flags[ev.name]] = ev.rank
    return rank


def drop_previous(gdf, label, log):
    old = [c for c in gdf.columns if c.upper().startswith("FB_")]
    if old:
        log.warning(
            f"{label} already has FreeBoard fields from an earlier run "
            f"({', '.join(old[:4])}{'…' if len(old) > 4 else ''}); they were replaced."
        )
        gdf = gdf.drop(columns=old)
    return gdf


def point_exposure(points, extents, events):
    out = points.copy()
    flags, counts = {}, {}
    for ev in events:
        f = _hits(out.geometry.values, extents[ev.name])
        flags[ev.name] = f
        out[f"FB_EXP_{ev.name}"] = f.astype(int)
        counts[ev.name] = int(f.sum())
    out["FB_RANK"] = _rank(flags, events) if len(out) else []
    return out, counts


def population_exposure(blockgroups, pop_field, hu_field, extents, events):
    out = blockgroups.copy()
    bg_area = shapely.area(out.geometry.values)
    pop = pd.to_numeric(out[pop_field], errors="coerce").fillna(0).to_numpy()
    hu = pd.to_numeric(out[hu_field], errors="coerce").fillna(0).to_numpy() if hu_field else None
    totals = {}
    for ev in events:
        flooded = _measure_inside(out.geometry.values, extents[ev.name], "area")
        share = np.where(bg_area > 0, np.minimum(flooded / np.where(bg_area > 0, bg_area, 1), 1.0), 0.0)
        out[f"FB_FLDPCT_{ev.name}"] = np.round(share * 100, 2)
        out[f"FB_POP_{ev.name}"] = np.round(pop * share, 1)
        totals[ev.name] = {"people": float((pop * share).sum())}
        if hu is not None:
            out[f"FB_HU_{ev.name}"] = np.round(hu * share, 1)
            totals[ev.name]["housing_units"] = float((hu * share).sum())
    flags = {ev.name: out[f"FB_FLDPCT_{ev.name}"].to_numpy() > 0 for ev in events}
    out["FB_RANK"] = _rank(flags, events) if len(out) else []
    return out, totals, float(pop.sum())


def road_exposure(roads, extents, events):
    out = roads.copy()
    total_mi = to_miles(float(shapely.length(out.geometry.values).sum()), out.crs)
    miles, flags = {}, {}
    for ev in events:
        m = to_miles(_measure_inside(out.geometry.values, extents[ev.name], "length"), out.crs)
        out[f"FB_MI_{ev.name}"] = np.round(m, 4)
        miles[ev.name] = float(m.sum())
        flags[ev.name] = m > 0
    out["FB_RANK"] = _rank(flags, events) if len(out) else []
    return out, miles, total_mi


def summarize(
    events, flood_stats, bldg_counts, n_bldg, pop_totals, total_pop, road_miles, total_road_mi, facility_counts
):
    rows = []
    for ev in events:
        row = {
            "event": ev.name,
            "return_period_yr": ev.return_period,
            "annual_chance_pct": round(100 * ev.annual_chance, 3),
            "flooded_acres": round(flood_stats[ev.name]["acres_in_area"], 1),
            "flood_input_acres": round(flood_stats[ev.name]["acres_total"], 1),
        }
        if bldg_counts is not None:
            row["buildings_exposed"] = bldg_counts[ev.name]
            row["buildings_total"] = n_bldg
        if pop_totals is not None:
            row["people_exposed"] = round(pop_totals[ev.name]["people"])
            row["people_total"] = round(total_pop)
            if "housing_units" in pop_totals[ev.name]:
                row["housing_units_exposed"] = round(pop_totals[ev.name]["housing_units"])
        if road_miles is not None:
            row["road_miles_flooded"] = round(road_miles[ev.name], 1)
            row["road_miles_total"] = round(total_road_mi, 1)
        for fac, (counts, total) in (facility_counts or {}).items():
            row[f"{fac}_exposed"] = counts[ev.name]
            row[f"{fac}_total"] = total
        rows.append(row)
    return pd.DataFrame(rows)
