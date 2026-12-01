"""Pure-Python screening rules: no QGIS needed, so they are unit tested.

The QGIS engine measures a site (areas, distances, raster means); these
functions turn the measurements into setbacks, capacity, a verdict and the
rows written to the Excel and slide outputs.
"""

from . import settings as S


def expand_codes(spec):
    """[1, "5-7", 9] -> {1, 5, 6, 7, 9}"""
    out = set()
    for item in spec:
        if isinstance(item, str) and "-" in item:
            lo, hi = (int(v) for v in item.split("-"))
            if lo > hi:
                raise ValueError(f"bad range {item!r}")
            out.update(range(lo, hi + 1))
        else:
            out.add(int(item))
    return out


def powerline_setback(kv, override_m=0.0):
    """Setback from a line centre in metres. A positive override wins."""
    if override_m and override_m > 0:
        return float(override_m)
    kv = float(kv or 0)
    for min_kv, half in S.POWERLINE_HALF_WIDTH_BY_KV:
        if kv >= min_kv:
            return half
    return S.POWERLINE_HALF_WIDTH_BY_KV[-1][1]


def road_setback(kind, trunk_m, other_m):
    return float(trunk_m) if (kind or "").lower() == "trunk" else float(other_m)


def indicative_mw(buildable_ha, density_mwdc_per_ha, usable_share):
    if buildable_ha <= 0:
        return 0.0
    return buildable_ha * density_mwdc_per_ha * usable_share


def attribute_areas(gross_by_reason, net_by_reason):
    """Check the attributed (net) breakdown is consistent with gross areas."""
    for k, net in net_by_reason.items():
        if net - gross_by_reason.get(k, net) > 1e-6:
            raise ValueError(f"net area for {k} exceeds its gross area")
    return net_by_reason


def verdict(m, p):
    """Return (status, reasons, flags) for one site.

    m: measurements from the engine (see engine.SiteResult.metrics).
    p: parameters (settings.DEFAULTS merged with the dialog values).

    status is one of:
      "Proceed" - room for the target project, grid looks available, no red flag
      "Review"  - viable size but something must be checked first
      "Stop"    - not enough buildable land for even a minimum project
    """
    reasons, flags = [], []
    mw = m["indicative_mwdc"]

    if mw < p["min_project_mw"]:
        reasons.append(
            f"Only {mw:.0f} MWdc fits; below the {p['min_project_mw']:.0f} MW minimum"
        )
        return "Stop", reasons, flags

    if mw < p["target_mw"]:
        flags.append(f"Fits {mw:.0f} MWdc, less than the {p['target_mw']:.0f} MW target")

    limit = m.get("gcca_limit_mw")
    if limit is None:
        flags.append("No GCCA 2025 capacity figure for this area; ask NTCSA")
    elif limit < min(mw, p["target_mw"]):
        where = m.get("gcca_binding") or "the grid"
        flags.append(
            f"GCCA 2025 allows {limit:.0f} MW here (limit set by {where}), "
            f"below the project size"
        )

    gkm = m.get("grid_km")
    if gkm is None:
        flags.append(f"No substation of {p['min_kv']:.0f} kV or more found")
    elif gkm > p["max_grid_km"]:
        flags.append(f"Nearest substation is {gkm:.1f} km away (limit {p['max_grid_km']:.0f} km)")

    pv = m.get("pvout_mean")
    if pv is not None and pv < p["min_pvout"]:
        flags.append(f"PVOUT {pv:.0f} kWh/kWp below {p['min_pvout']:.0f}")

    if m.get("protected_ha", 0) > 0:
        flags.append(f"{m['protected_ha']:.0f} ha of the site is a protected area")

    n_on = m.get("reea_on_site", 0)
    if n_on:
        flags.append(f"{n_on} other EIA application(s) overlap the site")

    if m.get("redz_share", 0) < 0.5:
        flags.append("Mostly outside a REDZ: full EIA rather than basic assessment")

    status = "Proceed" if not flags else "Review"
    if status == "Proceed":
        reasons.append("Target fits, grid capacity listed, no red flags")
    return status, reasons, flags


STATUS_ORDER = {"Proceed": 0, "Review": 1, "Stop": 2}


def rank(results):
    """Sort sites: status first, then fewer flags, then more MW."""
    return sorted(
        results,
        key=lambda r: (
            STATUS_ORDER[r["status"]],
            len(r["flags"]),
            -r["indicative_mwdc"],
        ),
    )


# Columns of the Summary sheet: (key, header, number format or None)
SUMMARY_COLUMNS = [
    ("rank", "Rank", "0"),
    ("site_id", "Site ID", None),
    ("name", "Site", None),
    ("status", "Status", None),
    ("site_ha", "Site area (ha)", "0"),
    ("excluded_ha", "Excluded (ha)", "0"),
    ("buildable_ha", "Buildable (ha)", "0"),
    ("largest_patch_ha", "Largest buildable patch (ha)", "0"),
    ("indicative_mwdc", "Indicative capacity (MWdc)", "0"),
    ("pvout_mean", "PVOUT, buildable mean (kWh/kWp/yr)", "0"),
    ("slope_mean", "Slope, buildable mean (deg)", "0.0"),
    ("grid_sub", "Nearest substation", None),
    ("grid_kv", "Substation kV", "0"),
    ("grid_km", "Distance to substation (km)", "0.0"),
    ("line_km", "Distance to HV line (km)", "0.0"),
    ("grid_limited_mwdc", "Connectable under GCCA 2025 (MW)", "0"),
    ("gcca_zone", "GCCA 2025 substation zone", None),
    ("gcca_sub_limit_mw", "GCCA substation limit (MW)", "0"),
    ("gcca_local_limit_mw", "GCCA local-area limit (MW)", "0"),
    ("gcca_supply_limit_mw", "GCCA supply-area limit (MW)", "0"),
    ("gcca_binding", "GCCA limit that binds", None),
    ("land_for_target_ha", "Land needed for the target (ha)", "0"),
    ("redz_share", "Share in REDZ", "0%"),
    ("reea_on_site", "EIA applications on site", "0"),
    ("reea_nearby", "EIA applications within search distance", "0"),
    ("flags", "Points to check", None),
]


def summary_row(r):
    row = {}
    for key, _, _ in SUMMARY_COLUMNS:
        v = r.get(key)
        if key == "flags":
            v = "; ".join(r.get("flags", [])) or "-"
        row[key] = v
    return row


def land_for_target(target_mw, density_mwdc_per_ha, usable_share):
    """Buildable hectares a project of target_mw needs."""
    return target_mw / (density_mwdc_per_ha * usable_share)


def key_figures(r):
    """Short lines for the map panel and the slide."""
    lines = [
        f"Status: {r['status']}",
        f"Site {r['site_ha']:,.0f} ha, buildable {r['buildable_ha']:,.0f} ha "
        f"({(r['buildable_ha'] / r['site_ha'] if r['site_ha'] else 0):.0%})",
        f"Room for up to {r['indicative_mwdc']:,.0f} MWdc"
        + (f" (the target needs about {r['land_for_target_ha']:,.0f} ha)"
           if r.get("land_for_target_ha") else ""),
    ]
    if r.get("pvout_mean") is not None:
        lines.append(f"PVOUT {r['pvout_mean']:,.0f} kWh/kWp/yr")
    if r.get("grid_km") is not None:
        where = "at the site" if r["grid_km"] < 0.05 else f"{r['grid_km']:.1f} km away"
        lines.append(f"{r['grid_sub']} ({r['grid_kv']:.0f} kV), {where}")
    if r.get("gcca_limit_mw") is not None:
        lines.append(f"Connectable under GCCA 2025: {r['gcca_limit_mw']:,.0f} MW "
                     f"(set by {r['gcca_binding']})")
    return lines
