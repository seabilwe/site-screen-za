"""Outputs: GeoPackage, Excel schedule, PDF/PNG map per site, PowerPoint, run record."""

import datetime as dt
import hashlib
import json
import os
import re

from osgeo import gdal, ogr
from qgis.core import (
    Qgis,
    QgsCategorizedSymbolRenderer,
    QgsFeature,
    QgsField,
    QgsFillSymbol,
    QgsGeometry,
    QgsLayoutExporter,
    QgsLayoutItem,
    QgsLayoutItemLabel,
    QgsLayoutItemLegend,
    QgsLayoutItemMap,
    QgsLayoutItemPage,
    QgsLayoutItemPicture,
    QgsLayoutItemScaleBar,
    QgsLayoutPoint,
    QgsLayoutSize,
    QgsLegendStyle,
    QgsLinePatternFillSymbolLayer,
    QgsLineSymbol,
    QgsMarkerSymbol,
    QgsPalLayerSettings,
    QgsPrintLayout,
    QgsProject,
    QgsRasterLayer,
    QgsRectangle,
    QgsRendererCategory,
    QgsSingleSymbolRenderer,
    QgsTextBufferSettings,
    QgsTextFormat,
    QgsUnitTypes,
    QgsVectorFileWriter,
    QgsVectorLayer,
    QgsVectorLayerSimpleLabeling,
)
from qgis.PyQt.QtCore import QMetaType
from qgis.PyQt.QtGui import QColor, QFont

from . import rules
from . import settings as S

IMAGERY = ("type=xyz&zmin=0&zmax=18&url=https://server.arcgisonline.com/ArcGIS/"
           "rest/services/World_Imagery/MapServer/tile/%7Bz%7D/%7By%7D/%7Bx%7D")
FONT = "Segoe UI"


def slug(text):
    return re.sub(r"[^A-Za-z0-9]+", "_", str(text)).strip("_").lower() or "site"


# -- layers ---------------------------------------------------------------

def _memory(kind, name, crs, fields):
    lyr = QgsVectorLayer(f"{kind}?crs={crs.authid() or 'wkt:' + crs.toWkt()}", name, "memory")
    if not lyr.crs().isValid() or lyr.crs() != crs:
        lyr.setCrs(crs)
    pr = lyr.dataProvider()
    pr.addAttributes([QgsField(n, t) for n, t in fields])
    lyr.updateFields()
    return lyr


def _add(lyr, geom, values):
    f = QgsFeature(lyr.fields())
    f.setGeometry(geom)
    for k, v in values.items():
        f[k] = v
    lyr.dataProvider().addFeature(f)


SITE_FIELDS = [
    ("site_id", QMetaType.Type.QString), ("name", QMetaType.Type.QString),
    ("status", QMetaType.Type.QString), ("rank", QMetaType.Type.Int),
    ("site_ha", QMetaType.Type.Double), ("excluded_ha", QMetaType.Type.Double),
    ("buildable_ha", QMetaType.Type.Double), ("largest_patch_ha", QMetaType.Type.Double),
    ("mwdc", QMetaType.Type.Double), ("pvout", QMetaType.Type.Double),
    ("slope_mean", QMetaType.Type.Double), ("grid_sub", QMetaType.Type.QString),
    ("grid_kv", QMetaType.Type.Double), ("grid_km", QMetaType.Type.Double),
    ("line_km", QMetaType.Type.Double), ("gcca_zone", QMetaType.Type.QString),
    ("gcca_limit_mw", QMetaType.Type.Double), ("gcca_binding", QMetaType.Type.QString),
    ("grid_mwdc", QMetaType.Type.Double), ("redz_share", QMetaType.Type.Double),
    ("reea_on_site", QMetaType.Type.Int), ("reea_nearby", QMetaType.Type.Int),
    ("flags", QMetaType.Type.QString),
]


def build_layers(results, crs, site_filter=None):
    """Memory layers for all sites (or one, if site_filter is a site_id)."""
    sites = _memory("Polygon", "Screened sites", crs, SITE_FIELDS)
    cons = _memory("MultiPolygon", "Constraints", crs, [
        ("site_id", QMetaType.Type.QString), ("reason", QMetaType.Type.QString),
        ("label", QMetaType.Type.QString), ("area_ha", QMetaType.Type.Double)])
    build = _memory("MultiPolygon", "Buildable land", crs, [
        ("site_id", QMetaType.Type.QString), ("patch", QMetaType.Type.Int),
        ("area_ha", QMetaType.Type.Double)])
    for r in results:
        m = r.metrics
        if site_filter is not None and r.site_id != site_filter:
            continue
        _add(sites, r.site, {
            "site_id": r.site_id, "name": r.name, "status": m["status"],
            "rank": m.get("rank"), "site_ha": m["site_ha"],
            "excluded_ha": m["excluded_ha"], "buildable_ha": m["buildable_ha"],
            "largest_patch_ha": m["largest_patch_ha"], "mwdc": m["indicative_mwdc"],
            "pvout": m["pvout_mean"], "slope_mean": m["slope_mean"],
            "grid_sub": m["grid_sub"], "grid_kv": m["grid_kv"], "grid_km": m["grid_km"],
            "line_km": m["line_km"], "gcca_zone": m["gcca_zone"],
            "gcca_limit_mw": m["gcca_limit_mw"], "gcca_binding": m["gcca_binding"],
            "grid_mwdc": m["grid_limited_mwdc"], "redz_share": m["redz_share"],
            "reea_on_site": m["reea_on_site"], "reea_nearby": m["reea_nearby"],
            "flags": "; ".join(m["flags"]),
        })
        for key in S.REASON_KEYS:
            g = r.constraints.get(key)
            if g is None or g.isEmpty():
                continue
            g = QgsGeometry(g)
            g.convertToMultiType()
            _add(cons, g, {"site_id": r.site_id, "reason": key,
                           "label": S.REASON_LABEL[key], "area_ha": g.area() / 1e4})
        for i, g in enumerate(r.buildable, 1):
            g = QgsGeometry(g)
            g.convertToMultiType()
            _add(build, g, {"site_id": r.site_id, "patch": i, "area_ha": g.area() / 1e4})
    for lyr in (sites, cons, build):
        lyr.updateExtents()
    style(sites, cons, build)
    return sites, cons, build


def style(sites, cons, build):
    cats = []
    for key, label, colour in S.REASONS:
        sym = QgsFillSymbol.createSimple({
            "color": colour, "outline_style": "no", "style": "solid"})
        sym.setOpacity(0.85)
        cats.append(QgsRendererCategory(key, sym, label))
    cons.setRenderer(QgsCategorizedSymbolRenderer("reason", cats))

    b = QgsFillSymbol.createSimple({
        "color": S.BUILDABLE_COLOUR, "outline_color": "#6E4E17",
        "outline_width": "0.4", "outline_width_unit": "MM"})
    b.setOpacity(0.5)
    build.setRenderer(QgsSingleSymbolRenderer(b))

    s = QgsFillSymbol.createSimple({
        "style": "no", "outline_color": "#FFFFFF", "outline_width": "1.4",
        "outline_width_unit": "MM"})
    # Keep the temporary symbol in a variable: calling .symbolLayer(0) on an
    # unnamed temporary lets Python free the symbol before .clone() runs.
    tmp = QgsFillSymbol.createSimple({
        "style": "no", "outline_color": S.SITE_COLOUR, "outline_width": "0.5",
        "outline_width_unit": "MM"})
    s.appendSymbolLayer(tmp.symbolLayer(0).clone())
    sites.setRenderer(QgsSingleSymbolRenderer(s))


def write_gpkg(layers, path):
    if os.path.exists(path):
        os.remove(path)
    for i, lyr in enumerate(layers):
        opts = QgsVectorFileWriter.SaveVectorOptions()
        opts.driverName = "GPKG"
        opts.layerName = slug(lyr.name())
        opts.actionOnExistingFile = (QgsVectorFileWriter.CreateOrOverwriteFile if i == 0
                                     else QgsVectorFileWriter.CreateOrOverwriteLayer)
        err = QgsVectorFileWriter.writeAsVectorFormatV3(
            lyr, path, QgsProject.instance().transformContext(), opts)
        if err[0] != QgsVectorFileWriter.NoError:
            raise RuntimeError(f"Writing {lyr.name()} failed: {err[1]}")
        # Store the style as the layer default so the GeoPackage opens styled.
        saved = QgsVectorLayer(f"{path}|layername={opts.layerName}", lyr.name(), "ogr")
        saved.setRenderer(lyr.renderer().clone())
        if hasattr(saved, "saveStyleToDatabaseV2"):
            saved.saveStyleToDatabaseV2(lyr.name(), "SITE-SCREEN ZA default", True, "")
        else:
            saved.saveStyleToDatabase(lyr.name(), "SITE-SCREEN ZA default", True, "")


# -- Excel ----------------------------------------------------------------

def _round(v, fmt):
    if v is None:
        return None
    if fmt == "0%":
        return round(100.0 * v)
    if fmt == "0":
        return int(round(v))
    if fmt == "0.0":
        return round(v, 1)
    return v


def _assumption_rows(params, provenance):
    rows = [(k, str(v)) for k, v in params.items()]
    rows.append(("excluded_landcover_codes", str(S.EXCLUDED_LANDCOVER)))
    rows.append(("powerline_half_width_by_kv",
                 ", ".join(f">={kv} kV: {m} m" for kv, m in S.POWERLINE_HALF_WIDTH_BY_KV)))
    rows.append(("area_attribution_order", " > ".join(S.REASON_LABEL[k] for k in S.REASON_KEYS)))
    rows += [(k, str(v)) for k, v in provenance.items()]
    rows.append(("cite_as", S.CITATION))
    return rows


def write_xlsx(results, params, provenance, path):
    """Summary, constraint breakdown and assumptions as three sheets.

    Formatted with XlsxWriter when it is installed (it comes with
    python-pptx); otherwise written plainly through GDAL."""
    if os.path.exists(path):
        os.remove(path)
    try:
        import xlsxwriter
    except ImportError:
        return _write_xlsx_ogr(results, params, provenance, path)

    wb = xlsxwriter.Workbook(path)
    head = wb.add_format({"bold": True, "text_wrap": True, "valign": "bottom",
                          "bottom": 1, "bg_color": "#F3EBD3"})
    fmts = {None: wb.add_format({"text_wrap": False}),
            "0": wb.add_format({"num_format": "#,##0"}),
            "0.0": wb.add_format({"num_format": "#,##0.0"}),
            "0%": wb.add_format({"num_format": "0%"})}
    status_fmt = {k: wb.add_format({"bold": True, "font_color": c}) for k, c in
                  (("Proceed", "#3F6B3A"), ("Review", "#9A6A12"), ("Stop", "#8E3B2F"))}

    ws = wb.add_worksheet("Summary")
    for j, (key, header, fmt) in enumerate(rules.SUMMARY_COLUMNS):
        ws.write(0, j, header, head)
        width = 60 if key == "flags" else (18 if fmt is None else 13)
        ws.set_column(j, j, width, fmts[fmt])
    ws.set_row(0, 48)
    for i, r in enumerate(results, 1):
        row = rules.summary_row(r.metrics)
        for j, (key, _, fmt) in enumerate(rules.SUMMARY_COLUMNS):
            v = row[key]
            if v is None:
                ws.write_blank(i, j, None)
            elif key == "status":
                ws.write(i, j, v, status_fmt.get(v))
            else:
                ws.write(i, j, v, fmts[fmt])
    ws.freeze_panes(1, 3)
    ws.autofilter(0, 0, len(results), len(rules.SUMMARY_COLUMNS) - 1)

    ws = wb.add_worksheet("Constraints")
    heads = (["Site"] + [S.REASON_LABEL[k] + " (ha)" for k in S.REASON_KEYS]
             + ["Excluded total (ha)", "Buildable (ha)", "Site area (ha)"])
    for j, h in enumerate(heads):
        ws.write(0, j, h, head)
    ws.set_column(0, 0, 18)
    ws.set_column(1, len(heads) - 1, 14, fmts["0.0"])
    ws.set_row(0, 48)
    for i, r in enumerate(results, 1):
        m = r.metrics
        vals = ([r.name] + [m[f"{k}_ha"] for k in S.REASON_KEYS]
                + [m["excluded_ha"], m["buildable_ha"], m["site_ha"]])
        for j, v in enumerate(vals):
            ws.write(i, j, v)
    ws.freeze_panes(1, 1)

    ws = wb.add_worksheet("Assumptions")
    ws.write(0, 0, "Item", head)
    ws.write(0, 1, "Value", head)
    ws.set_column(0, 0, 30)
    ws.set_column(1, 1, 90)
    for i, (k, v) in enumerate(_assumption_rows(params, provenance), 1):
        ws.write(i, 0, k)
        ws.write(i, 1, v)
    wb.close()
    return path


def _write_xlsx_ogr(results, params, provenance, path):
    drv = ogr.GetDriverByName("XLSX")
    ds = drv.CreateDataSource(path)

    lyr = ds.CreateLayer("Summary", geom_type=ogr.wkbNone)
    cols = []
    for key, header, fmt in rules.SUMMARY_COLUMNS:
        if fmt == "0%":
            header += " (%)"
        ftype = ogr.OFTString if fmt is None else (ogr.OFTInteger if fmt in ("0", "0%") else ogr.OFTReal)
        lyr.CreateField(ogr.FieldDefn(header, ftype))
        cols.append((key, header, fmt))
    for r in results:
        row = rules.summary_row(r.metrics)
        f = ogr.Feature(lyr.GetLayerDefn())
        for key, header, fmt in cols:
            v = _round(row[key], fmt)
            if v is not None:
                f.SetField(header, v)
        lyr.CreateFeature(f)

    lyr = ds.CreateLayer("Constraints", geom_type=ogr.wkbNone)
    lyr.CreateField(ogr.FieldDefn("Site", ogr.OFTString))
    for key in S.REASON_KEYS:
        lyr.CreateField(ogr.FieldDefn(S.REASON_LABEL[key] + " (ha)", ogr.OFTReal))
    lyr.CreateField(ogr.FieldDefn("Excluded total (ha)", ogr.OFTReal))
    lyr.CreateField(ogr.FieldDefn("Buildable (ha)", ogr.OFTReal))
    lyr.CreateField(ogr.FieldDefn("Site area (ha)", ogr.OFTReal))
    for r in results:
        m = r.metrics
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetField("Site", r.name)
        for key in S.REASON_KEYS:
            f.SetField(S.REASON_LABEL[key] + " (ha)", round(m[f"{key}_ha"], 1))
        f.SetField("Excluded total (ha)", round(m["excluded_ha"], 1))
        f.SetField("Buildable (ha)", round(m["buildable_ha"], 1))
        f.SetField("Site area (ha)", round(m["site_ha"], 1))
        lyr.CreateFeature(f)

    lyr = ds.CreateLayer("Assumptions", geom_type=ogr.wkbNone)
    lyr.CreateField(ogr.FieldDefn("Item", ogr.OFTString))
    lyr.CreateField(ogr.FieldDefn("Value", ogr.OFTString))
    for k, v in _assumption_rows(params, provenance):
        f = ogr.Feature(lyr.GetLayerDefn())
        f.SetField("Item", k)
        f.SetField("Value", v)
        lyr.CreateFeature(f)
    ds = None


# -- map ------------------------------------------------------------------

def _text(layout, text, x, y, w, h, size, bold=False, colour="#1F1F1F"):
    item = QgsLayoutItemLabel(layout)
    item.setText(text)
    fmt = QgsTextFormat()
    font = QFont(FONT)
    font.setBold(bold)
    fmt.setFont(font)
    fmt.setSize(size)
    fmt.setSizeUnit(Qgis.RenderUnit.Points)
    fmt.setColor(QColor(colour))
    item.setTextFormat(fmt)
    item.attemptMove(QgsLayoutPoint(x, y, QgsUnitTypes.LayoutMillimeters))
    item.attemptResize(QgsLayoutSize(w, h, QgsUnitTypes.LayoutMillimeters))
    layout.addLayoutItem(item)
    return item


def _outline(layer, colour, width="0.45", style="solid", fill=None):
    props = {"style": "no" if fill is None else "solid", "outline_color": colour,
             "outline_width": width, "outline_width_unit": "MM", "outline_style": style}
    if fill is not None:
        props["color"] = fill
    layer.setRenderer(QgsSingleSymbolRenderer(QgsFillSymbol.createSimple(props)))


def _legend_text(legend, component, size, bold=False):
    st = legend.style(component)
    tf = st.textFormat()
    font = QFont(FONT)
    font.setBold(bold)
    tf.setFont(font)
    tf.setSize(size)
    tf.setSizeUnit(Qgis.RenderUnit.Points)
    st.setTextFormat(tf)
    legend.setStyle(component, st)


def make_map(result, crs, data_folder, pdf_path, png_path, basemap=True, map_png_path=None):
    """A4 landscape map of one site: constraints, buildable land, grid and
    permitting context. Optionally also a map-only PNG for slides."""
    proj = QgsProject()
    proj.setCrs(crs)
    sites, cons, build = build_layers([result], crs, site_filter=result.site_id)
    sites.setName("Site boundary")
    gpkg = os.path.join(data_folder, S.DATA_FILES["vectors"])

    def src(name, title, subset=None):
        # GDAL can log harmless "unable to open database file" noise when the
        # same GeoPackage is already open in this process; keep the log clean.
        gdal.PushErrorHandler("CPLQuietErrorHandler")
        try:
            lyr = QgsVectorLayer(f"{gpkg}|layername={name}", title, "ogr")
            if subset:
                lyr.setSubsetString(subset)
        finally:
            gdal.PopErrorHandler()
        if not lyr.isValid():
            raise RuntimeError(f"Could not open layer {name} for the map")
        return lyr

    roads = src("roads", "Main roads")
    roads.setRenderer(QgsSingleSymbolRenderer(QgsLineSymbol.createSimple(
        {"color": "#F2EBDD", "width": "0.5", "width_unit": "MM"})))
    lines = src("power_lines", "Power lines")
    lines.setRenderer(QgsSingleSymbolRenderer(QgsLineSymbol.createSimple(
        {"color": "#3D2466", "width": "0.45", "width_unit": "MM", "line_style": "dash"})))
    subs = src("substations", "Substations", "\"name\" <> '' AND \"kv\" >= 66")
    subs.setRenderer(QgsSingleSymbolRenderer(QgsMarkerSymbol.createSimple(
        {"name": "square", "color": "#FFFFFF", "outline_color": "#1F1F1F",
         "outline_width": "0.5", "size": "3.2"})))
    lab = QgsPalLayerSettings()
    lab.fieldName = "name"
    tf = QgsTextFormat()
    tf.setFont(QFont(FONT))
    tf.setSize(8)
    buf = QgsTextBufferSettings()
    buf.setEnabled(True)
    buf.setSize(1)
    tf.setBuffer(buf)
    lab.setFormat(tf)
    subs.setLabeling(QgsVectorLayerSimpleLabeling(lab))
    subs.setLabelsEnabled(True)

    # Context, so every flag on the panel can be seen on the map
    protected = src("protected", "Protected area boundaries")
    _outline(protected, "#5E7A4F", "0.6")
    reea = src("reea", "Other EIA applications (live)",
               "\"status\" NOT IN ('Withdrawn/Lapsed', 'Refused')")
    _outline(reea, "#E07B39", "0.4", "dash")
    redz = src("redz", "Renewable Energy Development Zone (hatched)")
    hatch = QgsLinePatternFillSymbolLayer()
    hatch.setLineAngle(45)
    hatch.setDistance(3.5)
    hatch.setLineWidth(0.3)
    hatch.setColor(QColor(31, 95, 122, 150))
    edge = QgsFillSymbol.createSimple({"style": "no", "outline_color": "#1F5F7A",
                                       "outline_width": "0.6", "outline_style": "dash"})
    redz_sym = QgsFillSymbol()
    redz_sym.changeSymbolLayer(0, hatch)
    redz_sym.appendSymbolLayer(edge.symbolLayer(0).clone())
    redz.setRenderer(QgsSingleSymbolRenderer(redz_sym))

    # REDZ hatch sits under the buildable fill so it stays quiet inside the site.
    layers = [sites, subs, lines, roads, reea, protected, build, cons, redz]
    for lyr in layers:
        proj.addMapLayer(lyr, False)
    if basemap:
        img = QgsRasterLayer(IMAGERY, "Imagery", "wms")
        if img.isValid():
            proj.addMapLayer(img, False)
            layers.append(img)
    root = proj.layerTreeRoot()
    for lyr in layers:
        root.addLayer(lyr)

    layout = QgsPrintLayout(proj)
    layout.initializeDefaults()
    page = layout.pageCollection().page(0)
    page.setPageSize("A4", page.Orientation.Landscape)

    mx, my, mw, mh = 8, 8, 190, 194
    mp = QgsLayoutItemMap(layout)
    mp.attemptMove(QgsLayoutPoint(mx, my, QgsUnitTypes.LayoutMillimeters))
    mp.attemptResize(QgsLayoutSize(mw, mh, QgsUnitTypes.LayoutMillimeters))
    mp.setCrs(crs)
    mp.setLayers(layers)
    ext = QgsRectangle(result.site.boundingBox())
    ext.scale(1.25)
    ratio = mw / mh
    cx, cy = ext.center().x(), ext.center().y()
    if ext.width() / ext.height() < ratio:
        half = ext.height() * ratio / 2
        ext = QgsRectangle(cx - half, ext.yMinimum(), cx + half, ext.yMaximum())
    else:
        half = ext.width() / ratio / 2
        ext = QgsRectangle(ext.xMinimum(), cy - half, ext.xMaximum(), cy + half)
    mp.setExtent(ext)
    mp.setFrameEnabled(True)
    layout.addLayoutItem(mp)

    sb = QgsLayoutItemScaleBar(layout)
    sb.setStyle("Line Ticks Up")
    sb.setLinkedMap(mp)
    sb.setUnits(QgsUnitTypes.DistanceKilometers)
    sb.setUnitLabel("km")
    sb.setNumberOfSegments(2)
    sb.setNumberOfSegmentsLeft(0)
    sb.applyDefaultSize(QgsUnitTypes.DistanceKilometers)
    sbf = sb.textFormat()
    sbf.setSize(8)
    sb.setTextFormat(sbf)
    sb.attemptMove(QgsLayoutPoint(mx + 4, my + mh - 13, QgsUnitTypes.LayoutMillimeters))
    sb.setBackgroundEnabled(True)
    sb.setBackgroundColor(QColor(255, 255, 255, 210))
    layout.addLayoutItem(sb)

    arrow = QgsLayoutItemPicture(layout)
    arrow.setPicturePath(":/images/north_arrows/layout_default_north_arrow.svg")
    arrow.attemptMove(QgsLayoutPoint(mx + mw - 13, my + 4, QgsUnitTypes.LayoutMillimeters))
    arrow.attemptResize(QgsLayoutSize(9, 11, QgsUnitTypes.LayoutMillimeters))
    arrow.setBackgroundEnabled(True)
    arrow.setBackgroundColor(QColor(255, 255, 255, 210))
    layout.addLayoutItem(arrow)
    map_items = {mp, sb, arrow}

    m = result.metrics
    px, pw = 205, 84
    _text(layout, result.name, px, 10, pw, 12, 17, bold=True)
    _text(layout, "Solar PV site screening", px, 21, pw, 6, 9.5, colour="#555555")
    status_colour = {"Proceed": "#3F6B3A", "Review": "#9A6A12", "Stop": "#8E3B2F"}[m["status"]]
    _text(layout, f"Status: {m['status']}", px, 29, pw, 7, 12, bold=True, colour=status_colour)
    _text(layout, "\n".join(rules.key_figures(m)[1:]), px, 37, pw, 30, 8.5)
    _text(layout, "Points to check", px, 68, pw, 5, 8.5, bold=True)
    flags = m["flags"] or m["reasons"]
    _text(layout, "\n".join("- " + f for f in flags[:6]), px, 73, pw, 30, 7.5, colour="#333333")

    legend = QgsLayoutItemLegend(layout)
    legend.setLinkedMap(mp)
    legend.setAutoUpdateModel(False)
    lroot = legend.model().rootGroup()
    lroot.clear()
    for lyr in (sites, build, cons, protected, reea, redz, lines, subs):
        lroot.addLayer(lyr)
    legend.setLegendFilterByMapEnabled(True)
    legend.setTitle("")
    _legend_text(legend, QgsLegendStyle.Subgroup, 8, bold=True)
    _legend_text(legend, QgsLegendStyle.SymbolLabel, 7.5)
    for comp in (QgsLegendStyle.Symbol, QgsLegendStyle.SymbolLabel):
        st = legend.style(comp)
        st.setMargin(QgsLegendStyle.Top, 1.0)
        legend.setStyle(comp, st)
    legend.setSymbolWidth(6)
    legend.setSymbolHeight(3)
    legend.setBoxSpace(0)
    legend.attemptMove(QgsLayoutPoint(px, 100, QgsUnitTypes.LayoutMillimeters))
    layout.addLayoutItem(legend)
    legend.adjustBoxSize()

    _text(layout, "Screening only. It does not replace specialist studies, a "
          "servitude survey or the competent authority's decision. "
          f"Run {dt.date.today().isoformat()}.", px, 181, pw, 8, 6.5, colour="#555555")
    _text(layout, S.CREDITS.format(version=S.VERSION), px, 189, pw, 14, 6, colour="#555555")

    exp = QgsLayoutExporter(layout)
    gdal.PushErrorHandler("CPLQuietErrorHandler")  # PNGs cannot hold georeferencing
    try:
        if pdf_path:
            r = exp.exportToPdf(pdf_path, QgsLayoutExporter.PdfExportSettings())
            if r != QgsLayoutExporter.Success:
                raise RuntimeError(f"PDF export failed ({r}) for {result.name}")
        st = QgsLayoutExporter.ImageExportSettings()
        st.dpi = 150
        if png_path:
            r = exp.exportToImage(png_path, st)
            if r != QgsLayoutExporter.Success:
                raise RuntimeError(f"PNG export failed ({r}) for {result.name}")
        if map_png_path:
            # Map frame only, for slides: hide the panel and crop to what is left.
            for item in layout.items():
                if (isinstance(item, QgsLayoutItem) and not isinstance(item, QgsLayoutItemPage)
                        and item not in map_items):
                    item.setVisibility(False)
            st.cropToContents = True
            st.dpi = 200
            r = exp.exportToImage(map_png_path, st)
            if r != QgsLayoutExporter.Success:
                raise RuntimeError(f"Map image export failed ({r}) for {result.name}")
    finally:
        gdal.PopErrorHandler()
    return pdf_path, png_path


# -- PowerPoint -----------------------------------------------------------

def write_pptx(results, png_by_site, path):
    """A ranking slide plus one slide per site. Needs python-pptx."""
    try:
        from pptx import Presentation
        from pptx.dml.color import RGBColor
        from pptx.util import Cm, Pt
    except ImportError:
        return None

    prs = Presentation()
    prs.slide_width, prs.slide_height = Cm(33.867), Cm(19.05)
    blank = prs.slide_layouts[6]
    ink = RGBColor(0x1F, 0x1F, 0x1F)
    grey = RGBColor(0x55, 0x55, 0x55)
    status_rgb = {"Proceed": RGBColor(0x3F, 0x6B, 0x3A), "Review": RGBColor(0x9A, 0x6A, 0x12),
                  "Stop": RGBColor(0x8E, 0x3B, 0x2F)}

    def text(slide, lines, x, y, w, h):
        """lines: list of (text, size, bold, colour)."""
        tb = slide.shapes.add_textbox(Cm(x), Cm(y), Cm(w), Cm(h))
        tf = tb.text_frame
        tf.word_wrap = True
        for i, (s, size, bold, colour) in enumerate(lines):
            para = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            para.space_after = Pt(4)
            run = para.add_run()
            run.text = s
            run.font.size = Pt(size)
            run.font.bold = bold
            run.font.color.rgb = colour
        return tb

    s = prs.slides.add_slide(blank)
    text(s, [("Solar PV site screening", 30, True, ink),
             (f"{len(results)} sites ranked by SITE-SCREEN ZA {S.VERSION} on "
              f"{dt.date.today().isoformat()}", 14, False, grey)], 1.5, 1.0, 30, 3)
    heads = ["Rank", "Site", "Status", "Buildable (ha)", "Fits (MWdc)",
             "GCCA connectable (MW)", "Points to check"]
    tbl = s.shapes.add_table(len(results) + 1, len(heads), Cm(1.5), Cm(4.4),
                             Cm(30.8), Cm(1.2 * (len(results) + 1))).table
    for i, w in enumerate([1.6, 4.2, 2.4, 3.0, 2.6, 3.6, 13.4]):
        tbl.columns[i].width = Cm(w)
    for j, h in enumerate(heads):
        tbl.cell(0, j).text = h
    for i, r in enumerate(results, 1):
        m = r.metrics
        gl = m.get("gcca_limit_mw")
        vals = [m["rank"], r.name, m["status"], f"{m['buildable_ha']:,.0f}",
                f"{m['indicative_mwdc']:,.0f}", "-" if gl is None else f"{gl:,.0f}",
                "; ".join(m["flags"]) or "-"]
        for j, v in enumerate(vals):
            tbl.cell(i, j).text = str(v)
    for row in tbl.rows:
        for c in row.cells:
            for para in c.text_frame.paragraphs:
                for run in para.runs:
                    run.font.size = Pt(11)
    text(s, [("Screening only: it does not replace specialist studies, a servitude survey "
              "or the competent authority's decision.", 10, False, grey),
             (S.CREDITS.format(version=S.VERSION), 9, False, grey)], 1.5, 15.6, 30.8, 3)

    for r in results:
        m = r.metrics
        s = prs.slides.add_slide(blank)
        png = png_by_site.get(r.site_id)
        if png and os.path.exists(png):
            s.shapes.add_picture(png, Cm(1.0), Cm(1.0), height=Cm(17.0))
        figs = rules.key_figures(m)
        lines = [(f"{m['rank']}. {r.name}", 24, True, ink),
                 (figs[0], 16, True, status_rgb[m["status"]])]
        lines += [(f, 12, False, ink) for f in figs[1:]]
        lines.append(("Points to check", 13, True, ink))
        lines += [("- " + f, 11, False, ink) for f in (m["flags"] or m["reasons"])]
        text(s, lines, 19.6, 1.0, 13.4, 14.5)
        text(s, [("Gold: buildable land. Grey: excluded land cover or slope. Purple: "
                  "power line servitude. Brown: road setback. Green: protected area. "
                  "Orange outlines: other EIA applications. White hatch: REDZ.",
                  9, False, grey)], 19.6, 15.8, 13.4, 2.4)
    prs.save(path)
    return path


# -- run record -------------------------------------------------------------

def sha256(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def provenance(data, sites_source):
    files = {k: os.path.join(data.folder, v) for k, v in S.DATA_FILES.items()}
    files["slope"] = data.rasters["slope"]
    out = {
        "tool": f"SITE-SCREEN ZA {S.VERSION}",
        "qgis": Qgis.version(),
        "run_at": dt.datetime.now().isoformat(timespec="seconds"),
        "sites_source": sites_source,
    }
    for k, p in files.items():
        out[f"sha256_{k}"] = sha256(p)
    return out


def write_run_record(results, params, prov, outputs, path):
    rec = {
        "provenance": prov,
        "parameters": params,
        "outputs": {k: os.path.basename(v) if isinstance(v, str) else v for k, v in outputs.items()},
        "sites": [
            {k: v for k, v in r.metrics.items()} for r in results
        ],
    }
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(rec, fh, indent=2, default=str)
    return path
