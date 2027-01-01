"""What splitting and merging albums share: their refusals, and the new names."""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum, auto
from pathlib import Path

from photree.album.naming import ParsedAlbumName, check_album_naming, parse_album_name
from photree.album.store.album_discovery import discover_peer_albums, is_album
from photree.album.store.metadata import load_album_metadata
from photree.common.kebab import kebab
from photree.dates import is_day_precision, parse_year_prefix
from photree.foundation.ids import AlbumId
from photree.foundation.naming import NamingIssue


class RegroupErrorKind(StrEnum):
    """Why albums cannot be split or merged. Nothing was changed."""

    NOT_AN_ALBUM = auto()
    """No ``album.yaml``, or no media source."""
    INVALID_NAME = auto()
    """The album's name, or one it would give, breaks the naming rules."""
    TARGET_EXISTS = auto()
    """Something else has the name of an album to be made."""

    NO_SUCH_MEDIA_SOURCE = auto()
    """The album lacks the media source to count."""
    NO_CAPTURE_DATES = auto()
    TOO_MANY_PARTS = auto()
    """The part numbers would exceed two digits."""
    DATE_COLLISION = auto()
    """Other albums of a day would not be told apart from the new ones."""

    DUPLICATE_ALBUM = auto()
    DIFFERENT_GALLERIES = auto()
    MIXED_PRIVACY = auto()
    MEDIA_SOURCE_TYPE_MISMATCH = auto()
    MEDIA_CONFLICT = auto()
    """The same media item, or file, is in several albums."""
    EXTRA_FILES = auto()
    """An album holds files a merge would not carry over, and so would lose."""


class RegroupError(ValueError):
    """
    Albums that cannot be split or merged.

    *names* holds what the kind is about: album names for DATE_COLLISION,
    media sources for MEDIA_SOURCE_TYPE_MISMATCH, the one asked for then those
    of the album for NO_SUCH_MEDIA_SOURCE, and paths starting with the
    album's name for MEDIA_CONFLICT and EXTRA_FILES. *issues* is set for
    INVALID_NAME, whose *path* carries the invalid name.
    """

    def __init__(
        self,
        kind: RegroupErrorKind,
        path: Path,
        *,
        names: tuple[str, ...] = (),
        issues: tuple[NamingIssue, ...] = (),
    ) -> None:
        """Build the error from its *kind*, the path it is about and its details."""
        self.kind = kind
        self.path = path
        self.names = names
        self.issues = issues
        super().__init__(f"{kebab(kind)}: {path}")


@dataclass(frozen=True)
class NamedAlbum:
    """An album to split or merge: where it is, its ID and its parsed name."""

    path: Path
    album_id: AlbumId
    name: ParsedAlbumName


def load_named_album(album_dir: Path) -> NamedAlbum:
    """
    Return the album at *album_dir*, resolved.

    Raises :class:`RegroupError` when it is not an album or its name breaks the
    naming rules: a name photree misreads would be rebuilt into another one.
    """
    path = album_dir.resolve()
    metadata = load_album_metadata(path)
    if metadata is None or not is_album(path):
        raise RegroupError(RegroupErrorKind.NOT_AN_ALBUM, path)
    require_valid_name(path)
    parsed = parse_album_name(path.name)
    if parsed is None:
        raise RegroupError(RegroupErrorKind.INVALID_NAME, path)
    return NamedAlbum(path, metadata.id, parsed)


def require_valid_name(album_dir: Path) -> None:
    """Raise :class:`RegroupError` when *album_dir*'s name breaks the naming rules."""
    issues = check_album_naming(album_dir.name)
    if issues:
        raise RegroupError(RegroupErrorKind.INVALID_NAME, album_dir, issues=issues)


def require_free_target(target: Path, album_dir: Path) -> None:
    """
    Raise :class:`RegroupError` when *target* cannot be made from *album_dir*.

    It is taken, unless it is *album_dir* itself, or its name is invalid: a
    date range or a part number can make it too long.
    """
    require_valid_name(target)
    if target.exists() and not target.samefile(album_dir):
        raise RegroupError(RegroupErrorKind.TARGET_EXISTS, target)


def sibling_album_dir(album_dir: Path, name: str) -> Path:
    """
    Return where the album *name*, made from *album_dir*, goes.

    Beside it, or under its own year when *album_dir* is filed by year, as a
    gallery does.
    """
    parent = album_dir.parent
    return (
        parent.parent / parse_year_prefix(name) / name
        if parent.name == parse_year_prefix(album_dir.name)
        else parent / name
    )


@dataclass(frozen=True)
class NamedPeer:
    """Another album, by its directory name."""

    directory: str
    name: ParsedAlbumName


def find_other_albums(
    albums: Sequence[Path],
    gallery_dir: Path | None,
) -> list[NamedPeer]:
    """Return the albums beside *albums* and in their gallery, but not them."""
    return [
        NamedPeer(peer.name, parsed)
        for peer in discover_peer_albums(albums, gallery_dir)
        if peer not in albums and (parsed := parse_album_name(peer.name)) is not None
    ]


def find_date_collisions(
    new: Sequence[ParsedAlbumName],
    peers: Sequence[NamedPeer],
) -> tuple[str, ...]:
    """
    Return the names of the *peers* that a day's *new* albums collide with.

    The rule of :func:`~photree.album.naming.check_batch_date_collisions`,
    private albums included when they share a part: theirs are numbered too.
    """
    return tuple(
        peer.directory
        for peer in peers
        if any(_collide(name, peer.name) for name in new)
    )


def _collide(a: ParsedAlbumName, b: ParsedAlbumName) -> bool:
    same_day = a.date == b.date and is_day_precision(a.date)
    match (a.part, b.part):
        case (str(), str()):
            told_apart = a.part != b.part
        case _:
            # A private album may be a day's unnumbered catch-all.
            told_apart = a.private
    return same_day and a.private == b.private and not told_apart
