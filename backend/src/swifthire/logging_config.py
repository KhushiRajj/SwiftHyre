from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

_FORMATTER = logging.Formatter('%(asctime)s [%(levelname)s] %(name)s: %(message)s')


def configure_logging(log_dir: Path) -> Path:
    """Configure console and rotating file logging for SwiftHyre without duplicating handlers."""
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = (log_dir / 'swifthire.log').resolve()

    logger = logging.getLogger('swifthire')
    logger.setLevel(logging.INFO)

    target_path = str(log_file)
    has_file_handler = False
    for handler in list(logger.handlers):
        if isinstance(handler, RotatingFileHandler):
            if getattr(handler, 'baseFilename', '') == target_path:
                has_file_handler = True
            else:
                logger.removeHandler(handler)
                handler.close()
    if not has_file_handler:
        file_handler = RotatingFileHandler(
            target_path,
            maxBytes=2_000_000,
            backupCount=3,
            encoding='utf-8',
        )
        file_handler.setLevel(logging.INFO)
        file_handler.setFormatter(_FORMATTER)
        logger.addHandler(file_handler)

    has_stream_handler = any(
        type(handler) is logging.StreamHandler
        for handler in logger.handlers
    )
    if not has_stream_handler:
        stream_handler = logging.StreamHandler()
        stream_handler.setLevel(logging.INFO)
        stream_handler.setFormatter(_FORMATTER)
        logger.addHandler(stream_handler)

    return log_file
