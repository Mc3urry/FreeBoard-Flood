import json
import os
import time

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

from . import exposure as ex
from . import loss as ls
from .access import RoadNetwork, hospital_access, stream_crossings
from .data import parse_source
from .errors import FreeBoardError, Log
from .fields import find_field
from .floods import depth_at_points, ground_from_raster, interpolate_wse, load_extents, load_wse_lines, parse_events
from .outputs import check_output, long_format, write_gpkg, write_tables
from .prepare import load_layer, load_study_area, metres_per_unit
from .projdata import ensure_proj


def _load_config(config):
    if isinstance(config, dict):
        return config, os.getcwd()
    if not os.path.exists(config):
        raise FreeBoardError(f"Can't find the configuration file {config}.")
    with open(config, encoding="utf-8") as f:
        try:
            return json.load(f), os.path.dirname(os.path.abspath(config))
        except json.JSONDecodeError as exc:
            raise FreeBoardError(f"The configuration file isn't valid JSON: {exc}") from exc


def run(config, emit=None):
    t0 = time.time()
    log = Log(emit)
    ensure_proj(log)
    cfg, base = _load_config(config)
    out_cfg = cfg.get("output") or {}
    gpkg = out_cfg.get("gpkg")
    if not gpkg:
        raise FreeBoardError("Set an output GeoPackage path.")
    gpkg = gpkg if os.path.isabs(gpkg) else os.path.normpath(os.path.join(base, gpkg))
    tables_dir = out_cfg.get("tables") or os.path.splitext(gpkg)[0] + "_tables"
    tables_dir = tables_dir if os.path.isabs(tables_dir) else os.path.normpath(os.path.join(base, tables_dir))
    check_output(gpkg, bool(out_cfg.get("overwrite", False)))

    if "study_area" not in cfg:
        raise FreeBoardError("Choose a study area boundary.")
    area, crs = load_study_area(parse_source(cfg["study_area"], base), cfg.get("crs", "auto"), log)
    flood_cfg = cfg.get("flood") or {}
    if flood_cfg.get("hecras"):
        from .hecras import prepare_events

        flood_cfg = prepare_events(flood_cfg, base, os.path.splitext(gpkg)[0] + "_hecras", log)
    parse_events(flood_cfg, base)

    layers_cfg = cfg.get("layers") or {}
    bg = bg_src = None
    if layers_cfg.get("block_groups"):
        bg_src = parse_source(layers_cfg["block_groups"], base)
        bg = load_layer(bg_src, area, crs, "touch", "polygon", log)
    frame_geoms = [area] + (list(bg.geometry.values) if bg is not None and len(bg) else [])
    stats_frame = shapely.box(*shapely.total_bounds(frame_geoms))

    stages = set(cfg.get("stages") or ["exposure", "loss", "access"])
    access_cfg = cfg.get("access") or {}
    hosp_spec = access_cfg.get("hospitals") or next(
        (v for k, v in (layers_cfg.get("facilities") or {}).items() if k.lower().startswith("hospital")), None
    )
    network_area = None
    if "access" in stages and layers_cfg.get("roads") and hosp_spec:
        buffer_mi = float(access_cfg.get("buffer_mi", 3.0))
        network_area = shapely.buffer(area, buffer_mi * 1609.344 / metres_per_unit(crs))
        frame_geoms.append(network_area)
    frame = shapely.box(*shapely.total_bounds(frame_geoms))
    if flood_cfg.get("fema_zones") and flood_cfg.get("fema_wse_lines"):
        from .femaprofiles import prepare_events as fema_profiles

        flood_cfg = fema_profiles(flood_cfg, base, os.path.splitext(gpkg)[0] + "_fema_profiles", crs, frame, log)
    events = parse_events(flood_cfg, base)
    extents, flood_stats = load_extents(events, area, frame, crs, flood_cfg, log, stats_frame=stats_frame)

    fields_cfg = cfg.get("fields") or {}
    out_layers = {"study_area": gpd.GeoDataFrame({"NAME": ["Study area"]}, geometry=[area], crs=crs)}
    out_layers["flood_extents"] = gpd.GeoDataFrame(
        pd.concat([extents[e.name] for e in events], ignore_index=True), geometry="geometry", crs=crs
    )

    bldg_counts = pop_totals = road_miles = None
    n_bldg = total_pop = total_road_mi = 0
    fac_counts = {}

    log.info("Stage 1: exposure")
    if True:
        if layers_cfg.get("buildings"):
            src = parse_source(layers_cfg["buildings"], base)
            b = ex.drop_previous(load_layer(src, area, crs, "within", "point", log), src.label, log)
            b, bldg_counts = ex.point_exposure(b, extents, events)
            n_bldg = len(b)
            b["FB_ID"] = range(1, len(b) + 1)
            out_layers["buildings"] = b
            out_layers["buildings_long"] = long_format(b, events, "FB_ID", [])
            log.info(
                "  Buildings exposed: "
                + ", ".join(f"{e.name} {bldg_counts[e.name]:,}" for e in events)
                + f" (of {n_bldg:,})"
            )
        else:
            log.info("  No buildings layer: building counts skipped.")

        if bg is not None:
            src = bg_src
            pop_f = find_field(bg, "population", src.label, fields_cfg.get("population"))
            hu_f = find_field(bg, "housing_units", src.label, fields_cfg.get("housing_units"), required=False)
            bg = ex.drop_previous(bg, src.label, log)
            bg, pop_totals, total_pop = ex.population_exposure(bg, pop_f, hu_f, extents, events)
            out_layers["block_groups"] = bg
            log.info(
                f"  Population field: {pop_f}. People exposed: "
                + ", ".join(f"{e.name} {pop_totals[e.name]['people']:,.0f}" for e in events)
                + f" (of {total_pop:,.0f})"
            )
        else:
            log.info("  No block groups layer: population exposure skipped.")

        if layers_cfg.get("roads"):
            src = parse_source(layers_cfg["roads"], base)
            r = ex.drop_previous(load_layer(src, area, crs, "clip", "line", log), src.label, log)
            r, road_miles, total_road_mi = ex.road_exposure(r, extents, events)
            out_layers["roads"] = r
            log.info(
                "  Road miles flooded: "
                + ", ".join(f"{e.name} {road_miles[e.name]:,.1f}" for e in events)
                + f" (of {total_road_mi:,.1f})"
            )
        else:
            log.info("  No roads layer: road exposure skipped.")

        for fac_name, spec in (layers_cfg.get("facilities") or {}).items():
            src = parse_source(spec, base)
            f = ex.drop_previous(load_layer(src, area, crs, "within", "point", log), src.label, log)
            f, counts = ex.point_exposure(f, extents, events)
            name_f = find_field(f, "name", src.label, fields_cfg.get(f"{fac_name}.name"), required=False)
            f["FB_TYPE"] = fac_name
            f["FB_NAME"] = f[name_f] if name_f else ""
            fac_counts[fac_name] = (counts, len(f))
            out_layers[f"facilities_{fac_name.lower().replace(' ', '_')}"] = f
            log.info(f"  {fac_name}: " + ", ".join(f"{e.name} {counts[e.name]} of {len(f)}" for e in events))

    b = out_layers.get("buildings")
    bg = out_layers.get("block_groups")
    extra = {e.name: {} for e in events}
    tables = {}

    if "loss" in stages:
        log.info("Stage 2: dollar loss")
        fema_dem = bool(flood_cfg.get("ground_elevation")) and any(e.kind == "fema100" for e in events)
        for e in events:
            e.edge_depth = fema_dem and e.kind == "fema500"
        depth_events = [e for e in events if e.has_depth]
        inp = ls.building_inputs(b, "buildings", fields_cfg, log) if b is not None else None
        if b is None:
            log.info("  No buildings layer: loss skipped.")
        elif inp is None:
            log.info(
                "  The buildings layer has no structure value field (such as NSI VAL_STRUCT): loss skipped. "
                "Download National Data adds NSI buildings with values."
            )
        elif not depth_events:
            log.info(
                "  Flood extent polygons carry no water depth: loss needs depth rasters or FEMA zones with base "
                "flood elevations."
            )
        else:
            ground = None
            if any(e.kind == "fema100" for e in depth_events):
                if flood_cfg.get("ground_elevation"):
                    gsrc = parse_source(flood_cfg["ground_elevation"], base)
                    ground = ground_from_raster(gsrc.path, b, str(flood_cfg.get("ground_units", "feet")).lower())
                    log.info(f"  Ground elevation from {gsrc.label}")
                else:
                    g_f = find_field(
                        b, "ground_elevation", "buildings", fields_cfg.get("ground_elevation"), required=False
                    )
                    if g_f:
                        ground = pd.to_numeric(b[g_f], errors="coerce").to_numpy("float64")
                        log.info(f"  Ground elevation from the buildings' {g_f} field (feet)")
                    else:
                        log.warning(
                            "  No ground elevation (a DEM, or a GROUND_ELV field on the buildings): depths in FEMA "
                            "zones "
                            "come only from AO-zone depths."
                        )
            wse = None
            fema100 = next((e for e in depth_events if e.kind == "fema100"), None)
            if fema100 is not None:
                if flood_cfg.get("fema_wse_lines"):
                    lines = load_wse_lines(flood_cfg["fema_wse_lines"], frame, crs, base, log)
                    wse = interpolate_wse(b, extents[fema100.name], lines)
                    log.info(f"  Water surface interpolated for {np.isfinite(wse).sum():,} buildings in 1% zones")
                elif extents[fema100.name]["STATIC_BFE"].isna().all():
                    log.warning(
                        "  These FEMA zones have no static base flood elevations. Add FEMA cross-sections or BFE lines "
                        "(Download National Data gets them as fema_wse_lines) to get depths along streams."
                    )
            edge = {}
            if fema_dem:
                from .femaprofiles import edge_levels

                bx, by = b.geometry.x.to_numpy(), b.geometry.y.to_numpy()
                g_scale = 3.28084 if str(flood_cfg.get("ground_units", "feet")).lower() == "meters" else 1.0
                for e in events:
                    if e.kind in ("fema100", "fema500"):
                        edge[e.name] = edge_levels(extents[e.name].geometry.values, crs, gsrc.path, g_scale, bx, by)
                log.info(
                    "  Where FEMA gives no flood elevation (approximate zones, and the 0.2% flood everywhere), the "
                    "ground elevation at the zone edge stands in for the water surface."
                )
            losses = {}
            depths = {}
            for e in events:
                if not e.has_depth:
                    b[f"FB_DEPTH_{e.name}"] = np.nan
                    b[f"FB_LOSS_{e.name}"] = np.nan
                    extra[e.name].update(
                        {"buildings_damaged": None, "structure_loss": None, "contents_loss": None, "total_loss": None}
                    )
                    continue
                d = depth_at_points(e, extents[e.name], b, flood_cfg, ground, wse, edge.get(e.name))
                if e.kind == "fema500" and depths:
                    d = np.fmax(d, next(iter(depths.values())))
                depths[e.name] = d
                s_loss, c_loss = ls.event_loss(inp, d)
                losses[e.name] = s_loss + c_loss
                b[f"FB_DEPTH_{e.name}"] = np.round(d, 2)
                b[f"FB_LOSS_{e.name}"] = np.round(s_loss + c_loss, 0)
                extra[e.name].update(
                    {
                        "buildings_damaged": int((losses[e.name] > 0).sum()),
                        "structure_loss": round(float(s_loss.sum())),
                        "contents_loss": round(float(c_loss.sum())),
                        "total_loss": round(float(losses[e.name].sum())),
                    }
                )
                if e.kind == "fema100" and f"FB_EXP_{e.name}" in b:
                    in_zone = b[f"FB_EXP_{e.name}"].to_numpy() == 1
                    dry = int((in_zone & ~np.isfinite(d)).sum())
                    if dry:
                        log.info(
                            f"  {dry:,} of {int(in_zone.sum()):,} buildings in the 1% zone stand above the flood "
                            "elevation there "
                            "(or have no flood elevation nearby): exposed, but no water at the building."
                        )
                nd = extra[e.name]["buildings_damaged"]
                log.info(
                    f"  {e.name}: {nd:,} building{'' if nd == 1 else 's'} damaged, "
                    f"${extra[e.name]['total_loss']:,.0f} (structure ${extra[e.name]['structure_loss']:,.0f}, "
                    f"contents ${extra[e.name]['contents_loss']:,.0f})"
                )
            eal = ls.expected_annual(losses, depth_events)
            b["FB_EAL"] = np.round(eal, 0)
            cat = pd.Series(inp["category"]).replace("", "Other")
            by = pd.DataFrame(
                {"damage_category": cat, "eal": eal, "value": inp["struct_val"] + inp["cont_val"], "at_risk": eal > 0}
            )
            t = (
                by.groupby("damage_category")
                .agg(
                    buildings=("eal", "size"),
                    buildings_with_loss=("at_risk", "sum"),
                    value_total=("value", "sum"),
                    expected_annual_loss=("eal", "sum"),
                )
                .reset_index()
            )
            t = pd.concat(
                [
                    t,
                    pd.DataFrame(
                        [
                            {
                                "damage_category": "Total",
                                "buildings": len(by),
                                "buildings_with_loss": int(by["at_risk"].sum()),
                                "value_total": by["value"].sum(),
                                "expected_annual_loss": eal.sum(),
                            }
                        ]
                    ),
                ],
                ignore_index=True,
            )
            t[["value_total", "expected_annual_loss"]] = t[["value_total", "expected_annual_loss"]].round(0)
            t["events_used"] = ", ".join(e.name for e in depth_events)
            tables["expected_annual_loss"] = t
            note = "" if len(depth_events) > 1 else " (one event only: the rarest-event tail, so this is a floor)"
            log.info(f"  Expected annual loss: ${eal.sum():,.0f} per year{note}")

    if "access" in stages:
        log.info("Stage 3: hospital access")
        if network_area is None:
            log.info("  Needs a roads layer and a hospitals layer: access skipped.")
        else:
            rsrc = parse_source(layers_cfg["roads"], base)
            roads_net = load_layer(rsrc, network_area, crs, "clip", "line", log)
            br_f = find_field(roads_net, "bridge", rsrc.label, fields_cfg.get("bridge"), required=False)
            bridge = (
                roads_net[br_f].astype(str).str.upper().isin(["1", "Y", "YES", "T", "TRUE"]).to_numpy()
                if br_f
                else None
            )
            hsrc = parse_source(hosp_spec, base)
            hosp = load_layer(hsrc, network_area, crs, "within", "point", log)
            if len(roads_net) == 0 or len(hosp) == 0:
                log.warning("  No roads or no hospitals within reach of the study area: access skipped.")
            else:
                zone = None
                if bridge is None and layers_cfg.get("streams"):
                    ssrc = parse_source(layers_cfg["streams"], base)
                    streams = load_layer(ssrc, network_area, crs, "clip", "line", log)
                    span = float(access_cfg.get("bridge_span_ft", 200.0))
                    found = stream_crossings(roads_net, streams, span)
                    if found:
                        zone, n_cross = found
                        log.info(
                            f"  {n_cross:,} road-stream crossings treated as bridges: {span:g} ft of road at each "
                            "stays open"
                        )
                elif bridge is not None:
                    log.info(f"  {int(bridge.sum()):,} road segments marked as bridges ({br_f})")
                net = RoadNetwork(roads_net, bridge, zone)
                if b is not None and len(b):
                    origins, kind = b, "buildings"
                elif bg is not None and len(bg):
                    origins = gpd.GeoDataFrame(geometry=shapely.point_on_surface(bg.geometry.values), crs=crs)
                    kind = "block groups"
                else:
                    origins, kind = None, None
                if origins is None:
                    log.info("  Needs buildings or block groups as starting points: access skipped.")
                else:
                    min_closure = float(access_cfg.get("min_closure_ft", 100.0))
                    res, closed = hospital_access(net, origins, hosp, extents, events, min_closure)
                    base_ok = np.isfinite(res["base"])
                    log.info(
                        f"  {net.n:,} road nodes, {len(hosp)} hospitals within {access_cfg.get('buffer_mi', 3.0):g} "
                        "mi; "
                        f"a road closes when {min_closure:g} ft or more of it is flooded; "
                        f"{base_ok.sum():,} of {len(origins):,} {kind} reach a hospital on a dry day"
                    )
                    if res["unsnapped"]:
                        log.warning(
                            f"  {res['unsnapped']:,} {kind} are more than half a mile from any road and were left out."
                        )
                    cut = {e.name: base_ok & ~np.isfinite(res[e.name]) for e in events}
                    if kind == "buildings":
                        b["FB_HMI_BASE"] = np.where(base_ok, np.round(res["base"], 2), np.nan)
                        for e in events:
                            b[f"FB_HMI_{e.name}"] = np.where(np.isfinite(res[e.name]), np.round(res[e.name], 2), np.nan)
                            b[f"FB_HCUT_{e.name}"] = cut[e.name].astype(int)
                    people = None
                    people_cut = None
                    if bg is not None and len(bg):
                        pop = (
                            pd.to_numeric(
                                bg[find_field(bg, "population", "block groups", fields_cfg.get("population"))],
                                errors="coerce",
                            )
                            .fillna(0)
                            .to_numpy()
                        )
                        if kind == "buildings":
                            tree = shapely.STRtree(bg.geometry.values)
                            o_i, g_i = tree.query(origins.geometry.values, predicate="within")
                            o_first, first_idx = np.unique(o_i, return_index=True)
                            owner = np.full(len(origins), -1)
                            owner[o_first] = g_i[first_idx]
                        else:
                            owner = np.arange(len(bg))
                        valid = (owner >= 0) & base_ok
                        n_in = np.bincount(owner[valid], minlength=len(bg))

                        def people_cut(mask):
                            n_cut = np.bincount(owner[valid & mask], minlength=len(bg))
                            return np.where(n_in > 0, n_cut / np.maximum(n_in, 1), 0.0)

                        people = {}
                        for e in events:
                            share = people_cut(cut[e.name])
                            bg[f"FB_HCUTPCT_{e.name}"] = np.round(share * 100, 1)
                            bg[f"FB_HPOPCUT_{e.name}"] = np.round(pop * share, 1)
                            people[e.name] = float((pop * share).sum())
                    for e in events:
                        both = base_ok & np.isfinite(res[e.name])
                        extra_mi = res[e.name][both] - res["base"][both]
                        extra[e.name].update(
                            {
                                f"{kind.replace(' ', '_')}_cut_off_from_hospital": int(cut[e.name].sum()),
                                "people_cut_off_from_hospital": round(people[e.name]) if people else None,
                                "avg_extra_miles_to_hospital": round(float(extra_mi.mean()), 2)
                                if len(extra_mi)
                                else None,
                                "hospitals_closed_by_flood": closed[e.name],
                            }
                        )
                        nc = int(cut[e.name].sum())
                        noun = kind if nc != 1 else kind.rstrip("s")
                        log.info(
                            f"  {e.name}: {nc:,} {noun} cut off"
                            + (f" (~{people[e.name]:,.0f} people)" if people else "")
                            + f", {closed[e.name]} hospital(s) flooded"
                            + (
                                f", trips {extra[e.name]['avg_extra_miles_to_hospital']:+.2f} mi longer on average "
                                "for the rest"
                                if extra[e.name]["avg_extra_miles_to_hospital"] is not None
                                else ""
                            )
                        )
                    tried = access_cfg.get("sensitivity_ft", [0, 100, 200])
                    lengths = sorted({float(x) for x in tried} | {min_closure})
                    if len(lengths) > 1:
                        rows = []
                        for length in lengths:
                            if length == min_closure:
                                cut_at = cut
                            else:
                                res_at, _ = hospital_access(net, origins, hosp, extents, events, length)
                                cut_at = {e.name: base_ok & ~np.isfinite(res_at[e.name]) for e in events}
                            for e in events:
                                rows.append(
                                    {
                                        "event": e.name,
                                        "closure_ft": length,
                                        f"{kind.replace(' ', '_')}_cut_off": int(cut_at[e.name].sum()),
                                        "people_cut_off": round(float((pop * people_cut(cut_at[e.name])).sum()))
                                        if people_cut
                                        else None,
                                    }
                                )
                        sens = pd.DataFrame(rows)
                        tables["access_by_closure_length"] = sens
                        key = f"{kind.replace(' ', '_')}_cut_off"
                        log.info("  Cut off by road-closure length (sensitivity):")
                        for e in events:
                            sub_e = sens[sens["event"] == e.name]
                            log.info(
                                f"    {e.name}: "
                                + ", ".join(f"{n:,} at {c:g} ft" for c, n in zip(sub_e["closure_ft"], sub_e[key]))
                            )

    summary = ex.summarize(
        events, flood_stats, bldg_counts, n_bldg, pop_totals, total_pop, road_miles, total_road_mi, fac_counts
    )
    for col in dict.fromkeys(k for e in events for k in extra[e.name]):
        summary[col] = [extra[e.name].get(col) for e in events]
    facility_rows = []
    for fac_name in fac_counts:
        lyr = out_layers[f"facilities_{fac_name.lower().replace(' ', '_')}"]
        for _, row in lyr.iterrows():
            facility_rows.append(
                {
                    "type": fac_name,
                    "name": row["FB_NAME"],
                    "first_flooded_by": next((e.name for e in events if e.rank == row["FB_RANK"]), ""),
                }
            )
    write_gpkg(gpkg, out_layers, log)
    write_tables(tables_dir, {"summary_by_event": summary, "facilities": pd.DataFrame(facility_rows), **tables}, log)
    log.info(f"Done in {time.time() - t0:,.0f} s.")
    return {"summary": summary, "gpkg": gpkg, "tables": tables_dir, "warnings": log.warnings, "crs": crs.to_string()}
