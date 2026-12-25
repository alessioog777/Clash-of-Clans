"""Reads picture files. ``cv2.imread`` finds no file on Windows whose path has a letter
outside ASCII ("C:\\Users\\Jörg"), so the bytes are read here and only decoded there."""

from pathlib import Path

import cv2
import numpy as np


def read_image(path: str | Path, flags: int = cv2.IMREAD_COLOR) -> np.ndarray | None:
    """None when there is no such file or it is no picture, as with ``cv2.imread``."""
    try:
        data = Path(path).read_bytes()
    except OSError:
        return None
    return cv2.imdecode(np.frombuffer(data, np.uint8), flags) if data else None
