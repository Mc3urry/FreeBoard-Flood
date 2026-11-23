import contextlib
import importlib
import os
import sys

import arcpy

FLOOD_TYPES = ["Depth rasters", "Flood extent polygons", "FEMA flood zones", "HEC-RAS plan results"]
RESULT_LAYERS = ("flood_extents", "roads", "buildings", "facilities_hospitals", "facilities_schools", "block_groups")


class Toolbox:
    def __init__(self):
        self.label = "FreeBoard"
        self.alias = "freeboard"
        self.tools = [RunAssessment, DownloadNationalData]


class RunAssessment:
    def __init__(self):
        self.label = "Run Flood Risk Assessment"
        self.description = (
            "Counts the buildings, people, road miles and critical facilities in each flood event's "
            "floodplain, estimates dollar loss, and finds who loses a dry route to a hospital, for any "
            "US study area. Results go to one GeoPackage."
        )
        self.canRunInBackground = True

    def getParameterInfo(self):
        area = arcpy.Parameter(
            displayName="Study area boundary",
            name="study_area",
            datatype="GPFeatureLayer",
            parameterType="Required",
            direction="Input",
        )
        area.filter.list = ["Polygon"]

        ftype = arcpy.Parameter(
            displayName="Flood input type",
            name="flood_input",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
        )
        ftype.filter.type = "ValueList"
        ftype.filter.list = FLOOD_TYPES
        ftype.value = FLOOD_TYPES[0]

        ev_r = arcpy.Parameter(
            displayName="Flood events (depth rasters)",
            name="events_rasters",
            datatype="GPValueTable",
            parameterType="Optional",
            direction="Input",
        )
        ev_r.columns = [
            ["GPDouble", "Return period (yr)"],
            ["GPRasterLayer", "Depth raster"],
            ["GPString", "Event name (optional)"],
        ]

        ev_p = arcpy.Parameter(
            displayName="Flood events (extent polygons)",
            name="events_extents",
            datatype="GPValueTable",
            parameterType="Optional",
            direction="Input",
        )
        ev_p.columns = [
            ["GPDouble", "Return period (yr)"],
            ["GPFeatureLayer", "Flood extent"],
            ["GPString", "Event name (optional)"],
        ]

        ev_h = arcpy.Parameter(
            displayName="Flood events (HEC-RAS plans)",
            name="events_hecras",
            datatype="GPValueTable",
            parameterType="Optional",
            direction="Input",
        )
        ev_h.columns = [
            ["GPDouble", "Return period (yr)"],
            ["DEFile", "Plan results (.pNN.hdf)"],
            ["GPString", "Event name (optional)"],
        ]

        fema = arcpy.Parameter(
            displayName="FEMA flood zones (S_FLD_HAZ_AR)",
            name="fema_zones",
            datatype="GPFeatureLayer",
            parameterType="Optional",
            direction="Input",
        )
        fema.filter.list = ["Polygon"]
        wse = arcpy.Parameter(
            displayName="FEMA cross-sections / BFE lines (optional)",
            name="fema_wse",
            datatype="GPFeatureLayer",
            parameterType="Optional",
            direction="Input",
            multiValue=True,
        )
        wse.filter.list = ["Polyline"]
        dem = arcpy.Parameter(
            displayName="Ground elevation raster (optional)",
            name="ground_dem",
            datatype="GPRasterLayer",
            parameterType="Optional",
            direction="Input",
        )
        gunits = arcpy.Parameter(
            displayName="Ground elevation units",
            name="ground_units",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
        )
        gunits.filter.type = "ValueList"
        gunits.filter.list = ["feet", "meters"]
        gunits.value = "feet"
        hcrs = arcpy.Parameter(
            displayName="HEC-RAS model coordinate system (only if the plan doesn't record one)",
            name="hecras_crs",
            datatype="GPCoordinateSystem",
            parameterType="Optional",
            direction="Input",
        )

        units = arcpy.Parameter(
            displayName="Depth units",
            name="depth_units",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
        )
        units.filter.type = "ValueList"
        units.filter.list = ["feet", "meters"]
        units.value = "feet"

        mind = arcpy.Parameter(
            displayName="Minimum depth counted as flooded (ft)",
            name="min_depth_ft",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
        )
        mind.value = 1.0

        cat = "Exposure layers"
        bld = arcpy.Parameter(
            displayName="Buildings (points)",
            name="buildings",
            datatype="GPFeatureLayer",
            parameterType="Optional",
            direction="Input",
            category=cat,
        )
        bld.filter.list = ["Point", "Multipoint"]
        bg = arcpy.Parameter(
            displayName="Census block groups",
            name="block_groups",
            datatype="GPFeatureLayer",
            parameterType="Optional",
            direction="Input",
            category=cat,
        )
        bg.filter.list = ["Polygon"]
        popf = arcpy.Parameter(
            displayName="Population field (leave blank to detect)",
            name="population_field",
            datatype="Field",
            parameterType="Optional",
            direction="Input",
            category=cat,
        )
        popf.parameterDependencies = [bg.name]
        popf.filter.list = ["Short", "Long", "Double", "Float", "BigInteger"]
        roads = arcpy.Parameter(
            displayName="Roads",
            name="roads",
            datatype="GPFeatureLayer",
            parameterType="Optional",
            direction="Input",
            category=cat,
        )
        roads.filter.list = ["Polyline"]
        streams = arcpy.Parameter(
            displayName="Streams (for bridges)",
            name="streams",
            datatype="GPFeatureLayer",
            parameterType="Optional",
            direction="Input",
            category=cat,
        )
        streams.filter.list = ["Polyline"]
        hosp = arcpy.Parameter(
            displayName="Hospitals",
            name="hospitals",
            datatype="GPFeatureLayer",
            parameterType="Optional",
            direction="Input",
            category=cat,
        )
        hosp.filter.list = ["Point"]
        sch = arcpy.Parameter(
            displayName="Schools",
            name="schools",
            datatype="GPFeatureLayer",
            parameterType="Optional",
            direction="Input",
            category=cat,
        )
        sch.filter.list = ["Point"]

        cat = "Stages"
        run_loss = arcpy.Parameter(
            displayName="Estimate dollar loss",
            name="run_loss",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
            category=cat,
        )
        run_loss.value = True
        run_access = arcpy.Parameter(
            displayName="Analyze hospital access",
            name="run_access",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
            category=cat,
        )
        run_access.value = True
        buf = arcpy.Parameter(
            displayName="Road network reach beyond the study area (mi)",
            name="buffer_mi",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
            category=cat,
        )
        buf.value = 3.0
        mcl = arcpy.Parameter(
            displayName="Road closure length (ft of a block under water)",
            name="min_closure_ft",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
            category=cat,
        )
        mcl.value = 100.0

        crs = arcpy.Parameter(
            displayName="Working coordinate system (blank = local UTM zone)",
            name="output_crs",
            datatype="GPCoordinateSystem",
            parameterType="Optional",
            direction="Input",
            category="Automatic handling",
        )

        out = arcpy.Parameter(
            displayName="Output GeoPackage",
            name="output_gpkg",
            datatype="DEFile",
            parameterType="Required",
            direction="Output",
        )
        out.filter.list = ["gpkg"]
        add = arcpy.Parameter(
            displayName="Add results to the map",
            name="add_to_map",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
        )
        add.value = True
        return [
            area,
            ftype,
            ev_r,
            ev_p,
            ev_h,
            fema,
            wse,
            dem,
            gunits,
            hcrs,
            units,
            mind,
            bld,
            bg,
            popf,
            roads,
            streams,
            hosp,
            sch,
            run_loss,
            run_access,
            buf,
            mcl,
            crs,
            out,
            add,
        ]

    def isLicensed(self):
        return True

    def updateParameters(self, params):
        p = _named(params)
        kind = p["flood_input"].valueAsText or FLOOD_TYPES[0]
        p["events_rasters"].enabled = kind == FLOOD_TYPES[0]
        p["events_extents"].enabled = kind == FLOOD_TYPES[1]
        p["events_hecras"].enabled = p["hecras_crs"].enabled = kind == FLOOD_TYPES[3]
        p["depth_units"].enabled = kind == FLOOD_TYPES[0]
        p["min_depth_ft"].enabled = kind in (FLOOD_TYPES[0], FLOOD_TYPES[3])
        p["fema_zones"].enabled = p["fema_wse"].enabled = kind == FLOOD_TYPES[2]
        p["ground_dem"].enabled = p["ground_units"].enabled = kind in (FLOOD_TYPES[2], FLOOD_TYPES[3])
        p["buffer_mi"].enabled = p["min_closure_ft"].enabled = _true(p["run_access"])

    def updateMessages(self, params):
        p = _named(params)
        kind = p["flood_input"].valueAsText or FLOOD_TYPES[0]
        if kind == FLOOD_TYPES[2]:
            if p["flood_input"].value and not _has(p["fema_zones"]):
                p["fema_zones"].setErrorMessage(
                    "Choose the FEMA flood hazard zones layer (S_FLD_HAZ_AR). Download National Data can get it."
                )
        else:
            table = {FLOOD_TYPES[0]: p["events_rasters"], FLOOD_TYPES[1]: p["events_extents"]}.get(
                kind, p["events_hecras"]
            )
            try:
                rows = _rows(table)
            except (TypeError, ValueError):
                table.setErrorMessage("Each return period must be a number of years, such as 100.")
                rows = None
            if rows is not None:
                if p["flood_input"].value and not rows:
                    table.setErrorMessage("Add at least one flood event: its return period in years and its layer.")
                for rp, src, name in rows:
                    if kind == FLOOD_TYPES[3] and src not in (None, "", "#") and not str(src).lower().endswith(".hdf"):
                        table.setErrorMessage(
                            f"{os.path.basename(str(src))} isn't a HEC-RAS results file. Choose the plan's "
                            "ProjectName.pNN.hdf (not the .gNN.hdf geometry or a terrain file)."
                        )
                        break
                    if rp is not None and rp <= 1:
                        table.setErrorMessage(
                            f"Event '{name}' needs a return period greater than 1 year (100 = a 1% chance each year)."
                        )
                        break
                    try:
                        if float(name.lower().replace("yr", "")) != rp:
                            table.setWarningMessage(
                                f"Event '{name}' has a return period of {rp:g} years. Check the two match."
                            )
                            break
                    except ValueError:
                        pass
        if _true(p["run_access"]) and _has(p["roads"]) != _has(p["hospitals"]):
            p["run_access"].setWarningMessage(
                "Hospital access needs both a roads layer and a hospitals layer; it will be skipped."
            )
        _check_output(p["output_gpkg"])

    def execute(self, params, messages):
        try:
            fb = _engine()
        except RuntimeError as exc:
            arcpy.AddError(str(exc))
            raise arcpy.ExecuteError from None
        p = _named(params)
        kind = p["flood_input"].valueAsText or FLOOD_TYPES[0]
        if kind == FLOOD_TYPES[2]:
            flood = {
                "fema_zones": _path(p["fema_zones"].value),
                "ground_units": p["ground_units"].valueAsText or "feet",
            }
            if _has(p["ground_dem"]):
                flood["ground_elevation"] = _path(p["ground_dem"].value)
            if _has(p["fema_wse"]):
                flood["fema_wse_lines"] = [_path(v) for v in (p["fema_wse"].values or [])]
        elif kind == FLOOD_TYPES[3]:
            spec = {
                "plans": [
                    {"name": name, "return_period": rp, "path": str(src)} for rp, src, name in _rows(p["events_hecras"])
                ]
            }
            if _has(p["ground_dem"]):
                spec["terrain"] = _path(p["ground_dem"].value)
                spec["ground_units"] = p["ground_units"].valueAsText or "feet"
            if _has(p["hecras_crs"]):
                spec["crs"] = _crs(p["hecras_crs"])
            flood = {
                "hecras": spec,
                "min_depth_ft": float(p["min_depth_ft"].valueAsText) if _has(p["min_depth_ft"]) else 1.0,
            }
        else:
            table = p["events_rasters"] if kind == FLOOD_TYPES[0] else p["events_extents"]
            flood = {
                "events": [{"name": name, "return_period": rp, "source": _path(lyr)} for rp, lyr, name in _rows(table)],
                "depth_units": p["depth_units"].valueAsText or "feet",
                "min_depth_ft": float(p["min_depth_ft"].valueAsText) if _has(p["min_depth_ft"]) else 1.0,
            }
        layers = {key: _path(p[key].value) for key in ("buildings", "block_groups", "roads", "streams") if _has(p[key])}
        facilities = {
            label: _path(p[key].value)
            for label, key in (("Hospitals", "hospitals"), ("Schools", "schools"))
            if _has(p[key])
        }
        if facilities:
            layers["facilities"] = facilities
        stages = (
            ["exposure"] + (["loss"] if _true(p["run_loss"]) else []) + (["access"] if _true(p["run_access"]) else [])
        )
        out = p["output_gpkg"].valueAsText
        cfg = {
            "study_area": _path(p["study_area"].value),
            "crs": _crs(p["output_crs"]),
            "flood": flood,
            "layers": layers,
            "fields": {"population": p["population_field"].valueAsText} if _has(p["population_field"]) else {},
            "stages": stages,
            "access": {
                "buffer_mi": float(p["buffer_mi"].valueAsText) if _has(p["buffer_mi"]) else 3.0,
                "min_closure_ft": float(p["min_closure_ft"].valueAsText) if _has(p["min_closure_ft"]) else 100.0,
            },
            "output": {"gpkg": out, "overwrite": bool(arcpy.env.overwriteOutput) or not os.path.exists(out)},
        }
        try:
            result = fb.run(cfg, emit=_emit)
        except fb.FreeBoardError as exc:
            arcpy.AddError(str(exc))
            raise arcpy.ExecuteError from None
        if _true(p["add_to_map"]):
            _add_to_map(result["gpkg"], RESULT_LAYERS)
        arcpy.AddMessage("Summary tables: " + result["tables"])

    def postExecute(self, params):
        return


class DownloadNationalData:
    DATASETS = [
        ("buildings", "Buildings (NSI)"),
        ("fema_zones", "FEMA flood zones"),
        ("block_groups", "Census block groups"),
        ("roads", "Roads"),
        ("streams", "Streams (NHD)"),
        ("hospitals", "Hospitals"),
        ("schools", "Schools"),
    ]

    def __init__(self):
        self.label = "Download National Data"
        self.description = (
            "Downloads NSI buildings, FEMA flood zones, Census block groups, roads, streams, hospitals and schools "
            "for any US study area into one GeoPackage, ready for Run Flood Risk Assessment."
        )
        self.canRunInBackground = True

    def getParameterInfo(self):
        area = arcpy.Parameter(
            displayName="Study area boundary",
            name="dl_study_area",
            datatype="GPFeatureLayer",
            parameterType="Optional",
            direction="Input",
        )
        area.filter.list = ["Polygon"]
        huc = arcpy.Parameter(
            displayName="Or HUC-12 watershed code(s)",
            name="dl_huc12",
            datatype="GPString",
            parameterType="Optional",
            direction="Input",
        )
        data = arcpy.Parameter(
            displayName="Datasets",
            name="dl_datasets",
            datatype="GPString",
            parameterType="Required",
            direction="Input",
            multiValue=True,
        )
        data.filter.type = "ValueList"
        data.filter.list = [label for _, label in self.DATASETS]
        data.value = [label for _, label in self.DATASETS]
        buf = arcpy.Parameter(
            displayName="Roads and hospitals reach beyond the study area (mi)",
            name="dl_buffer_mi",
            datatype="GPDouble",
            parameterType="Optional",
            direction="Input",
        )
        buf.value = 3.0
        out = arcpy.Parameter(
            displayName="Output GeoPackage",
            name="dl_output",
            datatype="DEFile",
            parameterType="Required",
            direction="Output",
        )
        out.filter.list = ["gpkg"]
        add = arcpy.Parameter(
            displayName="Add the layers to the map",
            name="dl_add_to_map",
            datatype="GPBoolean",
            parameterType="Optional",
            direction="Input",
        )
        add.value = True
        return [area, huc, data, buf, out, add]

    def isLicensed(self):
        return True

    def updateParameters(self, params):
        return

    def updateMessages(self, params):
        p = _named(params)
        if _has(p["dl_study_area"]) and _has(p["dl_huc12"]):
            p["dl_huc12"].setErrorMessage("Give a study area layer or HUC-12 codes, not both.")
        elif p["dl_output"].altered and not (_has(p["dl_study_area"]) or _has(p["dl_huc12"])):
            p["dl_study_area"].setErrorMessage("Choose a study area layer, or type one or more HUC-12 codes.")
        codes = [c.strip() for c in (p["dl_huc12"].valueAsText or "").replace(";", ",").split(",") if c.strip()]
        bad = [c for c in codes if not (c.isdigit() and len(c) == 12)]
        if bad:
            p["dl_huc12"].setErrorMessage(f"HUC-12 codes are 12 digits; check {', '.join(bad)}.")
        _check_output(p["dl_output"])

    def execute(self, params, messages):
        try:
            fb = _engine()
        except RuntimeError as exc:
            arcpy.AddError(str(exc))
            raise arcpy.ExecuteError from None
        from freeboard_flood.fetch import fetch

        p = _named(params)
        chosen = set((p["dl_datasets"].valueAsText or "").replace("'", "").split(";"))
        datasets = [key for key, label in self.DATASETS if label in chosen]
        out = p["dl_output"].valueAsText
        try:
            counts = fetch(
                out,
                study_area=_path(p["dl_study_area"].value) if _has(p["dl_study_area"]) else None,
                huc12=(p["dl_huc12"].valueAsText or "").replace(";", ",") or None,
                datasets=datasets,
                buffer_mi=float(p["dl_buffer_mi"].valueAsText) if _has(p["dl_buffer_mi"]) else 3.0,
                overwrite=bool(arcpy.env.overwriteOutput),
                emit=_emit,
            )
        except fb.FreeBoardError as exc:
            arcpy.AddError(str(exc))
            raise arcpy.ExecuteError from None
        if _true(p["dl_add_to_map"]):
            _add_to_map(
                out,
                [
                    n
                    for n in (
                        "study_area",
                        "fema_zones",
                        "streams",
                        "roads",
                        "block_groups",
                        "buildings",
                        "hospitals",
                        "schools",
                    )
                    if n in counts
                ],
            )

    def postExecute(self, params):
        return


def _repo_candidates():
    found = []
    for f in (globals().get("__file__"), _repo_candidates.__code__.co_filename):
        if f:
            found.append(os.path.dirname(os.path.dirname(os.path.abspath(f))))
    if os.environ.get("FREEBOARD_HOME"):
        found.append(os.environ["FREEBOARD_HOME"])
    return list(dict.fromkeys(found))


def _engine():
    roots = _repo_candidates()
    for root in roots:
        if os.path.isfile(os.path.join(root, "freeboard_flood", "__init__.py")) and root not in sys.path:
            sys.path.insert(0, root)
    importlib.invalidate_caches()
    try:
        import freeboard_flood

        return freeboard_flood
    except ImportError as exc:
        missing = getattr(exc, "name", None) or str(exc)
        if missing == "freeboard_flood":
            raise RuntimeError(
                "Couldn't find the FreeBoard engine (the freeboard_flood folder). Keep FreeBoard.pyt in the "
                "arcgis folder of the FreeBoard-Flood repository, next to freeboard_flood. Looked in: "
                + "; ".join(roots)
            ) from exc
        raise RuntimeError(
            f"FreeBoard needs the '{missing}' library, which isn't in this ArcGIS Pro Python environment "
            f"({sys.prefix}). Run arcgis/install_libs.py with this environment's python.exe (see arcgis/SETUP.md)."
        ) from exc


def _path(value):
    if value is None:
        return None
    try:
        return arcpy.Describe(value).catalogPath
    except Exception:
        return str(value)


def _has(param):
    return bool((param.valueAsText or "").strip())


def _rows(table):
    out = []
    for row in table.values or []:
        rp = float(row[0]) if row[0] not in (None, "", "#") else None
        name = str(row[2]).strip() if len(row) > 2 and row[2] not in (None, "#") else ""
        if not name and rp is not None:
            name = f"{rp:g}yr"
        out.append((rp, row[1], name))
    return out


def _layers_using(path):
    try:
        aprx = arcpy.mp.ArcGISProject("CURRENT")
    except Exception:
        return []
    target = os.path.normcase(os.path.abspath(path))
    hits = []
    for m in aprx.listMaps():
        for lyr in m.listLayers():
            try:
                if lyr.supports("DATASOURCE") and os.path.normcase(lyr.dataSource).startswith(target):
                    hits.append(lyr.name)
            except Exception:
                pass
    return hits


def _crs(param):
    text = (param.valueAsText or "").strip()
    if not text:
        return "auto"
    try:
        sr = arcpy.SpatialReference()
        sr.loadFromString(text)
        code = sr.factoryCode or 0
        if code:
            return f"EPSG:{code}" if code < 100000 and code not in range(53000, 54100) else f"ESRI:{code}"
        return sr.exportToString()
    except Exception:
        return text


def _named(params):
    return {p.name: p for p in params}


def _true(param):
    return _has(param) and param.valueAsText.lower() == "true"


def _emit(level, text):
    (arcpy.AddWarning if level == "warning" else arcpy.AddMessage)(text)


def _add_to_map(gpkg, names):
    try:
        m = arcpy.mp.ArcGISProject("CURRENT").activeMap
        for name in names:
            with contextlib.suppress(Exception):
                m.addDataFromPath(os.path.join(gpkg, f"main.{name}"))
    except Exception:
        arcpy.AddMessage("Open the output GeoPackage from the Catalog pane to view the results.")


def _check_output(param):
    out = param.valueAsText
    if out and not out.lower().endswith(".gpkg"):
        param.setErrorMessage("The output must end in .gpkg.")
    elif out and os.path.exists(out):
        in_map = _layers_using(out)
        if in_map:
            param.setErrorMessage(
                f"{os.path.basename(out)} is open in the map "
                f"({', '.join(in_map[:3])}{'…' if len(in_map) > 3 else ''}). "
                "Remove those layers from the map, or choose a new output name: ArcGIS can't replace a GeoPackage "
                "that's in use."
            )
