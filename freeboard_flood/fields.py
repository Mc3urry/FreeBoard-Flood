from .errors import FreeBoardError

CANDIDATES = {
    "population": ["POP_TOTAL", "B01003_001E", "POP100", "TOTAL_POP", "TOTPOP", "POP2020", "POPULATION", "POP"],
    "housing_units": ["HU_TOTAL", "B25001_001E", "HU100", "HOUSING_UNITS", "TOTAL_HU", "HU"],
    "geoid": ["GEOID", "GEOID20", "GEOID10", "BG_GEOID", "FIPS"],
    "name": ["FAC_NAME", "NAME", "FACILITY_NAME", "SCH_NAME", "FULLNAME"],
    "occupancy": ["OCCTYPE", "OCC_CLS", "OCC_TYPE", "OCCUPANCY"],
    "structure_value": ["VAL_STRUCT", "IMPR_VAL", "IMPROVEMENT_VALUE", "BLDG_VALUE"],
    "content_value": ["VAL_CONT", "CONT_VAL", "CONTENT_VALUE"],
    "foundation_height": ["FOUND_HT", "FFH", "FIRST_FLOOR_HT"],
    "foundation_type": ["FOUND_TYPE", "FNDTYPE", "FOUNDATION_TYPE"],
    "num_stories": ["NUM_STORY", "NUM_STORIES", "STORIES"],
    "damage_category": ["ST_DAMCAT", "DAMCAT", "DAMAGE_CATEGORY"],
    "ground_elevation": ["GROUND_ELV", "GROUND_ELEV", "GRND_ELV_FT", "GROUND_FT"],
    "square_feet": ["SQFT", "SQFEET", "AREA_SQFT", "BLDG_SQFT"],
    "bridge": ["BRIDGE", "IS_BRIDGE"],
}


def find_field(gdf, role, layer_label, override=None, required=True):
    cols = {c.upper(): c for c in gdf.columns if c != gdf.geometry.name}
    if override:
        if override.upper() in cols:
            return cols[override.upper()]
        raise FreeBoardError(
            f"Field '{override}' isn't in {layer_label}. Fields there: {', '.join(sorted(cols.values())[:25])}"
        )
    matches = [cols[name.upper()] for name in CANDIDATES[role] if name.upper() in cols]
    for col in matches:
        values = gdf[col].dropna()
        if len(values) and values.astype(str).str.strip().ne("").any():
            return col
    if matches:
        return matches[0]
    if required:
        options = ", ".join(CANDIDATES[role])
        raise FreeBoardError(
            f"Couldn't find a {role.replace('_', ' ')} field in {layer_label}. "
            f"Looked for: {options}. Name the right field in the tool's field settings."
        )
    return None
