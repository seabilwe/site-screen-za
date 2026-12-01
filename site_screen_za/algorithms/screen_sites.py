"""Processing algorithm: screen one or many candidate solar PV sites."""

import os

from qgis.core import (
    QgsProcessing,
    QgsProcessingAlgorithm,
    QgsProcessingContext,
    QgsProcessingException,
    QgsProcessingParameterBoolean,
    QgsProcessingParameterDefinition,
    QgsProcessingParameterFeatureSource,
    QgsProcessingParameterField,
    QgsProcessingParameterFile,
    QgsProcessingParameterFolderDestination,
    QgsProcessingParameterNumber,
    QgsProcessingOutputFile,
    QgsProcessingOutputFolder,
    QgsSettings,
)

from ..core import engine, outputs, rules
from ..core import settings as S

SETTING_DATA = "site_screen_za/data_folder"

NUMBERS = [
    # key, label, advanced (defaults come from settings.DEFAULTS)
    ("target_mw", "Target project size (MWdc)", False),
    ("max_slope_deg", "Maximum slope (degrees)", False),
    ("road_trunk_m", "Setback from national/trunk roads (m)", False),
    ("road_other_m", "Setback from other main roads (m)", False),
    ("powerline_m", "Power line setback (m); 0 = servitude half-width by voltage", False),
    ("river_m", "Setback from rivers (m)", False),
    ("settlement_m", "Setback from towns (m)", False),
    ("protected_buffer_m", "Buffer around protected areas (m)", True),
    ("min_patch_ha", "Smallest buildable patch kept (ha)", True),
    ("min_project_mw", "Smallest project worth studying (MWdc)", True),
    ("density_mwdc_per_ha", "Capacity density (MWdc per ha)", True),
    ("usable_share", "Share of buildable land a layout can use (0-1)", True),
    ("min_pvout", "Minimum PVOUT (kWh/kWp/yr)", True),
    ("max_grid_km", "Distance to substation before it is flagged (km)", True),
    ("min_kv", "Lowest voltage counted as grid (kV)", True),
    ("reea_search_km", "Search distance for other EIA applications (km)", True),
]


class ScreenSites(QgsProcessingAlgorithm):
    INPUT = "INPUT"
    NAME_FIELD = "NAME_FIELD"
    DATA = "DATA_FOLDER"
    SLOPE = "SLOPE_RASTER"
    PDF = "MAKE_MAPS"
    PPTX = "MAKE_SLIDES"
    BASEMAP = "BASEMAP"
    OUT = "OUTPUT_FOLDER"

    def name(self):
        return "screen_pv_sites"

    def displayName(self):
        return "Screen solar PV sites"

    def group(self):
        return "Site screening"

    def groupId(self):
        return "screening"

    def shortHelpString(self):
        return (
            "Screens one or many candidate sites (farm or project boundaries) for "
            "a utility-scale solar PV plant in the Northern Cape and writes, in one run:\n"
            "- a GeoPackage of constraints and buildable land, styled\n"
            "- an Excel schedule: ranked summary, hectares lost to each constraint, "
            "and every assumption with input checksums\n"
            "- an A4 PDF map per site, and a PowerPoint deck if python-pptx is installed\n"
            "- run.json, the record needed to repeat the run\n\n"
            "Constraints: protected areas, excluded land cover (SANLC 2022), river, "
            "road, power line and town setbacks, and slope. Each hectare is counted "
            "once, against the first constraint in that order. Each site is then "
            "measured for buildable area, indicative MWdc, PVOUT, distance to a "
            "substation, its GCCA 2025 limit, REDZ share and other EIA applications, "
            "and gets a status: Proceed, Review or Stop.\n\n"
            "Data folder: the RE-SITE ZA / GeoReady data/prepared folder "
            "(re_site_za.gpkg, slope.tif, pvout.tif, landcover.tif).\n\n"
            "Screening only. It does not replace specialist studies, a servitude "
            "survey or the competent authority's decision."
        )

    def createInstance(self):
        return ScreenSites()

    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFeatureSource(
            self.INPUT, "Candidate sites (polygons)", [QgsProcessing.TypeVectorPolygon]))
        self.addParameter(QgsProcessingParameterField(
            self.NAME_FIELD, "Site name field", parentLayerParameterName=self.INPUT,
            optional=True))
        self.addParameter(QgsProcessingParameterFile(
            self.DATA, "Data folder (RE-SITE ZA prepared data)",
            behavior=QgsProcessingParameterFile.Folder,
            defaultValue=QgsSettings().value(SETTING_DATA, "")))
        for key, label, advanced in NUMBERS:
            par = QgsProcessingParameterNumber(
                key.upper(), label, QgsProcessingParameterNumber.Double,
                defaultValue=S.DEFAULTS[key], minValue=0.0)
            if advanced:
                par.setFlags(par.flags() | QgsProcessingParameterDefinition.FlagAdvanced)
            self.addParameter(par)
        slope = QgsProcessingParameterFile(
            self.SLOPE, "Finer slope raster in degrees (optional, same CRS as the data)",
            optional=True)
        slope.setFlags(slope.flags() | QgsProcessingParameterDefinition.FlagAdvanced)
        self.addParameter(slope)
        self.addParameter(QgsProcessingParameterBoolean(self.PDF, "Make a PDF map per site", True))
        self.addParameter(QgsProcessingParameterBoolean(self.PPTX, "Make a PowerPoint deck", True))
        self.addParameter(QgsProcessingParameterBoolean(
            self.BASEMAP, "Satellite imagery under the maps (needs internet)", True))
        self.addParameter(QgsProcessingParameterFolderDestination(self.OUT, "Output folder"))

        self.addOutput(QgsProcessingOutputFile("GPKG", "GeoPackage"))
        self.addOutput(QgsProcessingOutputFile("XLSX", "Excel schedule"))
        self.addOutput(QgsProcessingOutputFile("PPTX_FILE", "PowerPoint deck"))
        self.addOutput(QgsProcessingOutputFolder("MAPS", "Maps folder"))

    def processAlgorithm(self, parameters, context, feedback):
        source = self.parameterAsSource(parameters, self.INPUT, context)
        if source is None or source.featureCount() == 0:
            raise QgsProcessingException("The site layer has no features.")
        name_field = self.parameterAsString(parameters, self.NAME_FIELD, context)
        folder = self.parameterAsFile(parameters, self.DATA, context)
        slope = self.parameterAsFile(parameters, self.SLOPE, context) or None
        out = self.parameterAsString(parameters, self.OUT, context)
        os.makedirs(out, exist_ok=True)
        p = {key: self.parameterAsDouble(parameters, key.upper(), context)
             for key, _, _ in NUMBERS}
        if not 0 < p["usable_share"] <= 1:
            raise QgsProcessingException("Usable share must be between 0 and 1.")

        try:
            data = engine.Data(folder, slope)
        except engine.DataError as e:
            raise QgsProcessingException(str(e))
        QgsSettings().setValue(SETTING_DATA, folder)

        feats = list(source.getFeatures())
        results = []
        for i, f in enumerate(feats):
            if feedback.isCanceled():
                break
            name = str(f[name_field]) if name_field and f[name_field] not in (None, "") else f"Site {f.id()}"
            sid = str(f["site_id"]) if "site_id" in f.fields().names() and f["site_id"] else str(f.id())
            g = engine.to_data_crs(f.geometry(), source.sourceCrs(), data)
            try:
                results.append(engine.screen_site(data, g, sid, name, p, feedback))
            except engine.DataError as e:
                feedback.reportError(f"{name}: {e}")
            feedback.setProgress(60.0 * (i + 1) / len(feats))
        if not results:
            raise QgsProcessingException("No site could be screened.")

        order = rules.rank([r.metrics for r in results])
        for n, m in enumerate(order, 1):
            m["rank"] = n
        results.sort(key=lambda r: r.metrics["rank"])

        gpkg = os.path.join(out, "site_screening.gpkg")
        layers = outputs.build_layers(results, data.crs)
        outputs.write_gpkg(layers, gpkg)
        feedback.pushInfo(f"GeoPackage: {gpkg}")

        prov = outputs.provenance(data, source.sourceName() if hasattr(source, "sourceName") else "")
        xlsx = os.path.join(out, "site_screening.xlsx")
        outputs.write_xlsx(results, p, prov, xlsx)
        feedback.pushInfo(f"Excel: {xlsx}")
        feedback.setProgress(70)

        maps = os.path.join(out, "maps")
        pngs = {}
        if self.parameterAsBool(parameters, self.PDF, context):
            os.makedirs(maps, exist_ok=True)
            basemap = self.parameterAsBool(parameters, self.BASEMAP, context)
            for i, r in enumerate(results):
                base = os.path.join(maps, f"{r.metrics['rank']:02d}_{outputs.slug(r.name)}")
                try:
                    outputs.make_map(r, data.crs, folder, base + ".pdf", base + ".png", basemap,
                                     map_png_path=base + "_map.png")
                    pngs[r.site_id] = base + "_map.png"
                except Exception as e:  # a map failure must not lose the tables
                    feedback.reportError(f"Map for {r.name} failed: {e}")
                feedback.setProgress(70 + 25.0 * (i + 1) / len(results))

        pptx = None
        if self.parameterAsBool(parameters, self.PPTX, context):
            pptx = outputs.write_pptx(results, pngs, os.path.join(out, "site_screening.pptx"))
            if pptx is None:
                feedback.pushWarning(
                    "python-pptx is not installed, so no slides were made. In the "
                    "OSGeo4W Shell run: python -m pip install --user python-pptx")

        outputs.write_run_record(results, p, prov,
                                 {"gpkg": gpkg, "xlsx": xlsx, "pptx": pptx, "maps": maps},
                                 os.path.join(out, "run.json"))

        for layer_name, title in (("buildable_land", "Buildable land"),
                                  ("constraints", "Constraints"),
                                  ("screened_sites", "Screened sites")):
            context.addLayerToLoadOnCompletion(
                f"{gpkg}|layername={layer_name}",
                QgsProcessingContext.LayerDetails(title, context.project(), title))
        feedback.setProgress(100)
        return {"GPKG": gpkg, "XLSX": xlsx, "PPTX_FILE": pptx, "MAPS": maps, self.OUT: out}
