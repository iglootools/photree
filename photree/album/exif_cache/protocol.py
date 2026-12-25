"""The EXIF cache's on-disk models and layout constants."""

from pydantic import Field

from photree.foundation.model import PhotreeModel

EXIF_CACHE_DIR = "cache/exif"
"""Subdirectory under ``.photree/`` for the EXIF cache."""

EXIF_CACHE_VERSION = 3
"""Current cache layout version.

Version 1 keyed entries by bare filename stem across ``{name}-jpg/`` and
``{name}-vid/`` and stored bare filenames, so ``clip.jpg`` and ``clip.mp4``
collided and videos were reported under the JPEG directory. Version 2 keys
entries by ``{subdir}/{stem}`` and stores the album-relative path. Version 3
adds the GPS position. Older caches are not migrated: they are treated as
absent and rebuilt by the next refresh.
"""


class ExifCacheEntry(PhotreeModel):
    """The cached EXIF data of one browsable file, with its mtime when read."""

    mtime: float = Field(description="File modification time at cache time.")
    file_name: str = Field(
        description=(
            "Album-relative path of the browsable file "
            "(e.g. ``main-vid/IMG_0115.MOV``); a bare filename in version 1."
        ),
    )
    timestamp: str | None = Field(
        description="ISO-format EXIF timestamp, or None if no timestamp found.",
    )
    latitude: float | None = Field(
        default=None,
        description="GPS latitude in decimal degrees, or None if not located.",
    )
    longitude: float | None = Field(
        default=None,
        description="GPS longitude in decimal degrees, or None if not located.",
    )


class ExifCache(PhotreeModel):
    """
    Per-media-source EXIF cache in ``.photree/cache/exif/{name}.yaml``.

    ``files`` is keyed by ``{subdir}/{stem}`` (e.g. ``main-jpg/IMG_0410``).
    """

    version: int = Field(
        default=1,
        description="Cache layout version; files without the field are version 1.",
    )
    files: dict[str, ExifCacheEntry] = Field(default_factory=dict)

    @property
    def is_current(self) -> bool:
        """Return whether the cache uses :data:`EXIF_CACHE_VERSION`'s layout."""
        return self.version == EXIF_CACHE_VERSION
