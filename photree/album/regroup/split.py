"""
Split an album into several, each holding at most a number of media.

An album of one day is cut between any two photos, into numbered parts. A
longer one is cut only between two days, and each new album is dated by the days
it holds. The media sources that are not counted follow the cuts of the others.

:func:`plan_album_split` decides, :func:`carry_out_album_split` moves the files.
"""

from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, time
from functools import reduce
from itertools import accumulate, groupby, pairwise
from pathlib import Path

from photree.album.exif import read_exif_timestamps_by_file
from photree.album.id import generate_album_id
from photree.album.media import (
    compute_media_id_transfer,
    find_variant_files,
    remove_empty_dirs,
)
from photree.album.naming import PART_DIGITS, ParsedAlbumName, reconstruct_name
from photree.album.regroup.rules import (
    NamedAlbum,
    RegroupError,
    RegroupErrorKind,
    find_date_collisions,
    find_other_albums,
    load_named_album,
    require_free_target,
    sibling_album_dir,
)
from photree.album.store.curated import read_curated_files, write_curated_files
from photree.album.store.file_matching import dedup_media_dict
from photree.album.store.media_metadata import (
    MediaMetadata,
    load_media_metadata,
    save_media_metadata,
)
from photree.album.store.media_source import (
    DEFAULT_MEDIA_SOURCE,
    MediaSource,
    MediaSourceName,
)
from photree.album.store.media_sources_discovery import discover_media_sources
from photree.album.store.metadata import save_album_metadata
from photree.album.store.needs_rebuild import mark_for_rebuild, needs_rebuild
from photree.album.store.protocol import AlbumMetadata
from photree.common.filechanges import make_dirs, move_files, rename_path
from photree.common.fs import list_files
from photree.dates import (
    DateRange,
    InvalidDateError,
    date_range,
    format_days,
    is_day_precision,
)
from photree.foundation.ids import AlbumId
from photree.foundation.staging import StagingKind, prune_staging_dir, staging_dir

DEFAULT_MAX_MEDIA = 80
"""What Facebook accepts in one album."""

_MAX_PART = 10**PART_DIGITS - 1

_START_OF_TIME = datetime.combine(date.min, time.min)

type ReadTimestampsFn = Callable[[list[Path]], list[tuple[Path, datetime]]]
"""Reads the capture time of files, leaving out those that have none."""


@dataclass(frozen=True, order=True)
class MediaItem:
    """One photo or video of a media source, whatever its variants."""

    media_source: MediaSourceName
    key: str
    is_video: bool


@dataclass(frozen=True)
class TimedItem:
    """
    A media item, and the time it is sorted by.

    *captured* is when it was taken, ``None`` when its file does not say.
    *placed* is the same, or a time that puts it next to its neighbours.
    """

    item: MediaItem
    captured: datetime | None
    placed: datetime


def compute_placed_items(
    items: Sequence[tuple[MediaItem, datetime | None]],
    days: DateRange | None,
) -> tuple[TimedItem, ...]:
    """
    Return the *items* of one media source with the time each is sorted by.

    One without a capture time takes that of the item before it, in the order
    of *items*, or of the first that has one. With *days*, the days of an album
    longer than one, a time outside them counts as the nearest one: the name
    holds the date, and a camera's clock can be wrong.
    """
    times = [
        _clamped(captured, days) if captured is not None and days else captured
        for _, captured in items
    ]
    earliest = datetime.combine(days[0], time.min) if days else _START_OF_TIME
    first = next((t for t in times if t is not None), earliest)
    placed = accumulate(times, lambda last, t: last if t is None else t, initial=first)
    next(placed)
    return tuple(
        TimedItem(item, captured, at if at is not None else first)
        for (item, captured), at in zip(items, placed, strict=True)
    )


def _clamped(timestamp: datetime, days: DateRange) -> datetime:
    first, last = days
    return min(
        max(timestamp, datetime.combine(first, time.min)),
        datetime.combine(last, time.max),
    )


def _fill(sizes: Sequence[int], limit: int) -> Iterator[int]:
    """Yield how many of *sizes* go in each group, filling each up to *limit*."""
    count = total = 0
    for size in sizes:
        if count and total + size > limit:
            yield count
            count = total = 0
        count, total = count + 1, total + size
    if count:
        yield count


def compute_group_lengths(sizes: Sequence[int], limit: int) -> tuple[int, ...]:
    """
    Group consecutive *sizes* into as few groups of at most *limit* as possible.

    Returns how many of them each group takes. Among the groupings with that
    many groups, one whose largest group is smallest: 81 photos make 41 and 40,
    not 80 and a lone one. A size over *limit* has a group of its own.
    """
    fewest = len(tuple(_fill(sizes, limit)))
    # The lower the limit, the more groups: find the lowest that adds none.
    lowest = 1 + bisect_left(
        range(1, limit + 1),
        -fewest,
        key=lambda n: -len(tuple(_fill(sizes, n))),
    )
    return tuple(_fill(sizes, lowest))


def compute_parts(
    counted: Sequence[TimedItem],
    others: Sequence[TimedItem],
    *,
    max_media: int,
    by_day: bool,
) -> tuple[tuple[TimedItem, ...], ...]:
    """
    Cut *counted* into parts of at most *max_media*, and let *others* follow.

    *by_day* cuts only between two days. Each part starts with its first
    counted item, or that item's day, and takes the others up to the next part.
    """
    ordered = sorted(counted, key=lambda t: (t.placed, t.item))
    units = (
        [tuple(group) for _, group in groupby(ordered, key=lambda t: t.placed.date())]
        if by_day
        else [(item,) for item in ordered]
    )
    ends = list(accumulate(compute_group_lengths([len(u) for u in units], max_media)))
    groups = [
        [item for unit in units[start:end] for item in unit]
        for start, end in pairwise([0, *ends])
    ]
    starts = [
        datetime.combine(g[0].placed, time.min) if by_day else g[0].placed
        for g in groups
    ]
    followed = [(bisect_right(starts[1:], o.placed), o) for o in others]
    return tuple(
        (*group, *(other for n, other in followed if n == number))
        for number, group in enumerate(groups)
    )


def _part_names(
    name: ParsedAlbumName,
    parts: Sequence[Sequence[TimedItem]],
) -> tuple[ParsedAlbumName, ...]:
    """Return each part's name: the next part number, or the days it holds."""
    if is_day_precision(name.date):
        first = int(name.part) if name.part is not None else 1
        return tuple(
            replace(name, part=f"{number:0{PART_DIGITS}d}")
            for number in range(first, first + len(parts))
        )
    return tuple(replace(name, date=_days_of(part)) for part in parts)


def _days_of(part: Sequence[TimedItem]) -> str:
    dated = [t for t in part if t.captured is not None]
    days: list[date] = [t.placed.date() for t in dated or part]
    return format_days(min(days), max(days))


type FilesByDir = tuple[tuple[str, tuple[str, ...]], ...]
"""Files by the album subdirectory that holds them."""


@dataclass(frozen=True)
class SplitPart:
    """
    One album of a split; the first is the split album, with its ID.

    *files* move to it from the split album (none for the first), and
    *media_ids* are the media IDs it ends up with, ``None`` when the split album
    has none yet. *counted* is how many of its media count towards the maximum,
    *media* how many it holds of each media source.
    """

    album_dir: Path
    album_id: AlbumId
    counted: int
    media: tuple[tuple[MediaSourceName, int], ...]
    files: FilesByDir
    media_ids: MediaMetadata | None
    to_rebuild: tuple[str, ...]


@dataclass(frozen=True)
class AlbumSplitPlan:
    """
    What a split does. *parts* is empty when there is nothing to cut.

    That is when the album is within the maximum, or when it has several days
    and all of its counted media were taken on one: *counted* tells which.
    *undated* and *out_of_range* are how many media of each source were placed
    without a usable capture time.
    """

    album_dir: Path
    album_id: AlbumId
    counted: int
    parts: tuple[SplitPart, ...] = ()
    undated: tuple[tuple[MediaSourceName, int], ...] = ()
    out_of_range: tuple[tuple[MediaSourceName, int], ...] = ()


def _scan_items(album_dir: Path, ms: MediaSource) -> list[tuple[MediaItem, Path]]:
    """Return the media items of *ms* with their original, sorted by key."""
    return sorted(
        (MediaItem(ms.name, key, is_video), directory / filename)
        for is_video, directory, extensions in (
            (False, album_dir / ms.orig_img_dir, ms.img_extensions),
            (True, album_dir / ms.orig_vid_dir, ms.vid_extensions),
        )
        for key, filename in dedup_media_dict(
            list_files(directory),
            extensions,
            ms.key_fn,
        ).items()
    )


def _count_by_source(
    items: Sequence[TimedItem],
) -> tuple[tuple[MediaSourceName, int], ...]:
    return tuple(sorted(Counter(t.item.media_source for t in items).items()))


def plan_album_split(
    album_dir: Path,
    *,
    gallery_dir: Path | None = None,
    max_media: int = DEFAULT_MAX_MEDIA,
    media_source: MediaSourceName | None = DEFAULT_MEDIA_SOURCE,
    read_timestamps: ReadTimestampsFn = read_exif_timestamps_by_file,
    new_id: Callable[[], AlbumId] = generate_album_id,
) -> AlbumSplitPlan:
    """
    Decide how to split *album_dir*, changing nothing.

    *gallery_dir* is the gallery holding it, if any, whose albums the new names
    are told apart from. *max_media* counts the media of *media_source*, whose
    times decide the cuts, or of every one when it is ``None``. The capture times
    are read from the originals, and only when the album is over the maximum.
    Raises :class:`RegroupError` when the
    album cannot be split.
    """
    album = load_named_album(album_dir)
    sources = discover_media_sources(album.path)
    names = [ms.name for ms in sources]
    if media_source is not None and media_source not in names:
        raise RegroupError(
            RegroupErrorKind.NO_SUCH_MEDIA_SOURCE,
            album.path,
            names=(media_source, *names),
        )

    scanned = {ms.name: _scan_items(album.path, ms) for ms in sources}
    counted_sources = {*names} if media_source is None else {media_source}
    total = sum(len(scanned[name]) for name in counted_sources)
    unsplit = AlbumSplitPlan(album.path, album.album_id, total)
    if total <= max_media:
        return unsplit

    days = None if is_day_precision(album.name.date) else _days_or_raise(album.name)
    timed = _read_items(scanned, days, read_timestamps)
    counted = [t for t in timed if t.item.media_source in counted_sources]
    if all(t.captured is None for t in counted):
        raise RegroupError(RegroupErrorKind.NO_CAPTURE_DATES, album.path)

    parts = compute_parts(
        counted,
        [t for t in timed if t.item.media_source not in counted_sources],
        max_media=max_media,
        by_day=days is not None,
    )
    if len(parts) == 1:
        return unsplit
    targets = _name_targets(album, parts, gallery_dir)
    ids = [album.album_id, *(new_id() for _ in targets[1:])]
    return replace(
        unsplit,
        parts=_plan_parts(
            album.path,
            sources,
            list(zip(targets, ids, parts, strict=True)),
            counted_sources,
        ),
        undated=_count_by_source([t for t in timed if t.captured is None]),
        out_of_range=_count_by_source(
            [t for t in timed if days is not None and _is_outside(t, days)],
        ),
    )


def _name_targets(
    album: NamedAlbum,
    parts: Sequence[Sequence[TimedItem]],
    gallery_dir: Path | None,
) -> list[Path]:
    """
    Return where each part goes, the first being *album* renamed.

    Raises :class:`RegroupError` when a name is invalid, taken, or collides with
    another album of its day.
    """
    names = _part_names(album.name, parts)
    if any(n.part is not None and int(n.part) > _MAX_PART for n in names):
        raise RegroupError(RegroupErrorKind.TOO_MANY_PARTS, album.path)
    targets = [sibling_album_dir(album.path, reconstruct_name(n)) for n in names]
    for target in targets:
        require_free_target(target, album.path)
    collisions = find_date_collisions(
        names,
        find_other_albums([album.path], gallery_dir),
    )
    if collisions:
        raise RegroupError(
            RegroupErrorKind.DATE_COLLISION,
            album.path,
            names=collisions,
        )
    return targets


def _days_or_raise(name: ParsedAlbumName) -> DateRange:
    days = date_range(name.date)
    if days is None:
        raise InvalidDateError(name.date)
    return days


def _is_outside(timed: TimedItem, days: DateRange) -> bool:
    return (
        timed.captured is not None and not days[0] <= timed.captured.date() <= days[1]
    )


def _read_items(
    scanned: dict[MediaSourceName, list[tuple[MediaItem, Path]]],
    days: DateRange | None,
    read_timestamps: ReadTimestampsFn,
) -> list[TimedItem]:
    """Return every item with its time, read in one go."""
    files = [path for items in scanned.values() for _, path in items]
    timestamps = dict(read_timestamps(files))
    return [
        timed
        for items in scanned.values()
        for timed in compute_placed_items(
            [(item, timestamps.get(path)) for item, path in items],
            days,
        )
    ]


type _Keys = dict[tuple[MediaSourceName, bool], frozenset[str]]
"""Media keys by media source name and kind (whether they are videos)."""


def _keys_of(part: Sequence[TimedItem]) -> _Keys:
    groups = {(t.item.media_source, t.item.is_video) for t in part}
    return {
        (source, is_video): frozenset(
            t.item.key
            for t in part
            if (t.item.media_source, t.item.is_video) == (source, is_video)
        )
        for source, is_video in sorted(groups)
    }


def _plan_parts(
    album_dir: Path,
    sources: Sequence[MediaSource],
    parts: Sequence[tuple[Path, AlbumId, Sequence[TimedItem]]],
    counted_sources: set[MediaSourceName],
) -> tuple[SplitPart, ...]:
    """Return the plan of each of *parts*: its directory, its ID and its media."""
    keys = [_keys_of(items) for _, _, items in parts]
    ids = _split_media_ids(load_media_metadata(album_dir), keys)
    by_name = {ms.name: ms for ms in sources}
    return tuple(
        SplitPart(
            album_dir=target,
            album_id=album_id,
            counted=sum(t.item.media_source in counted_sources for t in items),
            media=_count_by_source(items),
            files=()
            if target == parts[0][0]
            else _find_files(album_dir, by_name, part_keys),
            media_ids=media_ids,
            to_rebuild=tuple(
                subdir
                for source, is_video in part_keys
                for subdir in _derived_dirs(by_name[source], is_video=is_video)
                if needs_rebuild(album_dir, subdir)
            ),
        )
        for (target, album_id, items), part_keys, media_ids in zip(
            parts,
            keys,
            ids,
            strict=True,
        )
    )


def _find_files(
    album_dir: Path,
    sources: Mapping[MediaSourceName, MediaSource],
    keys: _Keys,
) -> FilesByDir:
    return tuple(
        found
        for (source, is_video), moved in keys.items()
        for found in find_variant_files(
            album_dir,
            sources[source],
            set(moved),
            is_video=is_video,
        )
    )


def _derived_dirs(ms: MediaSource, *, is_video: bool) -> tuple[str, ...]:
    return (ms.vid_dir,) if is_video else (ms.img_dir, ms.jpg_dir)


def _split_media_ids(
    album_ids: MediaMetadata | None,
    keys: Sequence[_Keys],
) -> tuple[MediaMetadata | None, ...]:
    """Return the media IDs of each part, whose *keys* are given."""
    if album_ids is None:
        return (None,) * len(keys)
    others = [
        compute_media_id_transfer(album_ids, MediaMetadata(), moved)[1]
        for moved in keys[1:]
    ]
    left = reduce(
        lambda ids, moved: compute_media_id_transfer(ids, MediaMetadata(), moved)[0],
        keys[1:],
        album_ids,
    )
    return (_without_empty_sources(left), *others)


def _without_empty_sources(ids: MediaMetadata) -> MediaMetadata:
    return MediaMetadata(
        media_sources={
            name: source
            for name, source in ids.media_sources.items()
            if source.images or source.videos
        },
    )


def carry_out_album_split(plan: AlbumSplitPlan, *, staging_root: Path) -> None:
    """
    Rename the album of *plan* to its first part, and move the rest to the others.

    *staging_root* is the directory whose staging area the new albums are made
    in: the gallery, or the album's parent outside any. A failure raises,
    leaving the command log to undo what was done.
    """
    if not plan.parts:
        return
    first, *others = plan.parts
    if first.album_dir != plan.album_dir:
        make_dirs(first.album_dir.parent)
        rename_path(plan.album_dir, first.album_dir)
    curated_files = read_curated_files(first.album_dir)
    for part in others:
        _create_album(part, curated_files, staging_root)
        for subdir, files in part.files:
            move_files(first.album_dir / subdir, part.album_dir / subdir, list(files))
    if first.media_ids is not None:
        save_media_metadata(first.album_dir, first.media_ids)
    remove_empty_dirs(first.album_dir, _emptied_dirs(first, others))


def _emptied_dirs(first: SplitPart, others: Sequence[SplitPart]) -> list[str]:
    """
    Return the directories to remove from the first part, if nothing is left.

    Those files left, and, for a media source with no media left there, all of
    its directories: an empty archive would still be a media source.
    """
    kept = {name for name, _ in first.media}
    gone = {name for part in others for name, _ in part.media} - kept
    return list(
        dict.fromkeys(
            [
                *(subdir for part in others for subdir, _ in part.files),
                *(
                    subdir
                    for ms in discover_media_sources(first.album_dir)
                    if ms.name in gone
                    for subdir in ms.all_subdirs
                ),
            ],
        ),
    )


def _create_album(
    part: SplitPart,
    curated_files: Mapping[Path, bytes],
    staging_root: Path,
) -> None:
    """
    Make the directory of *part*, with its metadata and no media yet.

    It gets the *curated_files* of the split album: what a person wrote about
    the whole holds for each part, until they narrow it.

    Made in the staging area and moved into place, so that undoing the command
    moves it away whole, with whatever a refresh has derived in it since.
    """
    staged = staging_dir(staging_root, StagingKind.SPLIT) / part.album_dir.name
    save_album_metadata(staged, AlbumMetadata(id=part.album_id))
    if part.media_ids is not None:
        save_media_metadata(staged, part.media_ids)
    write_curated_files(staged, curated_files)
    for subdir in part.to_rebuild:
        mark_for_rebuild(staged, subdir)
    make_dirs(part.album_dir.parent)
    rename_path(staged, part.album_dir)
    prune_staging_dir(staging_root, StagingKind.SPLIT)
