def classFactory(iface):
    from .plugin import FreeBoardPlugin

    return FreeBoardPlugin(iface)
