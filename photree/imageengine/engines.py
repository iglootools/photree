"""Which engine converts the images on this machine."""

from photree.imageengine.engine import ImageEngine
from photree.imageengine.sips import SipsEngine


def local_image_engine() -> ImageEngine:
    """Return the engine of this machine."""
    return SipsEngine()
