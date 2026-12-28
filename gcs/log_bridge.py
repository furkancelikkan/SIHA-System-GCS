"""Python logging / stdout → Qt arayüz log paneli köprüsü."""

import logging
import time

from PySide6.QtCore import QObject, Signal


class UiLogEmitter(QObject):
    log_signal = Signal(str, str, str)


class QtLogHandler(logging.Handler):
    def __init__(self, emitter):
        super().__init__()
        self.emitter = emitter

    def emit(self, record):
        try:
            ts = time.strftime("%H:%M:%S", time.localtime(record.created))
            level = record.levelname.upper()
            module = record.name
            msg = record.getMessage()
            line = f"[{ts} | {level}] {module} | {msg}"
            self.emitter.log_signal.emit(line, level, msg)
        except Exception:
            pass


class StreamToLogger:
    def __init__(self, logger, level):
        self.logger = logger
        self.level = level
        self._buffer = ""

    def write(self, text):
        if not text:
            return
        self._buffer += text
        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            line = line.strip()
            if line:
                self.logger.log(self.level, line)

    def flush(self):
        if self._buffer.strip():
            self.logger.log(self.level, self._buffer.strip())
        self._buffer = ""
