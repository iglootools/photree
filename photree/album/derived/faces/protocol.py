"""The face cache's on-disk layout, model defaults and per-source state model."""

from pydantic import Field

from photree.album.store.media_source import MediaKey
from photree.foundation.model import PhotreeModel

FACES_DIR = "cache/faces"
"""Subdirectory under ``.photree/`` for face detection cache (album-level)."""

FACES_STATE_SUFFIX = ".yaml"
"""Suffix for per-media-source processing state files."""

FACES_UNSUPPORTED_SUFFIX = ".unsupported.yaml"
"""Suffix for the files that record the images no thumbnail could be made of."""

FACES_DATA_SUFFIX = ".npz"
"""Suffix for per-media-source face data (numpy compressed)."""

THUMBS_DIR_SUFFIX = "-thumbs"
"""Suffix for per-media-source thumbnail directories (e.g. ``main-thumbs``)."""

THUMB_MAX_DIMENSION = 1600
"""Maximum pixel dimension for face detection thumbnails."""

DETECTOR_SIZE = 1280
"""The side, in pixels, of the square a thumbnail is fitted in to find its faces."""

DEFAULT_MODEL_NAME = "buffalo_l"
DEFAULT_MODEL_VERSION = "1.1"
"""Changed with the model, or with the sizes above: every image is detected again."""

# InsightFace embedding dimension for buffalo_l / ArcFace
EMBEDDING_DIM = 512


class FaceProcessedKey(PhotreeModel):
    """What was recorded for one processed image: its mtime, face count and sizes."""

    mtime: float = Field(description="File modification time at processing time.")
    file_name: str = Field(description="Original filename (for logging/debugging).")
    face_count: int = Field(description="Number of faces detected (0 = no faces).")
    orig_width: int = Field(description="Original image width in pixels.")
    orig_height: int = Field(description="Original image height in pixels.")
    thumb_width: int = Field(description="Thumbnail width after aspect-ratio resize.")
    thumb_height: int = Field(description="Thumbnail height after aspect-ratio resize.")


class FaceProcessingState(PhotreeModel):
    """Per-media-source face detection state in ``.photree/cache/faces/{name}.yaml``."""

    model_name: str = Field(default=DEFAULT_MODEL_NAME)
    model_version: str = Field(default=DEFAULT_MODEL_VERSION)
    processed_keys: dict[MediaKey, FaceProcessedKey] = Field(default_factory=dict)


class UnsupportedFaceImage(PhotreeModel):
    """An image the image engine does not support, and its mtime when it was tried."""

    mtime: float = Field(description="File modification time when it was tried.")
    file_name: str = Field(description="Original filename.")


class UnsupportedFaceImages(PhotreeModel):
    """
    The images of a media source whose faces are unknown, for want of a thumbnail.

    In ``.photree/cache/faces/{name}.unsupported.yaml``, which exists only when
    there are some.
    """

    engine: str = Field(description="The identity of the image engine that tried.")
    images: dict[MediaKey, UnsupportedFaceImage]
