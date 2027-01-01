"""Plan giving a collection another title, and an event's albums with it."""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from enum import StrEnum, auto
from pathlib import Path

from photree.album.batch.renamer import RenameAction
from photree.album.naming import (
    check_album_naming,
    normalize_album_name,
    parse_album_name,
    reconstruct_name,
)
from photree.album.store.album_discovery import discover_gallery_albums
from photree.album.store.metadata import load_album_metadata
from photree.collection.membership import compute_held
from photree.collection.naming import (
    ParsedCollectionName,
    check_collection_naming,
    normalize_collection_name,
    parse_collection_name,
    reconstruct_collection_name,
)
from photree.collection.store.collection_discovery import discover_collections
from photree.collection.store.kind import find_collection_kind
from photree.collection.store.metadata import (
    load_collection_metadata,
    save_collection_metadata,
)
from photree.collection.store.protocol import CollectionKind, CollectionMetadata
from photree.common.unicode import nfc
from photree.foundation.gallery_metadata import resolve_name_rules
from photree.foundation.ids import CollectionId
from photree.foundation.layout import COLLECTIONS_DIR
from photree.foundation.name_rules import NameRules
from photree.foundation.naming import NamingIssue


class CollectionRenameErrorKind(StrEnum):
    """Why a collection cannot be given a title."""

    NOT_A_COLLECTION = auto()
    """It has no metadata, or is in no kind's directory."""
    NOT_AN_EVENT = auto()
    """The albums are to be renamed, and it is no event: they are not named after it."""
    TITLE_NOT_KEPT = auto()
    """The title would be read back as something else, such as a location."""
    BAD_NAME = auto()
    """A name would break the naming rules: see ``issues``."""


class CollectionRenameError(ValueError):
    """
    A collection cannot be renamed as asked.

    *name* is the name refused, and *issues* what is wrong with it.
    """

    def __init__(
        self,
        kind: CollectionRenameErrorKind,
        *,
        name: str | None = None,
        issues: tuple[NamingIssue, ...] = (),
    ) -> None:
        """Build the error from its *kind*, and the name refused."""
        self.kind = kind
        self.name = name
        self.issues = issues
        super().__init__(f"Cannot rename the collection: {kind}")


@dataclass(frozen=True)
class CollectionRenamePlan:
    """
    The renames that give a collection its new title.

    *actions* renames the collection, and the albums when they were asked for;
    empty when every name is the wanted one already. *left_albums* are those
    whose series stays the old title, because they were not asked for.
    """

    actions: tuple[RenameAction, ...]
    left_albums: tuple[Path, ...]
    follows_its_album: bool = False
    """Whether a refresh would give it back the name of its album."""


def _renamed_collection(collection_dir: Path, title: str, rules: NameRules) -> str:
    # A title that is a whole name, with a date, a location or tags of its own.
    if parse_collection_name(title) != ParsedCollectionName(None, title):
        raise CollectionRenameError(
            CollectionRenameErrorKind.TITLE_NOT_KEPT,
            name=title,
        )
    wanted = replace(parse_collection_name(collection_dir.name), title=title)
    name = normalize_collection_name(reconstruct_collection_name(wanted), rules)
    era = find_collection_kind(collection_dir.resolve()) is CollectionKind.ERA
    if issues := check_collection_naming(name, rules, era=era):
        raise CollectionRenameError(
            CollectionRenameErrorKind.BAD_NAME,
            name=name,
            issues=issues,
        )
    return name


def _renamed_album(album_dir: Path, series: str, rules: NameRules) -> str:
    parsed = parse_album_name(album_dir.name)
    if parsed is None:
        return album_dir.name
    name = normalize_album_name(
        reconstruct_name(replace(parsed, series=series)),
        rules,
    )
    if issues := check_album_naming(name, rules):
        raise CollectionRenameError(
            CollectionRenameErrorKind.BAD_NAME,
            name=name,
            issues=issues,
        )
    return name


def _events_metadata(gallery_dir: Path) -> dict[CollectionId, CollectionMetadata]:
    return {
        metadata.id: metadata
        for d in discover_collections(gallery_dir / COLLECTIONS_DIR)
        if find_collection_kind(d.resolve()) is CollectionKind.EVENT
        and (metadata := load_collection_metadata(d)) is not None
    }


def _albums_of_series(
    gallery_dir: Path,
    event_id: CollectionId,
    events: Mapping[CollectionId, CollectionMetadata],
    series: str,
) -> tuple[Path, ...]:
    """
    Return the albums of an event, nested events included, that have that *series*.

    An album with another series, such as that of a nested event, was not named
    after this one.
    """
    held = compute_held([event_id], events)
    named = [
        album_dir
        for album_dir in discover_gallery_albums(gallery_dir)
        if (parsed := parse_album_name(album_dir.name)) is not None
        and parsed.series is not None
        and nfc(parsed.series) == nfc(series)
    ]
    return tuple(
        album_dir
        for album_dir in named
        if (metadata := load_album_metadata(album_dir)) is not None
        and metadata.id in held
    )


def keep_event(event_dir: Path) -> None:
    """Stop the event at *event_dir* from following its album: it keeps its name."""
    metadata = load_collection_metadata(event_dir)
    if metadata is not None:
        save_collection_metadata(
            event_dir,
            metadata.model_copy(update={"follows_album": None}),
        )


def plan_collection_rename(
    gallery_dir: Path,
    collection_dir: Path,
    title: str,
    *,
    rename_albums: bool,
) -> CollectionRenamePlan:
    """
    Plan giving the collection of *gallery_dir* at *collection_dir* that *title*.

    Its date, location and tags are kept. With *rename_albums*, the albums of an
    event whose series is its old title get the new one as their series.

    Raises :class:`CollectionRenameError` when it cannot be done, and
    :class:`~photree.foundation.metadata_io.InvalidMetadataError` when an album
    or a collection cannot be read.
    """
    kind = find_collection_kind(collection_dir.resolve())
    metadata = load_collection_metadata(collection_dir)
    if kind is None or metadata is None:
        raise CollectionRenameError(CollectionRenameErrorKind.NOT_A_COLLECTION)
    if rename_albums and kind is not CollectionKind.EVENT:
        raise CollectionRenameError(CollectionRenameErrorKind.NOT_AN_EVENT)

    rules = resolve_name_rules(gallery_dir)
    new_name = _renamed_collection(collection_dir, title.strip(), rules)
    old_title = parse_collection_name(collection_dir.name).title
    new_title = parse_collection_name(new_name).title
    albums = (
        _albums_of_series(
            gallery_dir,
            metadata.id,
            _events_metadata(gallery_dir),
            old_title,
        )
        if kind is CollectionKind.EVENT and nfc(old_title) != nfc(new_title)
        else ()
    )
    wanted = [
        (collection_dir, new_name),
        *(
            [(album, _renamed_album(album, new_title, rules)) for album in albums]
            if rename_albums
            else []
        ),
    ]
    return CollectionRenamePlan(
        actions=tuple(
            RenameAction(directory, directory.name, name)
            for directory, name in wanted
            if name != directory.name
        ),
        left_albums=() if rename_albums else albums,
        follows_its_album=metadata.follows_its_album,
    )
