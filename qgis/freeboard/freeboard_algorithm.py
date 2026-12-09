import html
import importlib.util
import os
import sys

from qgis.core import (
    QgsProcessing,
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingParameterBoolean,
    QgsProcessingParameterCrs,
    QgsProcessingParameterEnum,
    QgsProcessingParameterField,
    QgsProcessingParameterFileDestination,
    QgsProcessingParameterMultipleLayers,
    QgsProcessingParameterNumber,
    QgsProcessingParameterRasterLayer,
    QgsProcessingParameterString,
    QgsProcessingParameterVectorLayer,
    QgsProject,
    QgsVectorLayer,
)

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))


def _load_help():
    try:
        spec = importlib.util.spec_from_file_location(
            "freeboard_ui_help", os.path.join(REPO, "freeboard_flood", "ui_help.py")
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    except Exception:
        return None


HELP = _load_help()


def _enum(cls, group, name):
    holder = getattr(cls, group, None)
    if holder is not None and hasattr(holder, name):
        return getattr(holder, name)
    return getattr(cls, name)


POLY = _enum(QgsProcessing, "SourceType", "TypeVectorPolygon")
POINT = _enum(QgsProcessing, "SourceType", "TypeVectorPoint")
LINE = _enum(QgsProcessing, "SourceType", "TypeVectorLine")
ANY_LAYER = _enum(QgsProcessing, "SourceType", "TypeMapLayer")
DOUBLE = _enum(QgsProcessingParameterNumber, "Type", "Double")
NUMERIC = _enum(QgsProcessingParameterField, "DataType", "Numeric")
FILE = _enum(QgsProcessing, "SourceType", "TypeFile")


def _engine():
    if REPO not in sys.path:
        sys.path.insert(0, REPO)
    try:
        import freeboard_flood

        return freeboard_flood
    except ImportError as exc:
        missing = getattr(exc, "name", None) or str(exc)
        raise QgsProcessingException(
            f"FreeBoard needs the '{missing}' library. In the OSGeo4W Shell run: "
            "python -m pip install geopandas pyogrio rasterio h5py  (see qgis/SETUP.md)"
        ) from exc


def _source(layer):
    return layer.source().split("|layerid=")[0] if layer is not None else None


def _feedback_emit(feedback):
    def emit(level, text):
        (feedback.pushWarning if level == "warning" else feedback.pushInfo)(text)

    return emit


def _load_layers(context, gpkg, names, prefix):
    for name in names:
        vl = QgsVectorLayer(f"{gpkg}|layername={name}", f"{prefix} {name.replace('_', ' ')}", "ogr")
        if vl.isValid():
            context.temporaryLayerStore().addMapLayer(vl)
            context.addLayerToLoadOnCompletion(vl.id(), context.LayerDetails(vl.name(), QgsProject.instance(), ""))


class _HelpMixin:
    HELP_KEYS = {}
    SUMMARY_ATTR = "SUMMARY"
    USAGE_ATTR = "USAGE"

    def shortHelpString(self):
        if HELP is None:
            return ""
        parts = [f"<p>{html.escape(getattr(HELP, self.SUMMARY_ATTR))}</p>"]
        parts += [f"<p>{html.escape(u)}</p>" for u in getattr(HELP, self.USAGE_ATTR)]
        parts.append("<h3>Inputs</h3>")
        for key in self.HELP_KEYS.values():
            label, text = HELP.PARAMS[key]
            parts.append(f"<p><b>{html.escape(label)}</b>: {html.escape(text)}</p>")
        return "".join(parts)

    def _add(self, param):
        if HELP is not None and param.name() in self.HELP_KEYS:
            param.setHelp(HELP.text(self.HELP_KEYS[param.name()]))
        self.addParameter(param)

    def group(self):
        return "FreeBoard"

    def groupId(self):
        return "freeboard"


class RunAssessment(_HelpMixin, QgsProcessingAlgorithm):
    TYPES = ["Depth rasters", "Flood extent polygons", "FEMA flood zones", "HEC-RAS plan results"]
    UNITS_LIST = ["feet", "meters"]
    HELP_KEYS = {
        "AREA": "study_area",
        "FLOOD_TYPE": "flood_input",
        "EVENT_LAYERS": "event_layers",
        "RETURN_PERIODS": "return_periods",
        "HECRAS_PLANS": "hecras_plans",
        "FEMA_ZONES": "fema_zones",
        "FEMA_WSE": "fema_wse",
        "GROUND_DEM": "ground_dem",
        "GROUND_UNITS": "ground_units",
        "HECRAS_CRS": "hecras_crs",
        "DEPTH_UNITS": "depth_units",
        "MIN_DEPTH_FT": "min_depth_ft",
        "BUILDINGS": "buildings",
        "BLOCK_GROUPS": "block_groups",
        "POP_FIELD": "population_field",
        "ROADS": "roads",
        "STREAMS": "streams",
        "HOSPITALS": "hospitals",
        "SCHOOLS": "schools",
        "RUN_LOSS": "run_loss",
        "RUN_ACCESS": "run_access",
        "BUFFER_MI": "buffer_mi",
        "MIN_CLOSURE_FT": "min_closure_ft",
        "CRS": "output_crs",
        "OUTPUT": "output_gpkg",
        "ADD_TO_MAP": "add_to_map",
    }

    def name(self):
        return "run_assessment"

    def displayName(self):
        return "Run Flood Risk Assessment"

    def createInstance(self):
        return RunAssessment()

    def initAlgorithm(self, config=None):
        self._add(QgsProcessingParameterVectorLayer("AREA", "Study area boundary", [POLY]))
        self._add(QgsProcessingParameterEnum("FLOOD_TYPE", "Flood input type", self.TYPES, defaultValue=0))
        self._add(
            QgsProcessingParameterMultipleLayers(
                "EVENT_LAYERS", "Flood layers (same order as the return periods)", ANY_LAYER, optional=True
            )
        )
        self._add(
            QgsProcessingParameterString(
                "RETURN_PERIODS", "Return periods in years, same order (e.g. 10, 50, 100, 500)", optional=True
            )
        )
        self._add(
            QgsProcessingParameterMultipleLayers(
                "HECRAS_PLANS",
                "HEC-RAS plan results files (.pNN.hdf), same order as the return periods",
                FILE,
                optional=True,
            )
        )
        self._add(
            QgsProcessingParameterVectorLayer(
                "FEMA_ZONES", "FEMA flood zones (S_FLD_HAZ_AR), for flood input type FEMA", [POLY], optional=True
            )
        )
        self._add(
            QgsProcessingParameterMultipleLayers(
                "FEMA_WSE", "FEMA cross-sections / BFE lines (optional, FEMA route)", LINE, optional=True
            )
        )
        self._add(
            QgsProcessingParameterRasterLayer(
                "GROUND_DEM", "Ground elevation raster (optional; FEMA and HEC-RAS routes)", optional=True
            )
        )
        self._add(QgsProcessingParameterEnum("GROUND_UNITS", "Ground elevation units", self.UNITS_LIST, defaultValue=0))
        self._add(
            QgsProcessingParameterCrs(
                "HECRAS_CRS", "HEC-RAS model coordinate system (only if the plan doesn't record one)", optional=True
            )
        )
        self._add(QgsProcessingParameterEnum("DEPTH_UNITS", "Depth units", self.UNITS_LIST, defaultValue=0))
        self._add(
            QgsProcessingParameterNumber(
                "MIN_DEPTH_FT", "Minimum depth counted as flooded (ft)", DOUBLE, 1.0, minValue=0
            )
        )
        self._add(QgsProcessingParameterVectorLayer("BUILDINGS", "Buildings (points)", [POINT], optional=True))
        self._add(QgsProcessingParameterVectorLayer("BLOCK_GROUPS", "Census block groups", [POLY], optional=True))
        self._add(
            QgsProcessingParameterField(
                "POP_FIELD",
                "Population field (blank to detect)",
                parentLayerParameterName="BLOCK_GROUPS",
                type=NUMERIC,
                optional=True,
            )
        )
        self._add(QgsProcessingParameterVectorLayer("ROADS", "Roads", [LINE], optional=True))
        self._add(QgsProcessingParameterVectorLayer("STREAMS", "Streams (for bridges)", [LINE], optional=True))
        self._add(QgsProcessingParameterVectorLayer("HOSPITALS", "Hospitals", [POINT], optional=True))
        self._add(QgsProcessingParameterVectorLayer("SCHOOLS", "Schools", [POINT], optional=True))
        self._add(QgsProcessingParameterBoolean("RUN_LOSS", "Estimate dollar loss", True))
        self._add(QgsProcessingParameterBoolean("RUN_ACCESS", "Analyze hospital access", True))
        self._add(
            QgsProcessingParameterNumber(
                "BUFFER_MI", "Road network reach beyond the study area (mi)", DOUBLE, 3.0, minValue=0
            )
        )
        self._add(
            QgsProcessingParameterNumber(
                "MIN_CLOSURE_FT", "Road closure length (ft of a block under water)", DOUBLE, 100.0, minValue=0
            )
        )
        self._add(QgsProcessingParameterCrs("CRS", "Working coordinate system (blank = local UTM zone)", optional=True))
        self._add(QgsProcessingParameterFileDestination("OUTPUT", "Output GeoPackage", "GeoPackage (*.gpkg)"))
        self._add(QgsProcessingParameterBoolean("ADD_TO_MAP", "Add results to the map", True))

    def _return_periods(self, parameters, context):
        text = self.parameterAsString(parameters, "RETURN_PERIODS", context) or ""
        try:
            return [float(x) for x in text.replace(";", ",").split(",") if x.strip()]
        except ValueError:
            raise QgsProcessingException(
                "Return periods must be numbers separated by commas, such as 10, 50, 100, 500."
            ) from None

    def processAlgorithm(self, parameters, context, feedback):
        fb = _engine()

        def lyr(name):
            return self.parameterAsVectorLayer(parameters, name, context)

        kind = self.TYPES[self.parameterAsEnum(parameters, "FLOOD_TYPE", context)]
        if kind == "FEMA flood zones":
            zones = lyr("FEMA_ZONES")
            if zones is None:
                raise QgsProcessingException(
                    "Choose the FEMA flood zones layer (S_FLD_HAZ_AR). Download National Data can get it."
                )
            flood = {
                "fema_zones": _source(zones),
                "ground_units": self.UNITS_LIST[self.parameterAsEnum(parameters, "GROUND_UNITS", context)],
            }
            wse = self.parameterAsLayerList(parameters, "FEMA_WSE", context)
            if wse:
                flood["fema_wse_lines"] = [_source(layer) for layer in wse]
            dem = self.parameterAsRasterLayer(parameters, "GROUND_DEM", context)
            if dem is not None:
                flood["ground_elevation"] = dem.source()
        elif kind == "HEC-RAS plan results":
            plans = self.parameterAsFileList(parameters, "HECRAS_PLANS", context)
            rps = self._return_periods(parameters, context)
            if not plans:
                raise QgsProcessingException("Choose at least one HEC-RAS plan results file (ProjectName.pNN.hdf).")
            if len(rps) != len(plans):
                raise QgsProcessingException(
                    f"You chose {len(plans)} plan file(s) but {len(rps)} return period(s). Give one return period per "
                    "plan, in the same order."
                )
            spec = {"plans": [{"name": f"{rp:g}yr", "return_period": rp, "path": path} for path, rp in zip(plans, rps)]}
            dem = self.parameterAsRasterLayer(parameters, "GROUND_DEM", context)
            if dem is not None:
                spec["terrain"] = dem.source()
                spec["ground_units"] = self.UNITS_LIST[self.parameterAsEnum(parameters, "GROUND_UNITS", context)]
            hcrs = self.parameterAsCrs(parameters, "HECRAS_CRS", context)
            if hcrs.isValid():
                spec["crs"] = hcrs.authid() or hcrs.toWkt()
            flood = {"hecras": spec, "min_depth_ft": self.parameterAsDouble(parameters, "MIN_DEPTH_FT", context)}
        else:
            layers = self.parameterAsLayerList(parameters, "EVENT_LAYERS", context)
            rps = self._return_periods(parameters, context)
            if not layers:
                raise QgsProcessingException("Choose at least one flood layer.")
            if len(rps) != len(layers):
                raise QgsProcessingException(
                    f"You chose {len(layers)} flood layer(s) but {len(rps)} return period(s). Give one return period "
                    "per layer, in the same order."
                )
            flood = {
                "events": [
                    {"name": f"{rp:g}yr", "return_period": rp, "source": _source(layer)}
                    for layer, rp in zip(layers, rps)
                ],
                "depth_units": self.UNITS_LIST[self.parameterAsEnum(parameters, "DEPTH_UNITS", context)],
                "min_depth_ft": self.parameterAsDouble(parameters, "MIN_DEPTH_FT", context),
            }

        layer_cfg = {
            k: _source(lyr(p))
            for k, p in (
                ("buildings", "BUILDINGS"),
                ("block_groups", "BLOCK_GROUPS"),
                ("roads", "ROADS"),
                ("streams", "STREAMS"),
            )
            if lyr(p)
        }
        fac = {n: _source(lyr(p)) for n, p in (("Hospitals", "HOSPITALS"), ("Schools", "SCHOOLS")) if lyr(p)}
        if fac:
            layer_cfg["facilities"] = fac
        stages = ["exposure"]
        if self.parameterAsBoolean(parameters, "RUN_LOSS", context):
            stages.append("loss")
        if self.parameterAsBoolean(parameters, "RUN_ACCESS", context):
            stages.append("access")
        crs = self.parameterAsCrs(parameters, "CRS", context)
        popf = self.parameterAsString(parameters, "POP_FIELD", context)
        cfg = {
            "study_area": _source(lyr("AREA")),
            "crs": crs.authid() if crs.isValid() else "auto",
            "flood": flood,
            "layers": layer_cfg,
            "fields": {"population": popf} if popf else {},
            "stages": stages,
            "access": {
                "buffer_mi": self.parameterAsDouble(parameters, "BUFFER_MI", context),
                "min_closure_ft": self.parameterAsDouble(parameters, "MIN_CLOSURE_FT", context),
            },
            "output": {"gpkg": self.parameterAsFileOutput(parameters, "OUTPUT", context), "overwrite": True},
        }
        try:
            result = fb.run(cfg, emit=_feedback_emit(feedback))
        except fb.FreeBoardError as exc:
            raise QgsProcessingException(str(exc)) from exc
        if self.parameterAsBoolean(parameters, "ADD_TO_MAP", context):
            _load_layers(
                context,
                result["gpkg"],
                ("block_groups", "flood_extents", "roads", "buildings", "facilities_hospitals", "facilities_schools"),
                "FreeBoard",
            )
        feedback.pushInfo("Summary tables: " + result["tables"])
        return {"OUTPUT": result["gpkg"]}


class DownloadNationalData(_HelpMixin, QgsProcessingAlgorithm):
    DATASETS = [
        ("buildings", "Buildings (NSI)"),
        ("fema_zones", "FEMA flood zones"),
        ("block_groups", "Census block groups"),
        ("roads", "Roads"),
        ("streams", "Streams (NHD)"),
        ("hospitals", "Hospitals"),
        ("schools", "Schools"),
    ]
    HELP_KEYS = {
        "AREA": "dl_study_area",
        "HUC12": "dl_huc12",
        "DATASETS": "dl_datasets",
        "BUFFER_MI": "dl_buffer_mi",
        "OUTPUT": "dl_output",
        "ADD_TO_MAP": "dl_add_to_map",
    }
    SUMMARY_ATTR = "DOWNLOAD_SUMMARY"
    USAGE_ATTR = "DOWNLOAD_USAGE"

    def name(self):
        return "download_national_data"

    def displayName(self):
        return "Download National Data"

    def createInstance(self):
        return DownloadNationalData()

    def initAlgorithm(self, config=None):
        self._add(QgsProcessingParameterVectorLayer("AREA", "Study area boundary", [POLY], optional=True))
        self._add(QgsProcessingParameterString("HUC12", "Or HUC-12 watershed code(s)", optional=True))
        self._add(
            QgsProcessingParameterEnum(
                "DATASETS",
                "Datasets",
                [label for _, label in self.DATASETS],
                allowMultiple=True,
                defaultValue=list(range(len(self.DATASETS))),
            )
        )
        self._add(
            QgsProcessingParameterNumber(
                "BUFFER_MI", "Roads and hospitals reach beyond the study area (mi)", DOUBLE, 3.0, minValue=0
            )
        )
        self._add(QgsProcessingParameterFileDestination("OUTPUT", "Output GeoPackage", "GeoPackage (*.gpkg)"))
        self._add(QgsProcessingParameterBoolean("ADD_TO_MAP", "Add the layers to the map", True))

    def processAlgorithm(self, parameters, context, feedback):
        fb = _engine()
        from freeboard_flood.fetch import fetch

        area = self.parameterAsVectorLayer(parameters, "AREA", context)
        huc = (self.parameterAsString(parameters, "HUC12", context) or "").replace(";", ",").strip()
        if (area is None) == (not huc):
            raise QgsProcessingException("Give either a study area layer or one or more HUC-12 codes.")
        datasets = [self.DATASETS[i][0] for i in self.parameterAsEnums(parameters, "DATASETS", context)]
        out = self.parameterAsFileOutput(parameters, "OUTPUT", context)
        try:
            counts = fetch(
                out,
                study_area=_source(area) if area is not None else None,
                huc12=huc or None,
                datasets=datasets,
                buffer_mi=self.parameterAsDouble(parameters, "BUFFER_MI", context),
                overwrite=False,
                emit=_feedback_emit(feedback),
            )
        except fb.FreeBoardError as exc:
            raise QgsProcessingException(str(exc)) from exc
        if self.parameterAsBoolean(parameters, "ADD_TO_MAP", context):
            _load_layers(
                context,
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
                "National",
            )
        return {"OUTPUT": out}
