# SITE-SCREEN ZA

A QGIS Processing toolbox that screens candidate solar PV sites in the
Northern Cape, South Africa, in one run. Give it one farm boundary or a layer
of fifty. For each site, it works out how much land is buildable, where the
constraints are, how much capacity fits, what the grid can take, and whether
the site should go forward to a detailed study. It then writes the GeoPackage,
Excel schedule, PDF maps and PowerPoint deck a feasibility team would otherwise
assemble by hand.

![A4 screening map of demo site C](docs/demo_site_c_map.jpg)

### Demo run

Three hypothetical 3,200 ha sites next to substations in the Northern Cape
took 28 seconds to screen with every output switched on (QGIS 3.44):

| Rank | Site | Buildable | Fits | PVOUT | Substation | GCCA 2025 connectable | Status |
|---|---|---|---|---|---|---|---|
| 1 | B, near Niewehoop | 3,111 ha (98%) | 2,165 MWdc | 2,015 | 400 kV, 0.5 km | 0 MW (supply area Northern Cape) | Review: 16 other EIA applications overlap |
| 2 | A, near Gamsberg | 3,021 ha (95%) | 2,103 MWdc | 2,070 | 220 kV, 0.8 km | 0 MW (local area Namaqualand) | Review: 44% in a REDZ |
| 3 | C, near Groeipunt | 3,007 ha (95%) | 2,093 MWdc | 2,077 | 220 kV, at the site | 0 MW (local area Namaqualand) | Review: 34 ha protected area, 8 applications |

There is plenty of good land: a 100 MW plant needs about 144 ha. What stops
all three sites is the grid. NTCSA's GCCA 2025 leaves 0 MW of connectable
capacity at the binding limit for each of them, even where the substation itself
shows headroom (Aggeneis 419 MW, Nieuwehoop 475 MW). That is the same finding
as [GeoReady](https://github.com/seabilwe/geoready) at province scale, and it
is why the tool reports the binding level instead of the substation figure.


## What it checks

Constraints are clipped to the site boundary. Each hectare is counted once,
against the first constraint in this order, so the breakdown adds up to the
excluded total:

| Order | Constraint | Default | Basis |
|---|---|---|---|
| 1 | Protected areas | excluded (+0 m) | WDPA designated terrestrial protected areas |
| 2 | Land cover | excluded | SANLC 2022: forest, plantations, water and wetlands, dunes, riverbeds, cropland, built-up, mines |
| 3 | Rivers | 100 m | National Water Act GN 509 regulated area |
| 4 | Slope | > 10° | Copernicus DEM GLO-90, or any finer slope raster you supply |
| 5 | Power lines | servitude half-width by voltage: 765 kV 40 m, 400 kV 27.5 m, 220/275 kV 23.5 m, 132 kV 15.5 m | typical Eskom/NTCSA servitudes |
| 6 | Roads | 60 m national/trunk, 30 m other main roads | SANRAL building restriction line |
| 7 | Towns | 1,000 m from a town point | visual, glare and noise buffer |
| 8 | Fragments | buildable patches under 20 ha dropped | too small for a block layout |

You can change every value in the dialogue.

Each site is then measured:

* **Buildable land**, the largest patch, and **indicative capacity**:
  buildable ha × 0.87 MWdc/ha (fixed tilt, Bolinger & Bolinger 2022) × 0.8
  usable share. The tool also reports how much land the target project needs.
* **Resource:** mean PVOUT on the buildable land (Global Solar Atlas).
* **Grid:** nearest named substation of 132 kV or more, measured from the buildable land, and the nearest HV line.
* **Grid capacity:** the GCCA 2025 limit, taken as the smallest of the substation, local-area and supply-area limits, the same rule as [GeoReady](https://github.com/seabilwe/geoready). The level that binds is named.
* **Permitting context:** the share of the site inside a REDZ (basic assessment rather than full EIA), and other live EIA applications on or within 5 km of the site (DFFE REEA).

### Status

| Status | Rule |
|---|---|
| **Proceed** | the target project fits, the grid capacity is listed and sufficient, nothing to flag |
| **Review** | a viable project fits but at least one point needs checking: grid capacity, distance to grid, PVOUT, protected area overlap, competing applications, outside a REDZ |
| **Stop** | not even a minimum (20 MW) project fits on the buildable land |

The points to check are written out for every site, so a "Review" always says why.

## Outputs

One run writes to the output folder:

| File | Contents |
|---|---|
| `site_screening.gpkg` | `screened_sites` (every metric as attributes), `constraints` (by reason) and `buildable_land` (by patch), with styles saved so they open styled in QGIS |
| `site_screening.xlsx` | *Summary*: sites ranked, one row each. *Constraints*: hectares lost to each constraint. *Assumptions*: every parameter, the setback tables and SHA-256 checksums of the input data |
| `maps/NN_site.pdf` and `.png` | an A4 landscape map per site on satellite imagery, with status, key figures, points to check, legend, scale bar and credits |
| `site_screening.pptx` | a ranking slide and one slide per site, if `python-pptx` is installed |
| `run.json` | parameters, QGIS version, input checksums and all results, to repeat or audit the run |

## Install

**As a plugin:** zip the `site_screen_za` folder and use *Plugins → Manage and
Install Plugins → Install from ZIP*. The toolbox appears under *Processing
Toolbox → SITE-SCREEN ZA → Site screening → Screen solar PV sites*.

**Without installing:** in the QGIS Python console:

```python
exec(open(r"C:\path\to\site-screen-za\scripts\run_in_qgis.py", encoding="utf-8").read())
```

For slides, install python-pptx once from the OSGeo4W Shell:
`python -m pip install --user python-pptx`.

### Data

Point *Data folder* at the prepared data of [RE-SITE ZA](https://seabilwe.github.io)
and GeoReady (`data/prepared`: `re_site_za.gpkg`, `slope.tif`, `pvout.tif`,
`landcover.tif`). GeoReady's `data/README.md` lists the downloads and the script
that builds them. The data are not in this repository because some
licences forbid redistribution (WDPA).

## Try it

`demo/demo_sites.geojson` holds three **hypothetical** site boundaries near
the Gamsberg, Niewehoop and Groeipunt substations. Screen them from the
dialogue, or headless from the OSGeo4W Shell:

```bash
python-qgis-ltr scripts/smoke_test.py "C:\path\to\geoready\data\prepared"   # python-qgis on the latest release
```

## Tests

```bash
python -m pytest -q          # rules: setbacks, capacity, status, ranking (no QGIS needed)
python-qgis-ltr scripts/smoke_test.py <data folder>   # full run inside QGIS, headless
```

## Limits

* This is screening. It does not replace specialist studies (ecology,
  heritage, hydrology, geotechnical), a servitude survey or the competent
  authority's decision.
* Slope and land cover come from 250 m grids, so their edges are blocky at
  farm scale. Supply a finer slope raster for detailed work.
* The river layer holds only major rivers. Drainage lines and pans need a
  site walk or a finer hydrology layer.
* GCCA figures are NTCSA's published screening values. Only a cost
  estimate letter or budget quote confirms a connection.
* Setbacks are typical values, not the registered servitudes on a title deed.

## How to cite

If you use this work in a report, paper, presentation or another tool, please cite it:

> Tilodi, S.P.L. (2026). *SITE-SCREEN ZA: solar PV site screening toolbox for QGIS* (Version 0.1.0) [Computer software]. https://github.com/seabilwe/site-screen-za

GitHub's **Cite this repository** button (from `CITATION.cff`) gives the same citation in APA and BibTeX. Keep the licence and copyright notice in any copy or adaptation. Maps and figures on [seabilwe.github.io](https://seabilwe.github.io) follow the [site's usage terms](https://seabilwe.github.io/license.html).

## Credits

Built by Seabilwe Tilodi. Data: WDPA (UNEP-WCMC & IUCN), DFFE SANLC 2022 and
REEA, CSIR REDZ, NTCSA GCCA 2025, Global Solar Atlas 2.0 (World Bank Group /
Solargis), Copernicus DEM GLO-90, OpenStreetMap contributors. Imagery on the
maps: Esri, Maxar, Earthstar Geographics.

Licence: GPL-2.0-or-later, as required by QGIS plugins.
