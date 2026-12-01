"""Use SITE-SCREEN ZA without installing the plugin.

In the QGIS Python console:

    exec(open(r"C:\\path\\to\\site-screen-za\\scripts\\run_in_qgis.py", encoding="utf-8").read())

This registers the toolbox (Processing Toolbox > SITE-SCREEN ZA) and, if the
demo data are found, screens the three demo sites.
"""

import os
import sys

from qgis.core import QgsApplication

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))) if "__file__" in globals() \
    else os.environ.get("SITE_SCREEN_ROOT", os.getcwd())
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
for name in [m for m in sys.modules if m.startswith("site_screen_za")]:
    del sys.modules[name]

from site_screen_za.provider import SiteScreenProvider  # noqa: E402

registry = QgsApplication.processingRegistry()
if registry.providerById("sitescreenza"):
    registry.removeProvider(registry.providerById("sitescreenza"))
registry.addProvider(SiteScreenProvider())
print("SITE-SCREEN ZA is in the Processing Toolbox.")
