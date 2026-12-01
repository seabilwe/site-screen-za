def classFactory(iface):  # QGIS plugin entry point
    from .plugin import SiteScreenPlugin
    return SiteScreenPlugin(iface)
