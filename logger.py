import logging
import sys
from collections.abc import Iterable
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

_SHARED_HANDLERS: list[logging.Handler] | None = None


def _build_handlers(log_dir: Path) -> list[logging.Handler]:
    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)s | %(threadName)s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(formatter)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_path = log_dir / f"session_{ts}.log"
    rotating = RotatingFileHandler(
        str(log_path),
        maxBytes=10 * 1024 * 1024,
        backupCount=24,
        encoding="utf-8",
    )
    rotating.setFormatter(formatter)
    return [console, rotating]


def setup_logging(
    level: str = "INFO",
    log_names: Iterable[str] = ("aquila",),
) -> logging.Logger:
    """
    Konsol + logs/session_YYYYMMDD_HHMMSS.log (10 MB RotatingFileHandler).
    Aynı handler örnekleri birden fazla logger adına bağlanabilir (idempotent).
    """
    global _SHARED_HANDLERS
    lvl = getattr(logging, str(level).upper(), logging.INFO)
    log_dir = Path("logs")
    log_dir.mkdir(exist_ok=True)

    if _SHARED_HANDLERS is None:
        _SHARED_HANDLERS = _build_handlers(log_dir)

    for name in log_names:
        lg = logging.getLogger(name)
        lg.setLevel(lvl)
        for h in _SHARED_HANDLERS:
            if h not in lg.handlers:
                lg.addHandler(h)
        lg.propagate = False

    return logging.getLogger("aquila")


def setup_logger(level: str = "INFO") -> logging.Logger:
    """Geriye dönük uyumluluk: yalnızca 'aquila' logger."""
    return setup_logging(level, log_names=("aquila",))


def setup_gcs_logging(level: str = "INFO") -> None:
    """GUI (AquilaGCS) + ortak aquila logger; harita / MAVLink logları dosyaya düşer."""
    setup_logging(level, log_names=("aquila", "AquilaGCS"))
