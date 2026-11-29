"""The outcome of a collection refresh and the errors that stop one."""

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from photree.album.naming import NamingIssue
from photree.album.store.hidden_names import StrandedAlbum


class CollectionRefreshErrorKind(StrEnum):
    """Why a collection refresh stopped."""

    ALBUM_NAMING = "album-naming"
    """``path``: album whose name breaks the convention (``naming_issues``)."""

    ALBUM_MISSING_METADATA = "album-missing-metadata"
    """``path``: album without a readable ``.photree/album.yaml``."""

    COLLECTION_NAMING = "collection-naming"
    """``path``: collection whose name breaks the convention (``naming_issues``)."""

    COLLECTION_UNREADABLE_METADATA = "collection-unreadable-metadata"
    """``path``: collection whose ``collection.yaml`` cannot be read."""

    DATE_COLLISION = "date-collision"
    """``name``: the date; ``album_names``: the colliding albums."""

    ALBUM_RENAME_CONFLICT = "album-rename-conflict"
    """``path``: album; ``target``: title-sync name already taken."""

    COLLECTION_TARGET_EXISTS = "collection-target-exists"
    """``path``: collection being renamed (``None`` on create); ``target``."""

    SERIES_NAME_CONFLICT = "series-name-conflict"
    """``name``: implicit collection name claimed by two album series runs."""

    SERIES_NAME_TOO_LONG = "series-name-too-long"
    """
    ``name``: series whose implicit collection name, the run's date or date
    range plus the series, is over the filesystem's name limit;
    ``album_names``: the run's albums.
    """

    COLLECTION_MOVE_FAILED = "collection-move-failed"
    """
    ``path``: collection being renamed; ``target``; ``reason``.

    The moves done before the failure are rolled back; ``stranded`` lists
    the directories that could not be put back, each with where it belongs.
    """

    STRANDED_COLLECTION_MOVE = "stranded-collection-move"
    """
    ``path``: a collection an earlier run left in the staging area;
    ``target``: where it belongs.
    """

    STRANDED_ALBUM = "stranded-album"
    """``stranded_album``: an album an interrupted operation left hidden."""

    FILESYSTEM_ERROR = "filesystem-error"
    """``path`` (and ``target``): what a failed write named; ``reason``: why."""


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
    reason: str | None = None
    stranded: tuple[tuple[Path, Path], ...] = ()
    """Each directory a failed move left out of place, then where it belongs."""
    stranded_album: StrandedAlbum | None = None


def filesystem_error(exc: OSError) -> CollectionRefreshError:
    """Return the refresh error for a write that failed with *exc*."""
    return CollectionRefreshError(
        CollectionRefreshErrorKind.FILESYSTEM_ERROR,
        path=Path(exc.filename) if exc.filename is not None else None,
        target=Path(exc.filename2) if exc.filename2 is not None else None,
        reason=exc.strerror or str(exc),
    )


@dataclass(frozen=True)
class CollectionRefreshResult:
    """What a collection refresh changed, by name, and the errors that stopped it."""

    created: tuple[str, ...] = ()
    updated: tuple[str, ...] = ()
    renamed: tuple[tuple[str, str], ...] = ()  # old name, then new name
    deleted: tuple[str, ...] = ()
    kept_directories: tuple[str, ...] = ()
    """Deleted collections whose directory was kept: it holds other files."""
    album_renames: tuple[tuple[str, str], ...] = ()  # old name, then new name
    errors: tuple[CollectionRefreshError, ...] = ()

    @property
    def success(self) -> bool:
        """Whether the refresh hit no error."""
        return len(self.errors) == 0
