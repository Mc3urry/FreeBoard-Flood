class FreeBoardError(Exception):
    pass


class Log:
    def __init__(self, emit=None):
        self._emit = emit or (lambda level, text: print(("WARNING: " if level == "warning" else "") + text))
        self.warnings = []

    def info(self, text):
        self._emit("info", text)

    def warning(self, text):
        self.warnings.append(text)
        self._emit("warning", text)
