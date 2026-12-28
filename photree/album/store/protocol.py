"""The names of an album's metadata files and the model of ``album.yaml``."""

from pydantic import Field

from photree.foundation.ids import AlbumId
from photree.foundation.model import PhotreeModel

ALBUM_YAML = "album.yaml"
MEDIA_IDS_DIR = "media-ids"
CURATED_DIR = "curated"
CACHE_DIR = "cache"
NEEDS_REBUILD_DIR = "needs-rebuild"


class AlbumMetadata(PhotreeModel):
    """Per-album metadata stored in ``.photree/album.yaml``."""

    id: AlbumId = Field(description="UUID v7 identifying the album.")
