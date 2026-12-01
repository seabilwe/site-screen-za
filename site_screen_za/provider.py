import os

from qgis.core import QgsProcessingProvider
from qgis.PyQt.QtGui import QIcon

from .algorithms.screen_sites import ScreenSites
from .core.settings import VERSION


class SiteScreenProvider(QgsProcessingProvider):
    def id(self):
        return "sitescreenza"

    def name(self):
        return "SITE-SCREEN ZA"

    def longName(self):
        return f"SITE-SCREEN ZA {VERSION}"

    def icon(self):
        return QIcon(os.path.join(os.path.dirname(__file__), "icon.svg"))

    def loadAlgorithms(self):
        self.addAlgorithm(ScreenSites())
