from qgis.core import QgsApplication, QgsProcessingProvider


class FreeBoardProvider(QgsProcessingProvider):
    def loadAlgorithms(self):
        from .freeboard_algorithm import DownloadNationalData, RunAssessment

        self.addAlgorithm(RunAssessment())
        self.addAlgorithm(DownloadNationalData())

    def id(self):
        return "freeboard"

    def name(self):
        return "FreeBoard"

    def longName(self):
        return "FreeBoard: flood exposure, loss, and access"


class FreeBoardPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.provider = None

    def initProcessing(self):
        self.provider = FreeBoardProvider()
        QgsApplication.processingRegistry().addProvider(self.provider)

    def initGui(self):
        self.initProcessing()

    def unload(self):
        if self.provider:
            QgsApplication.processingRegistry().removeProvider(self.provider)
