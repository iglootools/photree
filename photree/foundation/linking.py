"""How materialized files (browsable dirs, exports) reference their source."""

from enum import StrEnum, auto


class LinkMode(StrEnum):
    """How main-dir files reference their source."""

    COPY = auto()
    HARDLINK = auto()
    SYMLINK = auto()
