"""
Set what the user says about an album: its kind, and its activities.

They are in the album's ``.photree/curated/``, which photree never fills by
itself: see :mod:`photree.album.store.curated`.
"""

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from photree.album.store.curated import (
    AlbumKind,
    activities_path,
    add_activities,
    load_curated_metadata,
    parse_activity_types,
    plan_activities_removal,
    plan_album_kind,
    plan_entries,
    remove_activities,
    set_album_kind,
)
from photree.foundation.activity import Activity
from photree.foundation.metadata_io import load_yaml_mapping, read_or_none


@dataclass(frozen=True)
class CuratedState:
    """What the user says about an album; *kind* is ``None`` when unsaid."""

    kind: AlbumKind | None
    activities: tuple[Activity, ...]


@dataclass(frozen=True)
class CuratedEdit:
    """What to change in what the user says about an album."""

    kind: AlbumKind | None = None
    added_activities: Sequence[Activity] = ()
    removed_activities: Sequence[Activity] = ()


class UnlistedActivityError(ValueError):
    """An activity to remove that the album does not have: likely misspelled."""

    def __init__(self, activity: Activity) -> None:
        """Build the error from the activity."""
        self.activity = activity
        super().__init__(f"the album has no activity {activity!r}")


def load_curated_state(album_dir: Path) -> CuratedState:
    """
    Return what the user says about *album_dir*.

    Raises :class:`~photree.foundation.metadata_io.InvalidMetadataError` when a
    file of its ``curated/`` cannot be read.
    """
    activities = load_yaml_mapping(activities_path(album_dir)) or {}
    return CuratedState(
        load_curated_metadata(album_dir).kind,
        tuple(sorted(parse_activity_types(activities))),
    )


def plan_curated_edit(album_dir: Path, edit: CuratedEdit) -> CuratedState:
    """
    Return what the user says about *album_dir* once *edit* is made.

    Raises :class:`UnlistedActivityError` when an activity to remove is not
    there, :class:`~photree.foundation.curated_text.CuratedLayoutError` when a file
    must be edited by hand, and as :func:`load_curated_state` does.
    """
    current = load_curated_state(album_dir)
    for activity in edit.removed_activities:
        if activity not in current.activities:
            raise UnlistedActivityError(activity)
    if edit.kind is not None:
        plan_album_kind(album_dir, edit.kind)
    plan_activities_removal(album_dir, edit.removed_activities)
    plan_entries(album_dir, "activities", "type", edit.added_activities)
    kept = {a for a in current.activities if a not in edit.removed_activities}
    return CuratedState(
        edit.kind if edit.kind is not None else current.kind,
        tuple(sorted({*kept, *edit.added_activities})),
    )


def edit_curated(album_dir: Path, edit: CuratedEdit) -> CuratedState:
    """Make the changes :func:`plan_curated_edit` plans, and return its result."""
    updated = plan_curated_edit(album_dir, edit)
    if edit.kind is not None:
        set_album_kind(album_dir, edit.kind)
    remove_activities(album_dir, edit.removed_activities)
    add_activities(album_dir, edit.added_activities)
    return updated


def count_activities(album_dirs: Iterable[Path]) -> Counter[Activity]:
    """Count the albums that have each activity, leaving out unreadable files."""
    return Counter(
        activity
        for album_dir in album_dirs
        for state in [read_or_none(load_curated_state, album_dir)]
        if state is not None
        for activity in state.activities
    )
