"""
NovaGhost — DSA screenshot buffer.
Thread-safe, ordered collection of captured problem screenshots.
"""

import threading
from typing import List

from PIL import Image


class DsaBuffer:
    """Ordered, lock-protected list of PIL images (top-to-bottom problem parts)."""

    def __init__(self) -> None:
        self._images: List[Image.Image] = []
        self._lock = threading.Lock()

    def add(self, img: Image.Image) -> int:
        """Appends an image and returns the new count."""
        with self._lock:
            self._images.append(img)
            return len(self._images)

    def snapshot(self) -> List[Image.Image]:
        with self._lock:
            return list(self._images)

    def clear(self) -> None:
        with self._lock:
            self._images.clear()

    def count(self) -> int:
        with self._lock:
            return len(self._images)
