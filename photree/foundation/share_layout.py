"""
Export layout enums: how albums are organized within a share directory.

They live in the foundation layer (rather than in ``album.exporter``) so that
``clihelpers`` and ``config`` can reference them without depending on the
album package.
"""

from enum import StrEnum, auto


class AlbumShareLayout(StrEnum):
    """How an album is exported."""

    BROWSABLE_JPG = auto()
    BROWSABLE = auto()
    ALL = auto()
    ARCHIVE = auto()


class ShareDirectoryLayout(StrEnum):
    """How albums are organized within the share directory."""

    FLAT = auto()
    ALBUMS = auto()
    BY_MONTH = auto()
