"""Standalone end-to-end test: screens the demo sites with every output.

Runs outside the QGIS desktop (headless PyQGIS), so a failure cannot take an
open QGIS session down with it. From the OSGeo4W Shell:

    python-qgis scripts/smoke_test.py <data folder> [output folder] [--no-basemap]
"""

import faulthandler
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
faulthandler.enable()

from qgis.core import QgsApplication  # noqa: E402

app = QgsApplication([], False)
app.initQgis()
sys.path.append(os.path.join(QgsApplication.pkgDataPath(), "python", "plugins"))

import processing  # noqa: E402
from processing.core.Processing import Processing  # noqa: E402
from qgis.analysis import QgsNativeAlgorithms  # noqa: E402

Processing.initialize()
native = QgsNativeAlgorithms()  # keep references: a collected provider
QgsApplication.processingRegistry().addProvider(native)  # breaks its algorithms

from site_screen_za.provider import SiteScreenProvider  # noqa: E402
from qgis.core import QgsProcessingFeedback  # noqa: E402

provider = SiteScreenProvider()
QgsApplication.processingRegistry().addProvider(provider)


class Feedback(QgsProcessingFeedback):
    def pushInfo(self, info):
        print("INFO ", info, flush=True)

    def pushWarning(self, warning):
        print("WARN ", warning, flush=True)

    def reportError(self, error, fatalError=False):
        print("ERROR", error, flush=True)


args = [a for a in sys.argv[1:] if not a.startswith("--")]
data = args[0]
out = args[1] if len(args) > 1 else os.path.join(ROOT, "demo", "output")
t = time.time()
res = processing.run("sitescreenza:screen_pv_sites", {
    "INPUT": os.path.join(ROOT, "demo", "demo_sites.geojson"),
    "NAME_FIELD": "name",
    "DATA_FOLDER": data,
    "MAKE_MAPS": "--no-maps" not in sys.argv,
    "MAKE_SLIDES": "--no-slides" not in sys.argv,
    "BASEMAP": "--no-basemap" not in sys.argv,
    "OUTPUT_FOLDER": out,
}, feedback=Feedback())
print("RESULT", res, flush=True)
print(f"DONE in {time.time() - t:.1f} s", flush=True)
app.exitQgis()
