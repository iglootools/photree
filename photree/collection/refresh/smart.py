"""Materialize date-range smart collection members (refresh phase 4)."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from functools import reduce
from pathlib import Path

from photree.collection.membership import closes_cycle
from photree.collection.naming import parse_collection_name
from photree.collection.refresh.result import CollectionRefreshError, filesystem_error
from photree.collection.refresh.scan import AlbumInfo, ExistingCollection
from photree.collection.store.metadata import save_collection_metadata
from photree.collection.store.protocol import (
    CollectionMembers,
    CollectionMetadata,
    CollectionStrategy,
    MemberId,
)
from photree.common.batch import run_until_failure
from photree.dates import DateRange, date_range, range_contains
from photree.foundation.ids import AlbumId, CollectionId


@dataclass(frozen=True)
class SmartChanges:
    """The smart collections whose members were updated, and a write that failed."""

    updated: tuple[str, ...] = ()
    errors: tuple[CollectionRefreshError, ...] = ()


@dataclass(frozen=True)
class _DatedMember[I: MemberId]:
    member_id: I
    start: date
    end: date
    private: bool
    # Whether this member is itself a date-derived smart collection, which
    # includes back any dated collection its range contains.
    date_derived: bool = False


def _collection_range(col: ExistingCollection) -> DateRange | None:
    parsed = parse_collection_name(col.name)
    return date_range(parsed.date) if parsed.date is not None else None


def _is_date_derived(col: ExistingCollection) -> bool:
    """Whether *col*'s members are materialized from its date range."""
    return (
        col.metadata.members == CollectionMembers.SMART
        and col.metadata.strategy != CollectionStrategy.ALBUM_SERIES
        and _collection_range(col) is not None
    )


def _smart_metadata(
    col: ExistingCollection,
    albums: tuple[_DatedMember[AlbumId], ...],
    collections: tuple[_DatedMember[CollectionId], ...],
) -> CollectionMetadata | None:
    """
    Return the members a date-range smart collection should have, or ``None``.

    ``None`` for collections whose members are not date-derived: manual ones,
    album-series ones (owned by the implicit refresh), and undated ones.
    Private smart collections only include private members; non-private ones
    exclude private members.

    A date-derived smart collection with the same range is left out: it
    would include this collection back, and the two would contain each
    other, a cycle the browsable tree cannot render. The collections listed
    here are candidates: :func:`_leave_out_cycles` drops those that close a
    cycle through other collections.
    """
    col_range = _collection_range(col)
    if not _is_date_derived(col) or col_range is None:
        return None
    private = parse_collection_name(col.name).private

    def contained[I: MemberId](
        members: tuple[_DatedMember[I], ...],
        rng: DateRange,
    ) -> list[I]:
        return sorted(
            m.member_id
            for m in members
            if m.member_id != col.metadata.id
            and m.private == private
            and range_contains(rng, (m.start, m.end))
            and not (m.date_derived and (m.start, m.end) == rng)
        )

    return CollectionMetadata(
        id=col.metadata.id,
        members=col.metadata.members,
        lifecycle=col.metadata.lifecycle,
        strategy=col.metadata.strategy,
        albums=contained(albums, col_range),
        collections=contained(collections, col_range),
        images=[],
        videos=[],
    )


def _outer_first(
    rng: DateRange,
    col: ExistingCollection,
) -> tuple[int, date, CollectionId]:
    """
    Sort key putting wider date ranges first, ties broken by start then ID.

    Strict containment of inclusive ranges means a strictly longer span, so a
    smart collection always comes before the smart collections it may contain.
    """
    start, end = rng
    return (-(end - start).days, start, col.metadata.id)


def _leave_out_cycles(
    candidates: Mapping[Path, CollectionMetadata],
    all_collections: tuple[ExistingCollection, ...],
) -> dict[Path, CollectionMetadata]:
    """
    Leave out of each smart collection every candidate that contains it back.

    *candidates* maps each date-derived smart collection's directory to the
    members its date range selects. A candidate collection is left out when
    it already contains the smart collection, directly or through its
    sub-collections, in the member lists as they are once this phase is
    done. Only the lists this phase computes can be cut: the manual and
    implicit ones are the user's or the series'.

    The smart collections are settled one at a time, widest range first,
    each against the fixed lists and the lists settled before it. A cut is
    then exactly a candidate that contains the collection in the final
    lists, and the final graph has no cycle this phase could have broken.
    Which of two mutually exclusive inclusions wins depends on the order, so
    the order is fixed by date range and ID, never by scan order: a smart
    collection keeps the narrower smart collections it contains, and the
    collection pointing back up (a manual "2024 - Faves" listing "2024 -
    Year") is the one left out.
    """
    fixed: dict[CollectionId, Sequence[CollectionId]] = {
        col.metadata.id: col.metadata.collections
        for col in all_collections
        if col.path not in candidates
    }

    def settle(
        graph: Mapping[CollectionId, Sequence[CollectionId]],
        col: ExistingCollection,
    ) -> dict[CollectionId, Sequence[CollectionId]]:
        cid = col.metadata.id
        return {
            **graph,
            cid: [
                member
                for member in candidates[col.path].collections
                if not closes_cycle(cid, member, graph)
            ],
        }

    ordered = sorted(
        (
            (rng, col)
            for col in all_collections
            if col.path in candidates
            for rng in [_collection_range(col)]
            if rng is not None
        ),
        key=lambda ranged: _outer_first(*ranged),
    )
    settled = reduce(settle, (col for _, col in ordered), fixed)
    return {
        col.path: candidates[col.path].model_copy(
            update={"collections": list(settled[col.metadata.id])},
        )
        for _, col in ordered
    }


@dataclass(frozen=True)
class SmartPlan:
    """The smart collections whose members change, with their new metadata."""

    changed: tuple[tuple[ExistingCollection, CollectionMetadata], ...] = ()

    def result(self) -> SmartChanges:
        """Return the changes carrying out the plan makes."""
        return SmartChanges(updated=tuple(col.name for col, _ in self.changed))


def plan_smart_collections(
    albums: tuple[AlbumInfo, ...],
    all_collections: tuple[ExistingCollection, ...],
) -> SmartPlan:
    """
    Plan the members of smart collections by date range, saving nothing.

    A collection that would close a membership cycle is left out (see
    :func:`_leave_out_cycles`).
    """
    dated_albums = tuple(
        _DatedMember(album.album_id, *rng, album.parsed.private)
        for album in albums
        for rng in [date_range(album.parsed.date)]
        if rng is not None
    )
    dated_collections = tuple(
        _DatedMember(
            col.metadata.id,
            *rng,
            private=parse_collection_name(col.name).private,
            date_derived=_is_date_derived(col),
        )
        for col in all_collections
        for rng in [_collection_range(col)]
        if rng is not None
    )
    materialized = _leave_out_cycles(
        {
            col.path: new_meta
            for col in all_collections
            for new_meta in [_smart_metadata(col, dated_albums, dated_collections)]
            if new_meta is not None
        },
        all_collections,
    )
    return SmartPlan(
        changed=tuple(
            (col, materialized[col.path])
            for col in all_collections
            if col.path in materialized and materialized[col.path] != col.metadata
        ),
    )


def carry_out_smart_collections(plan: SmartPlan) -> SmartChanges:
    """
    Save each changed collection of *plan*, stopping at the first save that fails.

    Returns the names of the updated collections; the collections saved
    before a failed save are still returned.
    """
    done, exc = run_until_failure(_save, plan.changed)
    return SmartChanges(
        updated=tuple(col.name for col, _ in plan.changed[:done]),
        errors=(filesystem_error(exc),) if exc is not None else (),
    )


def _save(change: tuple[ExistingCollection, CollectionMetadata]) -> None:
    col, metadata = change
    save_collection_metadata(col.path, metadata)
