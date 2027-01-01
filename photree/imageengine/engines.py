"""Which engine converts the images on this machine."""

import sys

from photree.imageengine.engine import ImageEngine
from photree.imageengine.pillow import PillowEngine
from photree.imageengine.sips import SipsEngine


def local_image_engine(platform: str = sys.platform) -> ImageEngine:
    """
    Return the engine of a machine running *platform*, this one's by default.

    ``sips`` comes with macOS and keeps what the other engine loses, such as the
    HDR gain curve. The libraries of the other engine are installed everywhere but
    there (the markers in ``pyproject.toml``).
    """
    return SipsEngine() if platform == "darwin" else PillowEngine()
