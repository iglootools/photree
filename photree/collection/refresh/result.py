"""The outcome of a collection refresh and the errors that stop one."""

from dataclasses import dataclass
from enum import StrEnum, auto
from pathlib import Path

from photree.foundation.metadata_io import InvalidMetadataError
from photree.foundation.naming import NamingIssue


class CollectionRefreshErrorKind(StrEnum):
    """Why a collection refresh stopped."""

    ALBUM_NAMING = auto()
    """``path``: album whose name breaks the convention (``naming_issues``)."""

    ALBUM_MISSING_METADATA = auto()
    """``path``: album without a readable ``.photree/album.yaml``."""

    ALBUM_UNREADABLE_CURATED = auto()
    """``path``: album whose ``curated/metadata.yaml`` cannot be read."""

    COLLECTION_NAMING = auto()
    """``path``: collection whose name breaks the convention (``naming_issues``)."""

    COLLECTION_UNREADABLE_METADATA = auto()
    """``path``: collection whose ``collection.yaml`` cannot be read."""

    COLLECTION_WITHOUT_KIND = auto()
    """``path``: collection outside the directories of the kinds."""

    THEME_WITHOUT_CATEGORY = auto()
    """``path``: theme outside the directories of the categories."""

    DATE_COLLISION = auto()
    """``name``: the date; ``album_names``: the colliding albums."""

    IN_SEVERAL_EVENTS = auto()
    """``path``: album or event that several events list, ``events``: those."""

    EVENT_CYCLE = auto()
    """``path``: event that contains itself, directly or through its events."""

    DATED_NAME_TOO_LONG = auto()
    """``path``: event or era whose name, once dated, is over the limit."""

    INCOMPLETE_ERA = auto()
    """``path``: era whose ``collection.yaml`` has no thread or no period."""

    COLLECTION_TARGET_EXISTS = auto()
    """
    ``path``: event or era being renamed, ``None`` for an event to create;
    ``target``: the name already taken.
    """

    COLLECTION_MOVE_FAILED = auto()
    """
    ``path``: event or era being renamed; ``target``; ``cause``.

    The moves done before the failure are rolled back; ``stranded`` lists
    the directories that could not be put back, each with where it belongs.
    """

    UNREADABLE_REGIONS = auto()
    """``path``: ``regions.geojson`` that cannot be read; ``metadata_error``."""

    UNKNOWN_REGION = auto()
    """``path``: theme that looks for the region ``name``, which is not there."""

    UNKNOWN_ERA = auto()
    """``path``: theme that looks at the era of the ID ``name``, which is not there."""

    UNREADABLE_GROUPS = auto()
    """``path``: ``people-groups.yaml`` that cannot be read; ``metadata_error``."""

    UNKNOWN_GROUP = auto()
    """``path``: theme that looks for the group ``name``, which is not there."""

    EVENT_NOT_REMOVED = auto()
    """``path``: event whose album needs none anymore; ``cause``."""

    CATEGORY_NOT_CREATED = auto()
    """``path``: directory of a theme category; ``cause``."""

    MEMBERS_NOT_WRITTEN = auto()
    """``path``: event, era or theme whose members could not be saved; ``cause``."""


@dataclass(frozen=True)
class CollectionRefreshError:
    """
    An error encountered during collection refresh.

    Which fields are set depends on :attr:`kind` (see
    :class:`CollectionRefreshErrorKind`). Paths are absolute; the CLI renders
    them relative to the working directory.
    """

    kind: CollectionRefreshErrorKind
    path: Path | None = None
    target: Path | None = None
    name: str | None = None
    naming_issues: tuple[NamingIssue, ...] = ()
    album_names: tuple[str, ...] = ()
    events: tuple[Path, ...] = ()
    cause: OSError | None = None
    metadata_error: InvalidMetadataError | None = None
    stranded: tuple[tuple[Path, Path], ...] = ()
    """Each directory a failed move left out of place, then where it belongs."""


@dataclass(frozen=True)
class CollectionRefreshResult:
    """What a collection refresh changed, by name, and the errors that stopped it."""

    renamed: tuple[tuple[str, str], ...] = ()  # events, eras: old name, new name
    updated: tuple[str, ...] = ()  # eras and themes whose members changed
    created: tuple[str, ...] = ()  # directories of theme categories
    created_events: tuple[str, ...] = ()  # of one album, for new albums
    removed_events: tuple[str, ...] = ()  # of one album, which no album needs
    errors: tuple[CollectionRefreshError, ...] = ()

    @property
    def success(self) -> bool:
        """Whether the refresh hit no error."""
        return len(self.errors) == 0
