import json
import os
import sqlite3
from xml.sax.saxutils import quoteattr

import numpy as np

RES = (253, 174, 107)
COM = (49, 130, 189)
IND = (117, 107, 177)
PUB = (49, 163, 84)
DAMCAT = [("RES", "Residential", RES), ("COM", "Commercial", COM), ("IND", "Industrial", IND), ("PUB", "Public", PUB)]
FLOOD = {10: (8, 81, 156), 25: (33, 113, 181), 50: (66, 146, 198), 100: (107, 174, 214), 500: (198, 219, 239)}
DEPTH_BREAKS = [
    (1, "under 1 ft", (222, 235, 247)),
    (2, "1 - 2 ft", (158, 202, 225)),
    (4, "2 - 4 ft", (107, 174, 214)),
    (6, "4 - 6 ft", (49, 130, 189)),
    (10, "6 - 10 ft", (8, 81, 156)),
    (99, "over 10 ft", (8, 48, 107)),
]
FEMA_CLASSES = [
    (("AE", "FLOODWAY"), "Regulatory floodway", (0, 112, 192), 70, "hatch"),
    (("AE", None), "1% annual chance (Zone AE)", (0, 169, 230), 45, "solid"),
    (("A", None), "1% annual chance (Zone A)", (115, 205, 240), 45, "solid"),
    (("X", "0.2 PCT ANNUAL CHANCE FLOOD HAZARD"), "0.2% annual chance (shaded X)", (255, 170, 0), 40, "solid"),
    (("X", "AREA OF MINIMAL FLOOD HAZARD"), "Minimal flood hazard (Zone X)", (255, 255, 255), 0, "none"),
]
FEMA_KEYS = ["floodway", "AE", "A", "X500", "X"]
FEMA_EXPR = (
    "CASE WHEN \"ZONE_SUBTY\" = 'FLOODWAY' THEN 'floodway' WHEN \"FLD_ZONE\" = 'AE' THEN 'AE' "
    "WHEN \"FLD_ZONE\" = 'A' THEN 'A' WHEN \"ZONE_SUBTY\" LIKE '0.2%' THEN 'X500' ELSE 'X' END"
)
MM_TO_PT = 2.835


def specs():
    s = {
        "study_area": {"geom": "fill", "single": {"fill": None, "line": (30, 30, 30), "width": 0.9}},
        "city_limits": {"geom": "fill", "single": {"fill": None, "line": (110, 110, 110), "width": 0.5, "dash": True}},
        "streams": {
            "geom": "line",
            "field": "FCODE",
            "classes": [
                (46006, "Perennial stream", (43, 123, 186), 0.7),
                (46003, "Intermittent stream", (90, 160, 216), 0.4),
            ],
        },
        "roads": {
            "geom": "line",
            "field": "ROAD_CLASS",
            "classes": [
                ("Highway", "Highway", (217, 95, 14), 1.0),
                ("Arterial", "Arterial", (82, 82, 82), 0.6),
                ("Collector", "Collector", (115, 115, 115), 0.45),
                ("Local", "Local street", (170, 170, 170), 0.25),
            ],
        },
        "buildings": {
            "geom": "marker",
            "field": "st_damcat",
            "classes": [(v, lbl, c, 1.1, "circle") for v, lbl, c in DAMCAT],
        },
        "building_footprints": {
            "geom": "fill",
            "field": "st_damcat",
            "classes": [(v, lbl, c, 0.1) for v, lbl, c in DAMCAT],
        },
        "block_groups": {"geom": "fill", "single": {"fill": None, "line": (128, 90, 160), "width": 0.4, "dash": True}},
        "hospitals": {
            "geom": "marker",
            "single": {"color": (215, 25, 28), "size": 4.2, "shape": "cross_fill"},
            "label": "NAME",
        },
        "schools": {
            "geom": "marker",
            "single": {"color": (1, 102, 94), "size": 3.0, "shape": "square"},
            "label": "NAME",
        },
        "fire_stations": {"geom": "marker", "single": {"color": (230, 85, 13), "size": 3.2, "shape": "triangle"}},
        "police_stations": {"geom": "marker", "single": {"color": (37, 52, 148), "size": 3.2, "shape": "diamond"}},
        "parks": {
            "geom": "fill",
            "single": {"fill": (161, 217, 155), "alpha": 60, "line": (49, 163, 84), "width": 0.3},
        },
        "fema_zones": {"geom": "fill", "fema": True},
        "fema_wse_lines": {
            "geom": "line",
            "field": "KIND",
            "classes": [
                ("cross-section", "Cross-section", (20, 20, 20), 0.35),
                ("BFE line", "Base flood elevation", (190, 30, 45), 0.45),
            ],
        },
        "hecras_2d_area": {"geom": "fill", "single": {"fill": None, "line": (0, 128, 128), "width": 0.6, "dash": True}},
    }
    for rp, c in FLOOD.items():
        s[f"flood_{rp}yr"] = {"geom": "fill", "single": {"fill": c, "alpha": 55, "line": c, "width": 0.2}}
    return s


def _rgba(c, alpha=100):
    return f"{c[0]},{c[1]},{c[2]},{int(round(alpha * 2.55))}"


def _hex(c):
    return f"#{c[0]:02x}{c[1]:02x}{c[2]:02x}"


def _opt(**kw):
    return "".join(f'<Option type="QString" name="{k}" value={quoteattr(str(v))}/>' for k, v in kw.items())


def _symbol(kind, n, layer_class, options):
    return (
        f'<symbol type="{kind}" name="{n}" alpha="1" clip_to_extent="1" force_rhr="0">'
        f'<layer class="{layer_class}" enabled="1" locked="0" pass="0"><Option type="Map">{options}</Option></layer>'
        "</symbol>"
    )


def _item(spec, cls=None):
    if cls is None:
        return spec["single"]
    _, label, color, size = cls[:4]
    if spec["geom"] == "fill":
        return {"fill": color, "alpha": 90, "line": tuple(int(v * 0.6) for v in color), "width": size}
    if spec["geom"] == "line":
        return {"color": color, "width": size, "dash": label.startswith("Base flood")}
    return {"color": color, "size": size, "shape": cls[4]}


def _qgis_symbol(geom, item, n):
    if geom == "fill":
        fill, brush = item.get("fill"), item.get("brush", "solid")
        style = "no" if fill is None or brush == "none" else ("b_diagonal" if brush == "hatch" else "solid")
        options = _opt(
            color=_rgba(fill or (0, 0, 0), item.get("alpha", 100) if fill is not None else 0),
            style=style,
            outline_color=_rgba(item.get("line", (60, 60, 60))),
            outline_width=item.get("width", 0.2),
            outline_width_unit="MM",
            outline_style="dash" if item.get("dash") else "solid",
            joinstyle="round",
        )
        return _symbol("fill", n, "SimpleFill", options)
    if geom == "line":
        options = _opt(
            line_color=_rgba(item["color"]),
            line_width=item["width"],
            line_width_unit="MM",
            line_style="dash" if item.get("dash") else "solid",
            capstyle="round",
            joinstyle="round",
        )
        return _symbol("line", n, "SimpleLine", options)
    options = _opt(
        name=item.get("shape", "circle"),
        color=_rgba(item["color"]),
        outline_color="255,255,255,255",
        outline_width=0.3,
        outline_width_unit="MM",
        size=item["size"],
        size_unit="MM",
    )
    return _symbol("marker", n, "SimpleMarker", options)


def _categorized(attr, cats, syms):
    return (
        f'<renderer-v2 type="categorizedSymbol" attr={quoteattr(attr)} symbollevels="0" enableorderby="0" '
        f'forceraster="0"><categories>{"".join(cats)}</categories><symbols>{"".join(syms)}</symbols></renderer-v2>'
    )


def qml(spec):
    labels = spec.get("label")
    if spec.get("fema"):
        cats, syms = [], []
        for n, ((_, label, color, alpha, brush), key) in enumerate(zip(FEMA_CLASSES, FEMA_KEYS)):
            cats.append(f'<category symbol="{n}" value="{key}" label={quoteattr(label)} render="true"/>')
            item = {
                "fill": color,
                "alpha": alpha,
                "line": color if brush != "none" else (180, 180, 180),
                "width": 0.15,
                "brush": brush,
            }
            syms.append(_qgis_symbol("fill", item, n))
        body = _categorized(FEMA_EXPR, cats, syms)
    elif "single" in spec:
        body = (
            '<renderer-v2 type="singleSymbol" symbollevels="0" enableorderby="0" forceraster="0"><symbols>'
            f"{_qgis_symbol(spec['geom'], spec['single'], 0)}</symbols></renderer-v2>"
        )
    else:
        cats, syms = [], []
        for n, cls in enumerate(spec["classes"]):
            cats.append(
                f'<category symbol="{n}" value={quoteattr(str(cls[0]))} label={quoteattr(cls[1])} render="true"/>'
            )
            syms.append(_qgis_symbol(spec["geom"], _item(spec, cls), n))
        body = _categorized(spec["field"], cats, syms)
    if labels:
        body += (
            f'<labeling type="simple"><settings calloutType="simple"><text-style fieldName="{labels}" isExpression="0" '
            'fontFamily="Arial" fontSize="8" fontSizeUnit="Point" fontWeight="75" textColor="30,30,30,255" '
            'textOpacity="1"><text-buffer bufferDraw="1" bufferSize="0.8" bufferSizeUnits="MM" '
            'bufferColor="255,255,255,255" bufferOpacity="0.9"/></text-style><placement placement="1" dist="1.6" '
            'distUnits="MM" quadOffset="2"/><rendering scaleVisibility="1" scaleMin="80000" scaleMax="0" obstacle="1"/>'
            "</settings></labeling>"
        )
    return (
        "<!DOCTYPE qgis PUBLIC 'http://mrcc.com/qgis.dtd' 'SYSTEM'>\n"
        f'<qgis version="3.34.0" styleCategories="AllStyleCategories" labelsEnabled="{1 if labels else 0}">'
        f"{body}<blendMode>0</blendMode><layerOpacity>1</layerOpacity></qgis>\n"
    )


def raster_qml(kind, lo=0.0, hi=1.0):
    if kind == "hillshade":
        renderer = (
            '<rasterrenderer type="singlebandgray" grayBand="1" gradient="BlackToWhite" opacity="0.55" alphaBand="-1">'
            "<contrastEnhancement><minValue>0</minValue><maxValue>255</maxValue>"
            "<algorithm>StretchToMinimumMaximum</algorithm></contrastEnhancement></rasterrenderer>"
        )
    elif kind == "dem":
        stops = [
            (0.0, (56, 128, 77)),
            (0.25, (141, 179, 96)),
            (0.5, (229, 216, 152)),
            (0.75, (196, 154, 107)),
            (1.0, (245, 240, 235)),
        ]
        items = "".join(
            f'<item alpha="255" value="{lo + f * (hi - lo):.1f}" label="{lo + f * (hi - lo):.0f} m" color="{_hex(c)}"/>'
            for f, c in stops
        )
        renderer = (
            f'<rasterrenderer type="singlebandpseudocolor" band="1" opacity="1" alphaBand="-1" '
            f'classificationMin="{lo:.1f}" classificationMax="{hi:.1f}"><rastershader><colorrampshader '
            f'colorRampType="INTERPOLATED" classificationMode="1" clip="0" minimumValue="{lo:.1f}" '
            f'maximumValue="{hi:.1f}" labelPrecision="0">{items}</colorrampshader></rastershader></rasterrenderer>'
        )
    else:
        items = "".join(
            f'<item alpha="255" value="{b}" label={quoteattr(lbl)} color="{_hex(c)}"/>' for b, lbl, c in DEPTH_BREAKS
        )
        renderer = (
            '<rasterrenderer type="singlebandpseudocolor" band="1" opacity="0.9" alphaBand="-1" classificationMin="0" '
            'classificationMax="99"><rastershader><colorrampshader colorRampType="DISCRETE" classificationMode="2" '
            f'clip="0" minimumValue="0" maximumValue="99" labelPrecision="0">{items}</colorrampshader></rastershader>'
            "</rasterrenderer>"
        )
    return (
        "<!DOCTYPE qgis PUBLIC 'http://mrcc.com/qgis.dtd' 'SYSTEM'>\n"
        f'<qgis version="3.34.0" styleCategories="AllStyleCategories"><pipe>{renderer}'
        '<rasterresampler maxOversampling="2"/></pipe><blendMode>0</blendMode></qgis>\n'
    )


def write_qgis(gpkg, layers):
    spec = specs()
    con = sqlite3.connect(gpkg)
    con.execute(
        "CREATE TABLE IF NOT EXISTS layer_styles (id INTEGER PRIMARY KEY AUTOINCREMENT, f_table_catalog TEXT(256), "
        "f_table_schema TEXT(256), f_table_name TEXT(256), f_geometry_column TEXT(256), styleName TEXT(30), "
        "styleQML TEXT, styleSLD TEXT, useAsDefault BOOLEAN, description TEXT, owner TEXT(30), ui TEXT(30), "
        "update_time DATETIME DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')))"
    )
    con.execute(
        "INSERT OR REPLACE INTO gpkg_contents (table_name, data_type, identifier, description, last_change) "
        "VALUES ('layer_styles', 'attributes', 'layer_styles', '', strftime('%Y-%m-%dT%H:%M:%fZ','now'))"
    )
    con.execute("DELETE FROM layer_styles")
    for name in layers:
        if name not in spec:
            continue
        col = con.execute("SELECT column_name FROM gpkg_geometry_columns WHERE table_name = ?", (name,)).fetchone()
        con.execute(
            "INSERT INTO layer_styles (f_table_catalog, f_table_schema, f_table_name, f_geometry_column, styleName, "
            "styleQML, styleSLD, useAsDefault, description, owner, ui) VALUES ('', '', ?, ?, ?, ?, '', 1, ?, '', '')",
            (name, col[0] if col else "geom", name, qml(spec[name]), "FreeBoard sample style"),
        )
    con.commit()
    con.close()


def _cim_color(c, alpha=100):
    return {"type": "CIMRGBColor", "values": [c[0], c[1], c[2], alpha]}


def _cim_stroke(color, width_mm, dash=False):
    stroke = {
        "type": "CIMSolidStroke",
        "enable": True,
        "capStyle": "Round",
        "joinStyle": "Round",
        "lineStyle3D": "Strip",
        "miterLimit": 10,
        "width": round(width_mm * MM_TO_PT, 2),
        "color": _cim_color(color),
    }
    if dash:
        stroke["effects"] = [
            {"type": "CIMGeometricEffectDashes", "dashTemplate": [6, 3], "lineDashEnding": "NoConstraint"}
        ]
    return stroke


def _shape(shape):
    if shape == "square":
        return [[-1, -1], [-1, 1], [1, 1], [1, -1], [-1, -1]]
    if shape == "triangle":
        return [[-1, -0.85], [0, 1], [1, -0.85], [-1, -0.85]]
    if shape == "diamond":
        return [[0, -1], [-1, 0], [0, 1], [1, 0], [0, -1]]
    if shape == "cross_fill":
        a, b = 0.32, 1.0
        return [
            [-a, -b],
            [-a, -a],
            [-b, -a],
            [-b, a],
            [-a, a],
            [-a, b],
            [a, b],
            [a, a],
            [b, a],
            [b, -a],
            [a, -a],
            [a, -b],
            [-a, -b],
        ]
    t = np.linspace(0, 2 * np.pi, 25)
    return [[round(float(np.cos(v)), 4), round(float(np.sin(v)), 4)] for v in t]


def _cim_symbol(geom, item):
    if geom == "fill":
        fill, brush = item.get("fill"), item.get("brush", "solid")
        layers = [_cim_stroke(item.get("line", (60, 60, 60)), item.get("width", 0.2), item.get("dash", False))]
        if fill is not None and brush == "hatch":
            hatch_line = {"type": "CIMLineSymbol", "symbolLayers": [_cim_stroke(fill, 0.25)]}
            layers.append(
                {"type": "CIMHatchFill", "enable": True, "rotation": 45, "separation": 5, "lineSymbol": hatch_line}
            )
        elif fill is not None and brush != "none":
            layers.append({"type": "CIMSolidFill", "enable": True, "color": _cim_color(fill, item.get("alpha", 100))})
        symbol = {"type": "CIMPolygonSymbol", "symbolLayers": layers}
    elif geom == "line":
        symbol = {
            "type": "CIMLineSymbol",
            "symbolLayers": [_cim_stroke(item["color"], item["width"], item.get("dash"))],
        }
    else:
        ring = [[x * 2, y * 2] for x, y in _shape(item.get("shape", "circle"))]
        fill = {
            "type": "CIMPolygonSymbol",
            "symbolLayers": [
                {"type": "CIMSolidStroke", "enable": True, "width": 0.6, "color": _cim_color((255, 255, 255))},
                {"type": "CIMSolidFill", "enable": True, "color": _cim_color(item["color"])},
            ],
        }
        marker = {
            "type": "CIMVectorMarker",
            "enable": True,
            "anchorPointUnits": "Relative",
            "dominantSizeAxis3D": "Y",
            "size": round(item["size"] * MM_TO_PT, 2),
            "billboardMode3D": "FaceNearPlane",
            "frame": {"xmin": -2, "ymin": -2, "xmax": 2, "ymax": 2},
            "markerGraphics": [{"type": "CIMMarkerGraphic", "geometry": {"rings": [ring]}, "symbol": fill}],
            "scaleSymbolsProportionally": True,
            "respectFrame": True,
        }
        symbol = {
            "type": "CIMPointSymbol",
            "symbolLayers": [marker],
            "haloSize": 1,
            "scaleX": 1,
            "angleAlignment": "Display",
        }
    return {"type": "CIMSymbolReference", "symbol": symbol}


def _unique_values(fields, classes):
    return {
        "type": "CIMUniqueValueRenderer",
        "fields": fields,
        "useDefaultSymbol": False,
        "polygonSymbolColorTarget": "Fill",
        "groups": [
            {
                "type": "CIMUniqueValueGroup",
                "heading": ", ".join(fields),
                "classes": [
                    {
                        "type": "CIMUniqueValueClass",
                        "label": label,
                        "patch": "Default",
                        "symbol": symbol,
                        "visible": True,
                        "values": [{"type": "CIMUniqueValue", "fieldValues": values}],
                    }
                    for values, label, symbol in classes
                ],
            }
        ],
    }


def _label_class(field):
    text = {
        "type": "CIMTextSymbol",
        "fontFamilyName": "Arial",
        "fontStyleName": "Bold",
        "height": 8,
        "haloSize": 1,
        "haloSymbol": {
            "type": "CIMPolygonSymbol",
            "symbolLayers": [{"type": "CIMSolidFill", "enable": True, "color": _cim_color((255, 255, 255))}],
        },
        "symbol": {
            "type": "CIMPolygonSymbol",
            "symbolLayers": [{"type": "CIMSolidFill", "enable": True, "color": _cim_color((30, 30, 30))}],
        },
    }
    return {
        "type": "CIMLabelClass",
        "expression": f"$feature.{field}",
        "expressionEngine": "Arcade",
        "name": "Default",
        "priority": -1,
        "visibility": True,
        "textSymbol": {"type": "CIMSymbolReference", "symbol": text},
        "maplexLabelPlacementProperties": {"type": "CIMMaplexLabelPlacementProperties", "featureType": "Point"},
        "standardLabelPlacementProperties": {"type": "CIMStandardLabelPlacementProperties", "featureType": "Point"},
    }


def _document(layer):
    return {
        "type": "CIMLayerDocument",
        "version": "3.1.0",
        "build": 41833,
        "layers": [layer["uRI"]],
        "layerDefinitions": [layer],
    }


def _common(name, title):
    return {
        "name": title,
        "uRI": f"CIMPATH=freeboard_sample/{name}.json",
        "expanded": False,
        "layerType": "Operational",
        "showLegends": True,
        "visibility": True,
        "displayCacheType": "Permanent",
        "maxDisplayCacheAge": 5,
        "showPopups": True,
        "serviceLayerID": -1,
        "refreshRate": -1,
        "refreshRateUnit": "esriTimeUnitsSeconds",
    }


def lyrx(name, spec, gpkg_path):
    if spec.get("fema"):
        classes = []
        for (zone, sub), label, color, alpha, brush in FEMA_CLASSES:
            item = {
                "fill": color,
                "alpha": alpha,
                "line": color if brush != "none" else (180, 180, 180),
                "width": 0.15,
                "brush": brush,
            }
            classes.append(([zone, sub or "<Null>"], label, _cim_symbol("fill", item)))
        renderer = _unique_values(["FLD_ZONE", "ZONE_SUBTY"], classes)
    elif "single" in spec:
        renderer = {
            "type": "CIMSimpleRenderer",
            "patch": "Default",
            "symbol": _cim_symbol(spec["geom"], spec["single"]),
        }
    else:
        classes = [([str(c[0])], c[1], _cim_symbol(spec["geom"], _item(spec, c))) for c in spec["classes"]]
        renderer = _unique_values([spec["field"]], classes)
    layer = {
        "type": "CIMFeatureLayer",
        **_common(name, name.replace("_", " ").capitalize()),
        "autoGenerateFeatureTemplates": True,
        "featureTable": {
            "type": "CIMFeatureTable",
            "displayField": spec.get("label") or "fid",
            "editable": True,
            "dataConnection": {
                "type": "CIMStandardDataConnection",
                "workspaceConnectionString": f"AUTHENTICATION_MODE=OSA;DATABASE={gpkg_path}",
                "workspaceFactory": "Sql",
                "dataset": f"main.{name}",
                "datasetType": "esriDTFeatureClass",
            },
            "studyAreaSpatialRel": "esriSpatialRelUndefined",
            "searchOrder": "esriSearchOrderSpatial",
        },
        "htmlPopupEnabled": True,
        "selectable": True,
        "featureCacheType": "Session",
        "renderer": renderer,
    }
    if spec.get("label"):
        layer["labelVisibility"] = True
        layer["labelClasses"] = [_label_class(spec["label"])]
    return _document(layer)


def depth_lyrx(name, folder_path, tif):
    breaks = [
        {"type": "CIMRasterClassBreak", "upperBound": float(b), "label": lbl, "color": _cim_color(c)}
        for b, lbl, c in DEPTH_BREAKS
    ]
    layer = {
        "type": "CIMRasterLayer",
        **_common(name, name.replace("_", " ")),
        "transparency": 10,
        "dataConnection": {
            "type": "CIMStandardDataConnection",
            "workspaceConnectionString": f"DATABASE={folder_path}",
            "workspaceFactory": "Raster",
            "dataset": tif,
            "datasetType": "esriDTAny",
        },
        "colorizer": {
            "type": "CIMRasterClassifyColorizer",
            "resamplingType": "NearestNeighbor",
            "noDataColor": {"type": "CIMRGBColor", "values": [255, 255, 255, 0]},
            "classificationMethod": "Manual",
            "classBreaks": breaks,
            "field": "Value",
            "normalizationType": "Nothing",
            "showInAscendingOrder": True,
            "colorRamp": {
                "type": "CIMLinearContinuousColorRamp",
                "colorSpace": {"type": "CIMICCColorSpace", "url": "Default RGB"},
                "fromColor": _cim_color(DEPTH_BREAKS[0][2]),
                "toColor": _cim_color(DEPTH_BREAKS[-1][2]),
            },
        },
    }
    return _document(layer)


def write_all(folder, gpkg, layers, dem_range, depth_tifs):
    write_qgis(gpkg, layers)
    with open(os.path.join(folder, "hillshade.qml"), "w", encoding="utf-8") as f:
        f.write(raster_qml("hillshade"))
    with open(os.path.join(folder, "ground_dem.qml"), "w", encoding="utf-8") as f:
        f.write(raster_qml("dem", *dem_range))
    out = os.path.join(folder, "arcgis_layers")
    os.makedirs(out, exist_ok=True)
    spec = specs()
    for name in layers:
        if name in spec:
            with open(os.path.join(out, f"{name}.lyrx"), "w", encoding="utf-8") as f:
                json.dump(lyrx(name, spec[name], r"..\cedar_fork.gpkg"), f, indent=1)
    for tif in depth_tifs:
        stem = os.path.splitext(tif)[0]
        with open(os.path.join(folder, f"{stem}.qml"), "w", encoding="utf-8") as f:
            f.write(raster_qml("depth"))
        with open(os.path.join(out, f"{stem}.lyrx"), "w", encoding="utf-8") as f:
            json.dump(depth_lyrx(stem, "..", tif), f, indent=1)
