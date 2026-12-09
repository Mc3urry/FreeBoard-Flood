SUMMARY = (
    "Counts the buildings, people, road miles and critical facilities in each flood event's "
    "floodplain, estimates dollar loss and expected annual loss, and finds who loses a dry road "
    "route to a hospital, for any US study area. Map layers and summary tables go to one GeoPackage."
)

DOWNLOAD_SUMMARY = (
    "Downloads the national datasets FreeBoard needs for any US study area: USACE National Structure "
    "Inventory buildings, FEMA flood zones, 2020 Census block groups, roads, hospitals and schools, "
    "into one GeoPackage ready for Run Flood Risk Assessment."
)

DOWNLOAD_USAGE = [
    "Give either a study area layer or one or more HUC-12 watershed codes (find them in the USGS "
    "National Map viewer, Watershed Boundary Dataset).",
    "Needs an internet connection. A watershed of about 50 square miles takes 5 to 15 minutes, "
    "most of it FEMA flood zones and buildings.",
    "Every source is a public US government service: USACE NSI, FEMA National Flood Hazard Layer, "
    "Census TIGERweb, HIFLD hospitals and NCES schools.",
]

USAGE = [
    "Every input can be in any coordinate system. FreeBoard reprojects everything to the "
    "local UTM zone, so areas and lengths are accurate anywhere in the US.",
    "Only the study area, the flood events and the output are required. Leave out any "
    "exposure layer you don't have, and its part of the report is skipped.",
    "Dollar loss needs water depth (depth rasters, HEC-RAS plans, or FEMA zones with base flood elevations) and "
    "buildings with values, such as NSI buildings from Download National Data. Hospital access "
    "needs roads and hospitals.",
    "Fields FreeBoard adds all start with FB_. FB_RANK is the most frequent event that floods "
    "a feature (1 = the most frequent event, 0 = not flooded), so one filter drives a map or dashboard.",
    "To check an install, run the tool on sample_data/synthetic/ and compare with sample_data/README.md.",
]

PARAMS = {
    "study_area": (
        "Study area boundary",
        "The area to assess, usually a watershed (for example a HUC-12 from the USGS Watershed "
        "Boundary Dataset) or a city limit. Polygon layer. If it has several polygons they are "
        "merged into one, and slivers smaller than 0.1% of the total area are dropped with a warning.",
    ),
    "flood_input": (
        "Flood input type",
        "How the floods are described. Depth rasters: grids of water depth, such as HEC-RAS "
        "RAS Mapper depth exports; cells at least as deep as the minimum depth count as flooded. "
        "Flood extent polygons: the flooded area already drawn as polygons, such as a HEC-RAS "
        "inundation boundary (no depth, so no dollar loss). FEMA flood zones: the flood hazard zones "
        "layer of a FEMA flood map; the 1% zones become the 100-yr event and the 0.2% zones the 500-yr event, "
        "or, when the cross-sections carry the flood study's profiles, a depth grid for each profile. "
        "HEC-RAS plan results: computed 2D plans (ProjectName.pNN.hdf) read directly, with no RAS Mapper export.",
    ),
    "events_rasters": (
        "Flood events (depth rasters)",
        "One row per flood event. Return period: average years between floods this large, such as "
        "10, 50, 100 or 500; must be more than 1 (100 = a 1% chance each year). Depth raster: that "
        "event's depth grid. Event name (optional): used in output field names; leave blank for "
        "names like 100yr. Rows can be in any order; FreeBoard sorts them from most to least frequent.",
    ),
    "events_extents": (
        "Flood events (extent polygons)",
        "One row per flood event. Return period: average years between floods this large, such as "
        "10, 50, 100 or 500; must be more than 1. Flood extent: a polygon layer of that event's "
        "flooded area; overlapping polygons are fine, overlaps are counted once. Event name "
        "(optional): leave blank for names like 100yr. Rows can be in any order.",
    ),
    "events_hecras": (
        "Flood events (HEC-RAS plans)",
        "One row per flood event. Return period: average years between floods this large, such as 10, "
        "100 or 500. Plan results: the computed plan's results file, ProjectName.pNN.hdf, from HEC-RAS 6 "
        "or later (one plan per event); its 2D flow areas are read, 1D reaches are not. Event name (optional): leave "
        "blank for names like 100yr. FreeBoard builds a depth grid from each plan's maximum water "
        "surface the way RAS Mapper draws a sloping surface (Sloping, Cell Corners), so the results match a "
        "RAS Mapper depth export of the same plan and terrain.",
    ),
    "hecras_plans": (
        "HEC-RAS plan results files",
        "The computed plans' results files, ProjectName.pNN.hdf (one plan per event), from HEC-RAS 6 or "
        "later; their 2D flow areas are read, 1D reaches are not. List them in the same order as the return periods "
        "below. FreeBoard builds a depth grid from each plan's maximum water surface the way RAS Mapper "
        "draws a sloping surface (Sloping, Cell Corners).",
    ),
    "hecras_crs": (
        "HEC-RAS model coordinate system",
        "Only needed when the plan file doesn't record its coordinate system (RAS Mapper projection not "
        "set) and no ground elevation raster is given. Otherwise FreeBoard reads it from the plan file, "
        "the project's .rasmap file, or the ground elevation raster.",
    ),
    "event_layers": (
        "Flood layers",
        "The flood layer for each event: depth rasters or extent polygons, matching Flood input type. "
        "List them in the same order as the return periods below. Overlapping polygons are fine; "
        "overlaps are counted once.",
    ),
    "return_periods": (
        "Return periods",
        "The return period in years of each flood layer above, in the same order, separated by "
        "commas: for example 10, 50, 100, 500. Each must be more than 1 (100 = a 1% chance each "
        "year). Events are named from these, such as 100yr, and those names appear in the output fields.",
    ),
    "fema_zones": (
        "FEMA flood zones",
        "The flood hazard zones layer (S_FLD_HAZ_AR) of a FEMA flood map, from the FEMA Map Service "
        "Center or Download National Data. Zones A, AE, AH, AO and V make up the 100-yr (1%) event; "
        "those plus the shaded X zones (0.2%) make up the 500-yr event. Depth for dollar loss comes "
        "from each zone's base flood elevation (STATIC_BFE) minus the ground elevation, or from the "
        "zone's depth in AO zones. With flood profiles on the cross-sections and a ground elevation "
        "raster, every profile (10, 25, 50, 100 and 500-yr, whichever the study has) becomes its own event.",
    ),
    "fema_wse": (
        "FEMA cross-sections and BFE lines",
        "Optional but needed for dollar loss along streams: FEMA cross-sections (S_XS, with the 1% water "
        "surface in WSEL_REG) and/or base flood elevation lines (S_BFE, ELEV), or the fema_wse_lines layer "
        "from Download National Data. Most riverine AE zones carry no single flood elevation, so the 1% "
        "water surface is interpolated linearly between the lines crossing the same floodplain. "
        "Cross-sections may also carry the Flood Insurance Study's other profiles, as WSEL_10PCT, "
        "WSEL_4PCT, WSEL_2PCT, WSEL_1PCT and WSEL_02PCT fields or as the FIRM database's L_XS_Elev table "
        "joined one row per profile (EVENT_TYP, WSEL); with a ground elevation raster each profile "
        "becomes a depth grid and its own flood event.",
    ),
    "ground_dem": (
        "Ground elevation raster",
        "Optional. A DEM used for ground elevation under each building when working out depth in FEMA "
        "zones (depth = base flood elevation - ground). Leave blank to use the buildings' own ground "
        "elevation field, such as NSI GROUND_ELV. Should be in NAVD 88, like FEMA's elevations. "
        "Needed to map FEMA flood profiles (10, 50 and 500-yr water surfaces on the cross-sections). "
        "For HEC-RAS plans: the model's own terrain raster (the .tif in its Terrain folder) gives the "
        "same depths as RAS Mapper; leave blank to download USGS 3DEP elevation for the model's area.",
    ),
    "ground_units": (
        "Ground elevation units",
        "The units of the ground elevation raster's values. USGS 3DEP DEMs are in meters; HEC-RAS "
        "terrain in a US-units project is usually in feet. When FreeBoard downloads 3DEP itself it "
        "sets this for you.",
    ),
    "depth_units": (
        "Depth units",
        "The units of the depth rasters' cell values. HEC-RAS projects set up in US units write feet; "
        "SI projects write meters. FreeBoard warns if the deepest cell is over 150 ft, a sign the "
        "units are wrong. Not used for extent polygons.",
    ),
    "min_depth_ft": (
        "Minimum depth counted as flooded",
        "Water shallower than this is not counted as flooded. Always in feet, even when the rasters "
        "are in meters. 1 ft (the default) leaves out the thin sheet of water at a flood's edge; "
        "use 0 to count any wet cell. Used for depth rasters and HEC-RAS plans.",
    ),
    "buildings": (
        "Buildings",
        "Building locations as points. A building is exposed if it falls in the flooded area. "
        "For dollar loss the layer also needs a structure value field (VAL_STRUCT), and ideally "
        "contents value (VAL_CONT), occupancy type (OCCTYPE), foundation height in feet (FOUND_HT) "
        "and stories (NUM_STORY): the USACE National Structure Inventory (NSI) has all of them, and "
        "Download National Data gets it. Footprints can be converted to points first.",
    ),
    "block_groups": (
        "Census block groups",
        "Block group polygons with a population field. People exposed are estimated by areal "
        "weighting: a block group's population times the share of its area that floods. Block groups "
        "that cross the study area boundary are kept whole. If a housing-units field is present "
        "(HU_TOTAL or B25001_001E) housing units are reported too. Source: Census TIGER/Line block "
        "groups joined to ACS table B01003.",
    ),
    "population_field": (
        "Population field",
        "The block groups' total-population field. Leave blank and FreeBoard looks for POP_TOTAL, "
        "B01003_001E, TOTAL_POP, TOTPOP, POP2020, POPULATION or POP (any capitalization).",
    ),
    "roads": (
        "Roads",
        "Road centerlines. Roads are clipped to the study area, and FreeBoard reports the miles of "
        "road under water in each event. Source: Census TIGER/Line roads or OpenStreetMap. A BRIDGE "
        "field (Y/N) marks bridges, which stay open over flood water.",
    ),
    "streams": (
        "Streams (for bridges)",
        "Optional stream lines, such as USGS NHD flowlines (the streams layer from Download National Data). "
        "When the roads have no BRIDGE field, every place a road crosses a stream is treated as a bridge "
        "or culvert: 200 ft of road there stays open, and only flooding on the approaches beyond it can "
        "close the road.",
    ),
    "hospitals": (
        "Hospitals",
        "Hospital points. Reports how many are in each event's flooded area, with names (from a "
        "NAME or FAC_NAME field) in facilities.csv, and are the destinations for hospital access. "
        "Include hospitals just outside the study area so routes there count. Source: HIFLD Hospitals.",
    ),
    "schools": (
        "Schools",
        "School points. Reports how many are in each event's flooded area, with names in "
        "facilities.csv. Source: HIFLD or NCES public and private schools.",
    ),
    "run_loss": (
        "Estimate dollar loss",
        "Damage to each building's structure and contents in each event, from the water depth above "
        "its first floor and USACE depth-damage curves for its occupancy type, and the expected annual "
        "loss (EAL) across events. Needs water depth and building values.",
    ),
    "run_access": (
        "Analyze hospital access",
        "For each event, which buildings lose every dry road route to an open hospital, how many people "
        "that is, and how much longer the trip gets for everyone else. Flooded roads are closed and "
        "flooded hospitals are treated as closed. Needs roads and hospitals.",
    ),
    "buffer_mi": (
        "Road network reach",
        "How far past the study area boundary roads and hospitals are used for routing, in miles. "
        "Residents often drive out of a watershed to reach a hospital; 3 miles is the default.",
    ),
    "min_closure_ft": (
        "Road closure length",
        "How much of a road segment (usually one block) must be under water before it counts as closed, "
        "in feet; 100 ft by default. Keeps a single wet cell at a curb inlet from closing a street. Results "
        "from rain-on-grid depth rasters, which put water on many streets, depend strongly on this number, "
        "so FreeBoard also reruns access at 0, 100 and 200 ft and writes the range to "
        "access_by_closure_length.csv. 0 closes a road at any water.",
    ),
    "output_crs": (
        "Working coordinate system",
        "The coordinate system for measuring areas and lengths and for the output layers. Leave blank "
        "to use the UTM zone at the study area's center, which is accurate anywhere in the US. Pick a "
        "projected system (such as a State Plane zone) only to match other work; latitude/longitude "
        "systems are rejected.",
    ),
    "output_gpkg": (
        "Output GeoPackage",
        "The .gpkg file for the results. To rerun with the same name, first remove the previous "
        "run's layers from the map: a GeoPackage that's open in the map can't be replaced. Contents: study area, "
        "flood extents, and each exposure layer with its "
        "FB_ fields, plus buildings_long (one row per building per event) for dashboards. "
        "summary_by_event.csv and facilities.csv go in a folder named <output name>_tables beside it. "
        "The file opens in both ArcGIS Pro and QGIS.",
    ),
    "dl_study_area": (
        "Study area boundary",
        "The area to download data for: any polygon layer. Leave blank and type HUC-12 codes instead to "
        "use USGS watershed boundaries.",
    ),
    "dl_huc12": (
        "HUC-12 watershed codes",
        "One or more 12-digit HUC-12 codes, separated by commas, for example 030501030102 (Little Sugar "
        "Creek, Charlotte). The watersheds are merged into one study area. Used when no study area "
        "layer is given.",
    ),
    "dl_datasets": (
        "Datasets",
        "Which layers to download. Buildings: USACE National Structure Inventory, with values, "
        "occupancy and foundation heights for dollar loss. FEMA flood zones: National Flood Hazard "
        "Layer 1% and 0.2% zones. Block groups: 2020 Census population and housing units. Roads: "
        "Census TIGER/Line roads cars can use. Streams: USGS NHD flowlines, used to find bridges. "
        "Hospitals: open general acute care, critical access "
        "and children's hospitals (HIFLD). Schools: NCES public and private schools.",
    ),
    "dl_buffer_mi": (
        "Reach beyond the study area",
        "Roads, hospitals and flood zones are downloaded this far past the boundary (miles), so "
        "hospital access can route to hospitals just outside it.",
    ),
    "dl_output": (
        "Output GeoPackage",
        "The .gpkg file for the downloaded layers. Feed its layers straight into Run Flood Risk "
        "Assessment: study_area, fema_zones (flood input type FEMA flood zones), buildings, "
        "block_groups, roads, streams, hospitals and schools. If a download stops partway (a "
        "government server can drop the connection), run the tool again with the same output file: it "
        "keeps the layers already downloaded and continues. To start over, delete the file first.",
    ),
    "dl_add_to_map": (
        "Add the layers to the map",
        "Adds the downloaded layers to the current map when the download finishes.",
    ),
    "add_to_map": (
        "Add results to the map",
        "Adds the flood extents and exposure layers to the current map when the run finishes.",
    ),
}


def text(key):
    return PARAMS[key][1]
