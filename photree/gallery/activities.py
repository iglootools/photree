"""
The activities in use in a gallery: list them, and rename one everywhere.

An activity is a word that the user writes in an album, an event or a GPS track,
and that a theme looks for. Nothing says which words there are, so these two keep
them few: the first shows what is used once or by nothing, the second merges it.
"""

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum, auto
from pathlib import Path

from photree.album.curating import count_activities
from photree.album.store.album_discovery import discover_gallery_albums
from photree.album.store.curated import plan_activity_rename, rename_activity
from photree.collection.store.collection_discovery import discover_collections
from photree.collection.store.metadata import (
    load_collection_metadata,
    save_collection_metadata,
)
from photree.collection.store.protocol import CollectionMetadata, ThemeFilter
from photree.foundation.activity import Activity
from photree.foundation.layout import COLLECTIONS_DIR
from photree.gps_track.store.discovery import discover_gps_tracks
from photree.gps_track.store.metadata import (
    load_gps_track_metadata,
    save_gps_track_metadata,
)
from photree.gps_track.store.protocol import GpsTrackMetadata


@dataclass(frozen=True)
class ActivityUse:
    """How many albums, events and GPS tracks have an activity, and its themes."""

    activity: Activity
    albums: int
    events: int
    gps_tracks: int
    themes: tuple[str, ...]
    """The names of the themes whose filter names it, to look for it or exclude it."""


class ActivityRenameErrorKind(StrEnum):
    """Why an activity cannot be renamed."""

    UNUSED = auto()
    """Nothing in the gallery has it: likely misspelled."""

    RECORDED = auto()
    """A recording of a GPS track says it, and would still do."""

    EXCLUDED = auto()
    """A theme would look for the new name and exclude it, and so show nothing."""


class ActivityRenameError(ValueError):
    """An activity that cannot be renamed, and the directories that say why."""

    def __init__(
        self,
        kind: ActivityRenameErrorKind,
        directories: Sequence[Path] = (),
    ) -> None:
        """Build the error from its kind and the directories."""
        self.kind = kind
        self.directories = tuple(directories)
        super().__init__(f"the activity cannot be renamed: {kind}")


@dataclass(frozen=True)
class ActivityRenamePlan:
    """What a rename changes: albums, and the new metadata of the rest."""

    old: Activity
    new: Activity
    albums: tuple[Path, ...]
    collections: Mapping[Path, CollectionMetadata]
    gps_tracks: Mapping[Path, GpsTrackMetadata]


def _load_collections(gallery_dir: Path) -> dict[Path, CollectionMetadata]:
    return {
        directory: metadata
        for directory in discover_collections(gallery_dir / COLLECTIONS_DIR)
        if (metadata := load_collection_metadata(directory)) is not None
    }


def _load_gps_tracks(gallery_dir: Path) -> dict[Path, GpsTrackMetadata]:
    return {
        directory: metadata
        for directory in discover_gps_tracks(gallery_dir)
        if (metadata := load_gps_track_metadata(directory)) is not None
    }


def _filter_activities(wanted: ThemeFilter | None) -> set[Activity]:
    return (
        {
            *wanted.activities,
            *wanted.and_activities,
            *wanted.excluded_activities,
        }
        if wanted is not None
        else set()
    )


def list_activities(gallery_dir: Path) -> tuple[ActivityUse, ...]:
    """
    Return the activities in use in the gallery, by name.

    One that only a theme names is there too: it may be misspelled.
    """
    collections = _load_collections(gallery_dir)
    albums = count_activities(discover_gallery_albums(gallery_dir))
    events = Counter(a for m in collections.values() for a in set(m.activities or ()))
    gps_tracks = Counter(
        a
        for m in _load_gps_tracks(gallery_dir).values()
        for a in set(m.find_activities())
    )
    themes: defaultdict[Activity, list[str]] = defaultdict(list)
    for directory, metadata in collections.items():
        for activity in _filter_activities(metadata.filter):
            themes[activity].append(directory.name)
    return tuple(
        ActivityUse(
            activity,
            albums[activity],
            events[activity],
            gps_tracks[activity],
            tuple(sorted(themes.get(activity, ()))),
        )
        for activity in sorted({*albums, *events, *gps_tracks, *themes})
    )


def _renamed(
    activities: Iterable[Activity],
    old: Activity,
    new: Activity,
) -> list[Activity]:
    return list(dict.fromkeys(new if a == old else a for a in activities))


def _rename_in_collection(
    metadata: CollectionMetadata,
    old: Activity,
    new: Activity,
) -> CollectionMetadata:
    wanted = metadata.filter
    return metadata.model_copy(
        update={
            **(
                {"activities": _renamed(metadata.activities, old, new)}
                if metadata.activities is not None
                else {}
            ),
            **(
                {
                    "filter": wanted.model_copy(
                        update={
                            "activities": _renamed(wanted.activities, old, new),
                            "and_activities": _renamed(wanted.and_activities, old, new),
                            "excluded_activities": _renamed(
                                wanted.excluded_activities,
                                old,
                                new,
                            ),
                        },
                    ),
                }
                if wanted is not None
                else {}
            ),
        },
    )


def _is_contradictory(wanted: ThemeFilter | None) -> bool:
    return wanted is not None and not {
        *wanted.activities,
        *wanted.and_activities,
    }.isdisjoint(wanted.excluded_activities)


def plan_activity_rename_everywhere(
    gallery_dir: Path,
    old: Activity,
    new: Activity,
) -> ActivityRenamePlan:
    """
    Return what to change for the activity *old* of the gallery to be *new*.

    What has both keeps one. Raises :class:`ActivityRenameError` when it cannot be
    renamed, :class:`~photree.foundation.curated_text.CuratedLayoutError` when the file
    of an album must be edited by hand, and
    :class:`~photree.foundation.metadata_io.InvalidMetadataError` when a file
    cannot be read.
    """
    gps_tracks = _load_gps_tracks(gallery_dir)
    recorded = [
        directory
        for directory, metadata in gps_tracks.items()
        if metadata.activities is None and old in metadata.find_activities()
    ]
    if recorded:
        raise ActivityRenameError(ActivityRenameErrorKind.RECORDED, recorded)
    plan = ActivityRenamePlan(
        old,
        new,
        albums=tuple(
            album
            for album in discover_gallery_albums(gallery_dir)
            if plan_activity_rename(album, old, new) is not None
        ),
        collections={
            directory: _rename_in_collection(metadata, old, new)
            for directory, metadata in _load_collections(gallery_dir).items()
            if old
            in {*(metadata.activities or ()), *_filter_activities(metadata.filter)}
        },
        gps_tracks={
            directory: metadata.model_copy(
                update={"activities": tuple(_renamed(metadata.activities, old, new))},
            )
            for directory, metadata in gps_tracks.items()
            if metadata.activities is not None and old in metadata.activities
        },
    )
    if not (plan.albums or plan.collections or plan.gps_tracks):
        raise ActivityRenameError(ActivityRenameErrorKind.UNUSED)
    contradictory = [
        directory
        for directory, metadata in plan.collections.items()
        if _is_contradictory(metadata.filter)
    ]
    if contradictory:
        raise ActivityRenameError(ActivityRenameErrorKind.EXCLUDED, contradictory)
    return plan


def apply_activity_rename(plan: ActivityRenamePlan) -> None:
    """Make the changes of *plan*."""
    for album in plan.albums:
        rename_activity(album, plan.old, plan.new)
    for directory, metadata in plan.collections.items():
        save_collection_metadata(directory, metadata)
    for directory, metadata in plan.gps_tracks.items():
        save_gps_track_metadata(directory, metadata)
