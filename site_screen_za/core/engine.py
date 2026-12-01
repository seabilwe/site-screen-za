"""Screening engine: measures one site against the prepared data (needs QGIS).

Vectors (protected areas, roads, power lines, rivers, towns) are buffered and
clipped exactly. Slope and land cover come from the 250 m rasters and are
turned into polygons cell by cell, so their edges are blocky; pass a finer
slope raster in the dialog for detailed work.
"""

import math
import os

import numpy as np
from osgeo import gdal, ogr, osr
from qgis.core import (
    Qgis,
    QgsCoordinateTransform,
    QgsFeatureRequest,
    QgsGeometry,
    QgsPointXY,
    QgsProject,
    QgsRectangle,
    QgsSpatialIndex,
    QgsVectorLayer,
)

from . import rules
from . import settings as S

HA = 10_000.0


class DataError(Exception):
    pass


def _union(geoms):
    geoms = [g for g in geoms if g is not None and not g.isEmpty()]
    if not geoms:
        return QgsGeometry()
    out = QgsGeometry.unaryUnion(geoms)
    return out.makeValid() if not out.isGeosValid() else out


def _area_ha(g):
    return 0.0 if g is None or g.isEmpty() else g.area() / HA


class Data:
    """Opens the prepared layers once and answers spatial queries."""

    LAYERS = ["protected", "roads", "power_lines", "rivers", "places",
              "substations", "gcca_zones", "redz", "reea"]

    def __init__(self, folder, slope_path=None):
        self.folder = folder
        gpkg = os.path.join(folder, S.DATA_FILES["vectors"])
        if not os.path.exists(gpkg):
            raise DataError(
                f"{S.DATA_FILES['vectors']} not found in {folder}. Point the tool "
                "at the RE-SITE ZA / GeoReady data/prepared folder."
            )
        self.layers = {}
        for name in self.LAYERS:
            lyr = QgsVectorLayer(f"{gpkg}|layername={name}", name, "ogr")
            if not lyr.isValid():
                raise DataError(f"Layer '{name}' missing from {gpkg}")
            self.layers[name] = lyr
        self.crs = self.layers["roads"].crs()
        self.rasters = {}
        for key in ("pvout", "landcover", "slope"):
            path = os.path.join(folder, S.DATA_FILES[key])
            if key == "slope" and slope_path:
                path = slope_path
            if not os.path.exists(path):
                raise DataError(f"Raster {path} not found")
            self.rasters[key] = path
        # Substations >= min kV are searched by nearest neighbour.
        self._sub_index = None

    # -- vectors ---------------------------------------------------------
    def features(self, name, rect):
        req = QgsFeatureRequest().setFilterRect(rect)
        return list(self.layers[name].getFeatures(req))

    def substations(self, min_kv):
        if self._sub_index is None:
            feats = [f for f in self.layers["substations"].getFeatures()
                     if (f["kv"] or 0) >= min_kv and (f["name"] or "").strip()]
            self._subs = {f.id(): f for f in feats}
            self._sub_index = QgsSpatialIndex()
            for f in feats:
                self._sub_index.addFeature(f)
        return self._sub_index, self._subs

    # -- rasters ---------------------------------------------------------
    def window(self, key, rect):
        """Read the raster cells covering rect. Returns (array, geotransform, wkt, nodata)."""
        ds = gdal.Open(self.rasters[key])
        if ds is None:
            raise DataError(f"Cannot open {self.rasters[key]}")
        gt = ds.GetGeoTransform()
        band = ds.GetRasterBand(1)
        x0 = int(math.floor((rect.xMinimum() - gt[0]) / gt[1])) - 1
        x1 = int(math.ceil((rect.xMaximum() - gt[0]) / gt[1])) + 1
        y0 = int(math.floor((rect.yMaximum() - gt[3]) / gt[5])) - 1
        y1 = int(math.ceil((rect.yMinimum() - gt[3]) / gt[5])) + 1
        x0, y0 = max(x0, 0), max(y0, 0)
        x1, y1 = min(x1, ds.RasterXSize), min(y1, ds.RasterYSize)
        if x1 <= x0 or y1 <= y0:
            raise DataError(f"The site lies outside the {key} raster")
        arr = band.ReadAsArray(x0, y0, x1 - x0, y1 - y0)
        wgt = (gt[0] + x0 * gt[1], gt[1], 0.0, gt[3] + y0 * gt[5], 0.0, gt[5])
        return arr, wgt, ds.GetProjection(), band.GetNoDataValue()


# -- raster helpers -------------------------------------------------------

def _vector_mem():
    """In-memory OGR datasource (driver renamed MEM in GDAL 3.11)."""
    for name in ("MEM", "Memory"):
        drv = ogr.GetDriverByName(name)
        if drv is not None:
            ds = drv.CreateDataSource("m")
            if ds is not None:
                return ds
    raise DataError("No in-memory OGR driver available")


def _mask_to_geometry(mask, gt, wkt):
    """Polygonise True cells of a boolean array into one QgsGeometry."""
    if not mask.any():
        return QgsGeometry()
    h, w = mask.shape
    mem = gdal.GetDriverByName("MEM").Create("", w, h, 1, gdal.GDT_Byte)
    mem.SetGeoTransform(gt)
    mem.SetProjection(wkt)
    band = mem.GetRasterBand(1)
    band.WriteArray(mask.astype(np.uint8))
    srs = osr.SpatialReference()
    srs.ImportFromWkt(wkt)
    ods = _vector_mem()
    lyr = ods.CreateLayer("p", srs=srs, geom_type=ogr.wkbPolygon)
    lyr.CreateField(ogr.FieldDefn("v", ogr.OFTInteger))
    gdal.Polygonize(band, band, lyr, 0, [], callback=None)
    geoms = []
    for f in lyr:
        g = QgsGeometry()
        g.fromWkb(f.GetGeometryRef().ExportToWkb())
        geoms.append(g)
    return _union(geoms)


def _geometry_mask(geom, shape, gt, wkt):
    """Boolean array: cells whose centre falls inside geom."""
    if geom is None or geom.isEmpty():
        return np.zeros(shape, bool)
    h, w = shape
    mem = gdal.GetDriverByName("MEM").Create("", w, h, 1, gdal.GDT_Byte)
    mem.SetGeoTransform(gt)
    mem.SetProjection(wkt)
    srs = osr.SpatialReference()
    srs.ImportFromWkt(wkt)
    ods = _vector_mem()
    lyr = ods.CreateLayer("g", srs=srs, geom_type=ogr.wkbMultiPolygon)
    f = ogr.Feature(lyr.GetLayerDefn())
    f.SetGeometry(ogr.CreateGeometryFromWkb(bytes(geom.asWkb())))
    lyr.CreateFeature(f)
    gdal.RasterizeLayer(mem, [1], lyr, burn_values=[1])
    return mem.GetRasterBand(1).ReadAsArray().astype(bool)


def _mean_in(data, key, geom, valid=lambda a: np.isfinite(a)):
    if geom is None or geom.isEmpty():
        return None
    arr, gt, wkt, nd = data.window(key, geom.boundingBox())
    arr = arr.astype("float64")
    m = _geometry_mask(geom, arr.shape, gt, wkt) & valid(arr)
    if nd is not None:
        m &= arr != nd
    if not m.any():
        # Site narrower than one cell: fall back to the cell under the centroid.
        c = geom.centroid().asPoint()
        col = int((c.x() - gt[0]) / gt[1])
        row = int((c.y() - gt[3]) / gt[5])
        if 0 <= row < arr.shape[0] and 0 <= col < arr.shape[1]:
            v = arr[row, col]
            return None if (nd is not None and v == nd) else float(v)
        return None
    return float(arr[m].mean())


# -- screening ------------------------------------------------------------

class SiteResult:
    def __init__(self, site_id, name, site_geom):
        self.site_id = site_id
        self.name = name
        self.site = site_geom
        self.constraints = {}   # reason -> net geometry (attributed, no overlap)
        self.buildable = []     # list of QgsGeometry patches
        self.metrics = {}


def screen_site(data, site_geom, site_id, name, p, feedback=None):
    """Measure one site. site_geom must already be in data.crs."""
    def log(msg):
        if feedback is not None:
            feedback.pushInfo(msg)

    site = site_geom.makeValid() if not site_geom.isGeosValid() else site_geom
    r = SiteResult(site_id, name, site)
    site_ha = _area_ha(site)
    if site_ha <= 0:
        raise DataError(f"Site {name} has no area")
    search = site.boundingBox()
    search.grow(max(p["settlement_m"], p["river_m"], 2000.0))

    gross = {}

    # Protected areas (legal prohibition)
    g = [f.geometry().buffer(p["protected_buffer_m"], 8) if p["protected_buffer_m"] > 0
         else f.geometry() for f in data.features("protected", search)]
    gross["protected"] = _union(g).intersection(site)

    # Land cover classes excluded for PV
    codes = rules.expand_codes(S.EXCLUDED_LANDCOVER)
    arr, gt, wkt, _ = data.window("landcover", site.boundingBox())
    gross["landcover"] = _mask_to_geometry(np.isin(arr, list(codes)), gt, wkt).intersection(site)

    # Rivers
    g = [f.geometry().buffer(p["river_m"], 8) for f in data.features("rivers", search)]
    gross["river"] = _union(g).intersection(site)

    # Slope
    arr, gt, wkt, nd = data.window("slope", site.boundingBox())
    steep = arr > p["max_slope_deg"]
    if nd is not None:
        steep &= arr != nd
    gross["slope"] = _mask_to_geometry(steep, gt, wkt).intersection(site)

    # Power lines: servitude half-width by voltage
    g = [f.geometry().buffer(rules.powerline_setback(f["kv"], p["powerline_m"]), 8)
         for f in data.features("power_lines", search)]
    gross["powerline"] = _union(g).intersection(site)

    # Roads
    g = [f.geometry().buffer(rules.road_setback(f["kind"], p["road_trunk_m"], p["road_other_m"]), 8)
         for f in data.features("roads", search)]
    gross["road"] = _union(g).intersection(site)

    # Towns
    g = [f.geometry().buffer(p["settlement_m"], 24) for f in data.features("places", search)]
    gross["settlement"] = _union(g).intersection(site)

    # Attribute each hectare once, in REASONS order.
    taken = QgsGeometry()
    for key in S.REASON_KEYS:
        if key == "fragment":
            continue
        gg = gross[key]
        net = gg if taken.isEmpty() else gg.difference(taken)
        r.constraints[key] = net
        taken = gg if taken.isEmpty() else _union([taken, gg])

    remaining = site if taken.isEmpty() else site.difference(taken)
    patches, fragments = [], []
    for part in remaining.asGeometryCollection() if not remaining.isEmpty() else []:
        if part.type() != Qgis.GeometryType.Polygon:  # keep polygons only
            continue
        (patches if _area_ha(part) >= p["min_patch_ha"] else fragments).append(part)
    r.constraints["fragment"] = _union(fragments)
    r.buildable = patches
    buildable = _union(patches)

    net_ha = {k: _area_ha(v) for k, v in r.constraints.items()}
    rules.attribute_areas({k: _area_ha(v) for k, v in gross.items()},
                          {k: v for k, v in net_ha.items() if k in gross})

    m = r.metrics
    m.update(site_id=site_id, name=name, site_ha=site_ha)
    for k in S.REASON_KEYS:
        m[f"{k}_ha"] = net_ha.get(k, 0.0)
    m["excluded_ha"] = sum(net_ha.values())
    m["buildable_ha"] = _area_ha(buildable)
    m["largest_patch_ha"] = max((_area_ha(g) for g in patches), default=0.0)
    m["n_patches"] = len(patches)
    m["indicative_mwdc"] = rules.indicative_mw(
        m["buildable_ha"], p["density_mwdc_per_ha"], p["usable_share"])
    m["land_for_target_ha"] = rules.land_for_target(
        p["target_mw"], p["density_mwdc_per_ha"], p["usable_share"])

    target = buildable if not buildable.isEmpty() else site
    m["pvout_mean"] = _mean_in(data, "pvout", target)
    m["slope_mean"] = _mean_in(data, "slope", target, valid=lambda a: a >= 0)

    # Grid: nearest named substation >= min kV, measured from the buildable land
    idx, subs = data.substations(p["min_kv"])
    c = target.centroid().asPoint()
    best = None
    for fid in idx.nearestNeighbor(QgsPointXY(c), 10):
        f = subs[fid]
        d = target.distance(f.geometry()) / 1000.0
        if best is None or d < best[0]:
            best = (d, f)
    if best:
        m["grid_km"], f = best
        m["grid_sub"], m["grid_kv"] = f["name"], float(f["kv"] or 0)
    else:
        m["grid_km"] = m["grid_sub"] = m["grid_kv"] = None

    lines = [f for f in data.features("power_lines", _grown(target, 60_000))
             if (f["kv"] or 0) >= p["min_kv"]]
    m["line_km"] = (min(target.distance(f.geometry()) for f in lines) / 1000.0
                    if lines else None)

    # GCCA 2025: the connectable headroom is the smallest of the substation,
    # local-area and supply-area limits (the same rule GeoReady uses).
    m.update(gcca_zone=None, gcca_sub_limit_mw=None, gcca_local_limit_mw=None,
             gcca_supply_limit_mw=None, gcca_limit_mw=None, gcca_binding=None)
    cpt = QgsGeometry.fromPointXY(QgsPointXY(site.centroid().asPoint()))
    for f in data.features("gcca_zones", cpt.boundingBox()):
        if not f.geometry().contains(cpt):
            continue
        m["gcca_zone"] = f["substation"]
        if f["in_table"]:
            levels = {}
            for key, label, area in (("sub_limit_mw", "substation", f["substation"]),
                                     ("local_limit_mw", "local area", f["local_area"]),
                                     ("supply_limit_mw", "supply area", f["supply_area"])):
                v = f[key]
                if v not in (None, "") and v == v:
                    levels[key] = (float(v), f"{label} {area}")
            m["gcca_sub_limit_mw"] = levels.get("sub_limit_mw", (None,))[0]
            m["gcca_local_limit_mw"] = levels.get("local_limit_mw", (None,))[0]
            m["gcca_supply_limit_mw"] = levels.get("supply_limit_mw", (None,))[0]
            if levels:
                lim, where = min(levels.values(), key=lambda t: t[0])
                m["gcca_limit_mw"], m["gcca_binding"] = lim, where
        break
    m["grid_limited_mwdc"] = (min(m["indicative_mwdc"], m["gcca_limit_mw"])
                              if m["gcca_limit_mw"] is not None else None)

    # Policy context
    redz = _union([f.geometry() for f in data.features("redz", search)]).intersection(site)
    m["redz_share"] = _area_ha(redz) / site_ha
    near = _grown(site, p["reea_search_km"] * 1000.0)
    near_geom = site.buffer(p["reea_search_km"] * 1000.0, 8)
    on, nearby = 0, 0
    for f in data.features("reea", near):
        if (f["status"] or "") in ("Withdrawn/Lapsed", "Refused"):
            continue
        if f.geometry().intersects(site):
            on += 1
        elif f.geometry().intersects(near_geom):
            nearby += 1
    m["reea_on_site"], m["reea_nearby"] = on, nearby

    status, reasons, flags = rules.verdict(m, p)
    m["status"], m["reasons"], m["flags"] = status, reasons, flags
    log(f"{name}: {status}, {m['buildable_ha']:.0f} ha buildable, "
        f"{m['indicative_mwdc']:.0f} MWdc, {len(flags)} point(s) to check")
    return r


def _grown(geom, metres):
    rect = QgsRectangle(geom.boundingBox())
    rect.grow(metres)
    return rect


def to_data_crs(geom, src_crs, data):
    if src_crs == data.crs:
        return QgsGeometry(geom)
    g = QgsGeometry(geom)
    g.transform(QgsCoordinateTransform(src_crs, data.crs, QgsProject.instance()))
    return g
