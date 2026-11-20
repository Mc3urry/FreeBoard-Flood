import datetime
import importlib.machinery
import importlib.util
import os
import sys
import types
from xml.sax.saxutils import escape, quoteattr

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("ui_help", os.path.join(HERE, "..", "freeboard_flood", "ui_help.py"))
ui_help = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ui_help)

TYPE_NAMES = {
    "GPFeatureLayer": "Feature Layer",
    "GPString": "String",
    "GPValueTable": "Value Table",
    "GPDouble": "Double",
    "Field": "Field",
    "GPCoordinateSystem": "Coordinate System",
    "DEFile": "File",
    "GPBoolean": "Boolean",
    "GPRasterLayer": "Raster Layer",
}
TOOLS = [
    ("RunAssessment", "Run Flood Risk Assessment", ui_help.SUMMARY, ui_help.USAGE),
    ("DownloadNationalData", "Download National Data", ui_help.DOWNLOAD_SUMMARY, ui_help.DOWNLOAD_USAGE),
]


class _Parameter:
    def __init__(self, displayName, name, datatype, parameterType, direction, **kwargs):
        self.displayName = displayName
        self.name = name
        self.datatype = datatype
        self.parameterType = parameterType
        self.direction = direction
        self.filter = types.SimpleNamespace(list=[], type=None)


def load_toolbox():
    sys.modules.setdefault("arcpy", types.SimpleNamespace(Parameter=_Parameter))
    loader = importlib.machinery.SourceFileLoader("freeboard_pyt", os.path.join(HERE, "FreeBoard.pyt"))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module


def tool_params(toolbox, cls):
    return [
        (p.name, p.displayName, p.parameterType, p.direction, TYPE_NAMES.get(p.datatype, p.datatype))
        for p in getattr(toolbox, cls)().getParameterInfo()
    ]


def html(*paragraphs):
    return escape("".join(f"<p>{escape(p)}</p>" for p in paragraphs))


def build(cls, display, summary, usage, params):
    now = datetime.datetime.now()
    d, t = now.strftime("%Y%m%d"), now.strftime("%H%M%S00")
    params = "\n".join(
        f"      <param name={quoteattr(n)} displayname={quoteattr(label)} type={quoteattr(kind)} "
        f"direction={quoteattr(direction)} datatype={quoteattr(dtype)} expression={quoteattr(n)}>\n"
        f"        <dialogReference>{html(ui_help.text(n))}</dialogReference>\n"
        f"        <pythonReference>{html(ui_help.text(n))}</pythonReference>\n"
        f"      </param>"
        for n, label, kind, direction, dtype in params
    )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<metadata xml:lang="en">
  <Esri>
    <CreaDate>{d}</CreaDate>
    <CreaTime>{t}</CreaTime>
    <ArcGISFormat>1.0</ArcGISFormat>
    <SyncOnce>TRUE</SyncOnce>
    <ModDate>{d}</ModDate>
    <ModTime>{t}</ModTime>
  </Esri>
  <tool name="{cls}" displayname="{display}" toolboxalias="freeboard" xmlns="">
    <parameters>
{params}
    </parameters>
    <summary>{html(summary)}</summary>
    <usage>{html(*usage)}</usage>
  </tool>
  <dataIdInfo>
    <idCitation><resTitle>{display}</resTitle></idCitation>
    <idAbs>{html(summary)}</idAbs>
    <searchKeys>
      <keyword>flood</keyword><keyword>exposure</keyword><keyword>floodplain</keyword>
      <keyword>HEC-RAS</keyword><keyword>FEMA</keyword><keyword>risk</keyword>
    </searchKeys>
  </dataIdInfo>
  <distInfo><distributor><distorFormat><formatName>ArcToolbox Tool</formatName></distorFormat></distributor></distInfo>
  <mdHrLv><ScopeCd value="005"/></mdHrLv>
</metadata>
"""


if __name__ == "__main__":
    toolbox = load_toolbox()
    for cls, display, summary, usage in TOOLS:
        params = tool_params(toolbox, cls)
        missing = [n for n, *_ in params if n not in ui_help.PARAMS]
        if missing:
            raise SystemExit(f"No help text for {', '.join(missing)} in freeboard_flood/ui_help.py")
        out = os.path.join(HERE, f"FreeBoard.{cls}.pyt.xml")
        with open(out, "w", encoding="utf-8") as f:
            f.write(build(cls, display, summary, usage, params))
        print(f"Wrote {out} ({len(params)} inputs)")
