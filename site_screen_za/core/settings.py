"""Default screening assumptions for SITE-SCREEN ZA.

Every number here is a screening value, editable in the tool's dialog. None of
them replaces a specialist study, a servitude survey or the competent
authority's view. Sources are given next to each value.
"""

VERSION = "0.1.0"

# Files expected in the data folder. They are the RE-SITE ZA / GeoReady
# prepared inputs (Albers equal-area centred on the Northern Cape, 250 m grid).
DATA_FILES = {
    "vectors": "re_site_za.gpkg",
    "slope": "slope.tif",          # degrees, from Copernicus DEM GLO-90
    "pvout": "pvout.tif",          # kWh/kWp/yr, Global Solar Atlas 2.0
    "landcover": "landcover.tif",  # DFFE SANLC 2022 class codes
}

DEFAULTS = {
    "target_mw": 100.0,            # size of the project being looked for, MWdc
    "min_project_mw": 20.0,        # below this a site is not worth a study
    "max_slope_deg": 10.0,         # farm-scale PV; GeoReady uses 15 at province scale
    "road_trunk_m": 60.0,          # SANRAL building restriction line, national roads
    "road_other_m": 30.0,          # provincial primary/secondary roads (screening value)
    "powerline_m": 0.0,            # 0 = use the servitude half-widths by voltage below
    "river_m": 100.0,              # NWA GN 509 regulated area of a watercourse
    "settlement_m": 1000.0,        # from a town point (glare, noise, visual)
    "protected_buffer_m": 0.0,     # extra buffer around protected areas
    "min_patch_ha": 20.0,          # buildable fragments smaller than this are dropped
    # Bolinger & Bolinger (2022), IEEE J. Photovoltaics: fixed-tilt 0.87 MWdc/ha
    # of fenced area, internal roads included.
    "density_mwdc_per_ha": 0.87,
    # Share of buildable land a layout can use (drainage lines, odd shapes,
    # access). A screening assumption.
    "usable_share": 0.8,
    "min_pvout": 1900.0,           # kWh/kWp/yr; as GeoReady
    "max_grid_km": 20.0,           # beyond this a connection line gets expensive
    "min_kv": 132.0,               # substations and lines counted as the grid
    "reea_search_km": 5.0,         # other EIA applications looked for within this distance
}

# SANLC 2022 codes excluded for PV (same list as RE-SITE ZA and GeoReady):
# 1-2 forest/thicket, 5-7 plantations, 14-24 water and wetlands, 29 coastal
# dunes, 30 riverbeds, 32-41 cropland, 47-67 built-up, 68-72 mines and
# landfills, 73 fallow wetland fields.
EXCLUDED_LANDCOVER = [1, 2, "5-7", "14-24", 29, 30, "32-41", "47-73"]

# Typical Eskom/NTCSA servitude widths halved, in metres from the line centre.
# Screening values: confirm the registered servitude on the title deed.
POWERLINE_HALF_WIDTH_BY_KV = [
    (765, 40.0),
    (400, 27.5),
    (220, 23.5),   # 220 and 275 kV
    (132, 15.5),
    (0, 11.0),     # 66 kV and below
]

# Constraint reasons, in the order area is attributed: a hectare inside a
# protected area AND on a steep slope counts once, against the reason listed
# first. Legal prohibitions come first, then land, then engineering setbacks.
REASONS = [
    ("protected", "Protected area", "#5E7A4F"),
    ("landcover", "Land cover (water, cropland, built-up...)", "#B5B0A6"),
    ("river", "River setback", "#6F95B5"),
    ("slope", "Slope above limit", "#8A8F8C"),
    ("powerline", "Power line servitude", "#8C6BB1"),
    ("road", "Road setback", "#C47F5A"),
    ("settlement", "Settlement setback", "#9C6B6B"),
    ("fragment", "Fragment below minimum size", "#D3D0C8"),
]
REASON_KEYS = [r[0] for r in REASONS]
REASON_LABEL = {k: lab for k, lab, _ in REASONS}
REASON_COLOUR = {k: col for k, _, col in REASONS}

BUILDABLE_COLOUR = "#D9AE4A"
SITE_COLOUR = "#1F1F1F"

CREDITS = (
    "Map and analysis: Seabilwe Tilodi, SITE-SCREEN ZA {version}. "
    "Data: WDPA (UNEP-WCMC & IUCN), DFFE SANLC 2022 and REEA, CSIR REDZ, "
    "NTCSA GCCA 2025, Global Solar Atlas (World Bank/Solargis), Copernicus DEM, "
    "OpenStreetMap contributors. Imagery: Esri, Maxar, Earthstar Geographics."
)

CITATION = (
    "Tilodi, S.P.L. (2026). SITE-SCREEN ZA: solar PV site screening toolbox for QGIS "
    f"(Version {VERSION}) [Computer software]. https://github.com/seabilwe/site-screen-za"
)
