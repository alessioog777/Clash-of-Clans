"""Where the log lines of a ``cocbot`` command go: the console and a rotating file."""

import logging
import sys
from logging.handlers import RotatingFileHandler

from cocbot.config import LoggingConfig

LOG_FILE_NAME = "cocbot.log"
# The panel has a file of its own: it must never hold the bot's log file open (Windows
# would refuse to rotate it).
PANEL_LOG_NAME = "panel.log"
# Marks a record (``extra={FILE_ONLY: True}``) that is kept off the console.
FILE_ONLY = "file_only"
_LOGGER_NAME = "cocbot"
_HANDLER_MARK = "_cocbot_handler"


class _ConsoleFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return not getattr(record, FILE_ONLY, False)


def setup_logging(
    cfg: LoggingConfig, *, verbose: bool = False, quiet: bool = False, panel: bool = False
) -> None:
    """Attach a stderr handler and a rotating file handler to the ``cocbot`` logger.

    Idempotent: handlers from an earlier call are closed and replaced. ``quiet``:
    only errors on the console. ``panel``: for ``cocbot panel``, which draws on the
    console: only the file, and one of its own.
    """
    logger = logging.getLogger(_LOGGER_NAME)
    for handler in list(logger.handlers):
        if getattr(handler, _HANDLER_MARK, False):
            logger.removeHandler(handler)
            handler.close()
    level = logging.getLevelName(cfg.level)
    console_level = logging.DEBUG if verbose else logging.ERROR if quiet else level

    console = logging.StreamHandler(sys.stderr)
    console.setLevel(console_level)
    console.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
    console.addFilter(_ConsoleFilter())

    cfg.dir.mkdir(parents=True, exist_ok=True)
    file_handler = RotatingFileHandler(
        cfg.dir / (PANEL_LOG_NAME if panel else LOG_FILE_NAME),
        maxBytes=cfg.max_bytes,
        backupCount=cfg.backup_count,
        encoding="utf-8",
        delay=True,
    )
    file_handler.setLevel(level)
    file_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))

    for handler in (file_handler,) if panel else (console, file_handler):
        setattr(handler, _HANDLER_MARK, True)
        logger.addHandler(handler)
    logger.setLevel(min(level, console_level))
    logger.propagate = False
