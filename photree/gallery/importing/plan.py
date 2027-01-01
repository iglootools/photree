"""
Plan a gallery import and run pre-import validation.

Shared by ``gallery import`` and ``gallery import-all``. Produces a per-album
plan (import new / reimport / skip) and collects all batch-level validation
errors so the caller can abort *before* any filesystem mutation.

Detection is hybrid (ID + name): an album is "already imported" when the
source carries an ID present in the gallery (the normal path — `album
import`/`album init` assign an ID that gallery import preserves), or — as a
fallback for an ID-less source — when its target directory already exists.
"""

import itertools
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum, auto
from pathlib import Path

from photree.album.batch.index import AlbumIndex
from photree.album.gps_links import parse_gps_links
from photree.album.naming import (
    ParsedAlbumName,
    check_album_naming,
    check_batch_date_collisions,
    find_lone_series,
    normalize_album_name,
    parse_album_name,
)
from photree.album.store.album_discovery import has_media_sources
from photree.album.store.curated import activities_path
from photree.album.store.metadata import load_album_metadata
from photree.album.store.protocol import AlbumMetadata
from photree.collection.events.joining import (
    EventToJoin,
    ExistingEvent,
    NestedElsewhere,
    plan_given_event,
    plan_series_events,
)
from photree.common.unicode import nfc
from photree.foundation.activity import Activity
from photree.foundation.ids import AlbumId
from photree.foundation.metadata_io import load_yaml_mapping, read_or_none
from photree.foundation.name_rules import NO_REPLACEMENTS, NameRules
from photree.foundation.naming import NamingIssue
from photree.gallery.importing.gps_intake import find_same_outing
from photree.gallery.importing.importer import compute_target_dir
from photree.gallery.importing.reimport_loss import (
    ImportedDifference,
    ReimportLoss,
    find_imported_difference,
    find_reimport_loss,
)


class ImportAction(StrEnum):
    """What to do with a source album during import."""

    NEW = auto()
    """Not in the gallery — copy it in normally."""

    REIMPORT = auto()
    """Already imported and ``--reimport`` given — replace its media."""

    SKIP = auto()
    """
    Already imported, no ``--reimport`` — leave it untouched.

    An error when the gallery copy differs from the source, unless the run was
    asked not to compare them.
    """


@dataclass(frozen=True)
class ImportAssignment:
    """What an import puts every new album in, or gives it."""

    event: tuple[str | Path, ...] = ()
    """
    An event and those around it, the outermost first.

    Each is a title, or the directory of an event of the gallery.
    """

    event_activities: tuple[Activity, ...] = ()
    """The activities to give the outermost event."""

    selections: tuple[Path, ...] = ()
    activities: tuple[Activity, ...] = ()


NO_ASSIGNMENT = ImportAssignment()


@dataclass(frozen=True)
class AlbumPlan:
    """What to do with one source album and where it ends up in the gallery."""

    source: Path
    action: ImportAction
    target: Path
    """
    ``<gallery>/albums/YYYY/<name>`` — the post-import location.

    The source's name, its accents composed, or its normalized name.
    """

    existing: Path | None = None
    """Current gallery directory; differs from *target* on a rename."""

    event: EventToJoin | None = None
    """The event a new album goes into: the one given, or the one of its series."""

    selections: tuple[Path, ...] = ()
    """The selections to list a new album in."""

    activities: tuple[Activity, ...] = ()
    """The activities to give a new album."""

    gps_links: tuple[str, ...] = ()
    """The GPS tracks a new album gets from those of its series on its day."""

    @property
    def renamed(self) -> bool:
        """Return whether the album is imported under another name than its source."""
        return nfc(self.source.name) != self.target.name


@dataclass(frozen=True)
class SourceDuplicate:
    """A set of source albums in the batch sharing the same ID."""

    album_id: AlbumId
    paths: tuple[Path, ...]


@dataclass(frozen=True)
class GalleryDuplicate:
    """
    A source album whose ID several gallery albums share.

    Which of *paths* the source would replace cannot be told, so it is not
    imported until the duplicates get distinct IDs.
    """

    source: Path
    album_id: AlbumId
    paths: tuple[Path, ...]


@dataclass(frozen=True)
class ClobberConflict:
    """
    A target name already taken by something other than the source's album.

    *existing_id* is the occupant's album ID, or ``None`` when the occupant
    has no ``album.yaml``: a directory that is not a gallery album at all.
    """

    source: Path
    existing: Path
    source_id: AlbumId
    existing_id: AlbumId | None


@dataclass(frozen=True)
class AlbumInEvent:
    """A new album to put in an event while *event* lists it already."""

    source: Path
    event: Path


@dataclass(frozen=True)
class GalleryImportPlan:
    """
    The planned outcome of importing a batch of albums into a gallery.

    *reimport_losses* are the files reimports would lose, which refuse the
    batch unless *force*. *imported_differences* are the albums to skip whose
    gallery copy is not what the source holds, which refuse it too.
    """

    plans: tuple[AlbumPlan, ...]
    naming_errors: tuple[tuple[Path, tuple[NamingIssue, ...]], ...] = ()
    structure_errors: tuple[Path, ...] = ()
    date_collisions: tuple[tuple[str, tuple[str, ...]], ...] = ()
    lone_series: tuple[str, ...] = ()
    """The new albums alone in their series: a warning, as others may follow."""
    source_duplicate_ids: tuple[SourceDuplicate, ...] = ()
    clobber_conflicts: tuple[ClobberConflict, ...] = ()
    gallery_duplicate_ids: tuple[GalleryDuplicate, ...] = ()
    reimport_losses: tuple[ReimportLoss, ...] = ()
    imported_differences: tuple[ImportedDifference, ...] = ()
    event_conflicts: tuple[AlbumInEvent | NestedElsewhere, ...] = ()
    force: bool = False

    @property
    def has_errors(self) -> bool:
        """Whether any batch-level validation failed, so nothing should be imported."""
        return bool(
            self.naming_errors
            or self.structure_errors
            or self.date_collisions
            or self.source_duplicate_ids
            or self.clobber_conflicts
            or self.gallery_duplicate_ids
            or self.refused_losses
            or self.imported_differences
            or self.event_conflicts,
        )

    @property
    def refused_losses(self) -> tuple[ReimportLoss, ...]:
        """Return the losses that refuse the batch: all of them, unless forced."""
        return () if self.force else self.reimport_losses

    @property
    def to_import(self) -> list[AlbumPlan]:
        """Plans that perform work (NEW or REIMPORT)."""
        return [
            p
            for p in self.plans
            if p.action in (ImportAction.NEW, ImportAction.REIMPORT)
        ]

    @property
    def skipped(self) -> list[AlbumPlan]:
        """Plans for already-imported albums left untouched."""
        return [p for p in self.plans if p.action is ImportAction.SKIP]


def _find_source_duplicate_ids(
    source_metas: list[tuple[Path, AlbumMetadata]],
) -> tuple[SourceDuplicate, ...]:
    sorted_sources = sorted(source_metas, key=lambda t: t[1].id)
    grouped = {
        aid: [p for p, _ in group]
        for aid, group in itertools.groupby(sorted_sources, key=lambda t: t[1].id)
    }
    return tuple(
        SourceDuplicate(album_id=aid, paths=tuple(paths))
        for aid, paths in grouped.items()
        if len(paths) > 1
    )


def _names_after_import(
    plans: list[AlbumPlan],
    index: AlbumIndex,
) -> list[tuple[str, ParsedAlbumName]]:
    """
    Return the album names the gallery will hold, for checks across albums.

    Reflects the final state: NEW/REIMPORT albums contribute their target
    name; existing gallery albums contribute their current name unless they
    are being replaced by a reimport (renamed to the target name).
    """
    replaced = {
        p.existing
        for p in plans
        if p.action is ImportAction.REIMPORT and p.existing is not None
    }
    final_names = [
        *(
            p.target.name
            for p in plans
            if p.action in (ImportAction.NEW, ImportAction.REIMPORT)
        ),
        *(gpath.name for gpath in index.id_to_path.values() if gpath not in replaced),
    ]
    return [
        (name, parsed)
        for name in final_names
        if (parsed := parse_album_name(name)) is not None
    ]


def _find_new_lone_series(
    plans: Sequence[AlbumPlan],
    final_names: Sequence[tuple[str, ParsedAlbumName]],
) -> tuple[str, ...]:
    """
    Return the names of the new albums alone in their series.

    One that joins an event of the gallery is not: that event may hold albums of
    the series whose name dropped it.
    """
    alone = set(find_lone_series(final_names))
    return tuple(
        plan.target.name
        for plan in plans
        if plan.action is ImportAction.NEW
        and plan.target.name in alone
        and (plan.event is None or plan.event.is_new)
    )


def _clobber_conflict(
    source: Path,
    meta: AlbumMetadata | None,
    target: Path,
    existing: Path | None,
) -> ClobberConflict | None:
    """
    Detect a target name occupied by something other than the source's album.

    Applies to both detection paths: an ID-less match on the target name, and
    an ID match whose source was renamed onto a name another album already
    holds (*existing* is then the album's current, different location).
    An occupant without an ``album.yaml`` conflicts too: it cannot be the
    source's copy, and a reimport would replace it, ID-less, with the source.
    An ID-less source cannot be told apart from the occupant, so it never
    conflicts.
    """
    if meta is None or target == existing or not target.exists():
        return None
    occupant = load_album_metadata(target)
    occupant_id = occupant.id if occupant is not None else None
    return (
        ClobberConflict(
            source=source,
            existing=target,
            source_id=meta.id,
            existing_id=occupant_id,
        )
        if occupant_id != meta.id
        else None
    )


def _plan_album_import(
    source: Path,
    name: str,
    meta: AlbumMetadata | None,
    index: AlbumIndex,
    gallery_dir: Path,
    *,
    reimport: bool,
) -> AlbumPlan | ClobberConflict:
    """Plan the import of one album under *name*, into a plan or clobber conflict."""
    target = compute_target_dir(gallery_dir, name)
    action = ImportAction.REIMPORT if reimport else ImportAction.SKIP
    by_id = index.id_to_path.get(meta.id) if meta is not None else None

    match (_clobber_conflict(source, meta, target, by_id), by_id, target.exists()):
        case (ClobberConflict() as conflict, _, _):
            return conflict
        case (None, Path() as existing, _):
            return AlbumPlan(source, action, target, existing=existing)
        case (None, None, False):
            return AlbumPlan(source, ImportAction.NEW, target)
        case _:
            return AlbumPlan(source, action, target, existing=target)


def _with_events(
    plans: Sequence[AlbumPlan],
    metas: Mapping[Path, AlbumMetadata | None],
    index: AlbumIndex,
    gallery_dir: Path,
    events: Sequence[ExistingEvent],
) -> list[AlbumPlan]:
    """
    Return *plans* with the event each new album goes into, by its series.

    An album an event lists already is left where it is: it is back after being
    deleted from the gallery.
    """
    listed = {album_id for event in events for album_id in event.albums}
    back = {
        meta.id: plan.target.name
        for plan in plans
        for meta in [metas[plan.source]]
        if plan.action is ImportAction.NEW and meta is not None and meta.id in listed
    }
    joined = plan_series_events(
        gallery_dir,
        {
            plan.target: parsed
            for plan in plans
            for meta in [metas[plan.source]]
            for parsed in [parse_album_name(plan.target.name)]
            if plan.action is ImportAction.NEW
            and parsed is not None
            and (meta is None or meta.id not in listed)
        },
        events,
        {**{i: path.name for i, path in index.id_to_path.items()}, **back},
    )
    return [replace(plan, event=joined.get(plan.target)) for plan in plans]


def _with_assignment(
    plans: Sequence[AlbumPlan],
    metas: Mapping[Path, AlbumMetadata | None],
    index: AlbumIndex,
    gallery_dir: Path,
    *,
    events: Sequence[ExistingEvent],
    assignment: ImportAssignment,
    name_rules: NameRules,
) -> tuple[list[AlbumPlan], list[AlbumInEvent | NestedElsewhere]]:
    """
    Return *plans* with what *assignment* gives each new album, and what bars it.

    Without an event given, the series of an album says which one it goes into.
    """
    given = [
        replace(
            plan,
            selections=assignment.selections,
            activities=assignment.activities,
        )
        if plan.action is ImportAction.NEW
        else plan
        for plan in plans
    ]
    new = [plan for plan in given if plan.action is ImportAction.NEW]
    if not assignment.event or not new:
        return _with_events(given, metas, index, gallery_dir, events), []
    holders = {album_id: event.path for event in events for album_id in event.albums}
    taken = [
        AlbumInEvent(plan.source, holders[meta.id])
        for plan in new
        for meta in [metas[plan.source]]
        if meta is not None and meta.id in holders
    ]
    event = plan_given_event(
        gallery_dir,
        assignment.event,
        [
            parsed.date
            for plan in new
            for parsed in [parse_album_name(plan.target.name)]
            if parsed is not None
        ],
        events,
        name_rules,
    )
    if isinstance(event, NestedElsewhere):
        return given, [*taken, event]
    event = event.with_activities(assignment.event_activities)
    return [replace(p, event=event) if p in new else p for p in given], [*taken]


def _with_gps_links(plan: AlbumPlan, index: AlbumIndex) -> AlbumPlan:
    """
    Return *plan* with the links that the other albums of its outing have.

    So the order in which they are imported does not matter. An album that has
    links of its own keeps to them.
    """
    if plan.action is not ImportAction.NEW or _load_gps_links(plan.source):
        return plan
    same_outing = find_same_outing(plan.target.name, index.id_to_path.values())
    links = dict.fromkeys(ln for a in same_outing for ln in _load_gps_links(a))
    return replace(plan, gps_links=tuple(links))


def _load_gps_links(album_dir: Path) -> tuple[str, ...]:
    raw = read_or_none(load_yaml_mapping, activities_path(album_dir))
    return parse_gps_links(raw or {})


def plan_imports(
    albums: list[Path],
    index: AlbumIndex,
    gallery_dir: Path,
    *,
    reimport: bool,
    force: bool = False,
    compare_imported: bool = True,
    name_rules: NameRules = NO_REPLACEMENTS,
    normalize_names: bool = False,
    events: Sequence[ExistingEvent] = (),
    assignment: ImportAssignment = NO_ASSIGNMENT,
) -> GalleryImportPlan:
    """
    Plan the import of *albums* and collect all pre-import validation errors.

    The returned :class:`GalleryImportPlan` carries a per-album plan plus
    any naming, structure, collision, duplicate-ID (in the batch or the
    gallery) or clobber errors, the albums to skip that differ from their
    gallery copy, and the files reimports would lose, which are errors unless
    *force*. Without *compare_imported*, the albums to skip are not read, so
    none is an error. Names are checked against the gallery's *name_rules*;
    with *normalize_names*, each album is planned, and checked, under its
    normalized name. A new album with a series is planned into the one of the
    gallery's *events* it names, or a new one, unless *assignment* gives the
    event. An event that cannot be joined is an error. The caller must abort
    (import nothing) when ``has_errors`` is true.
    """
    metas = {a: load_album_metadata(a) for a in albums}

    # Composed accents either way: whatever photree names, it names one way.
    names = {
        a: normalize_album_name(a.name, name_rules) if normalize_names else nfc(a.name)
        for a in albums
    }
    naming_errors = tuple(
        (a, issues)
        for a in albums
        if (issues := check_album_naming(names[a], name_rules))
    )
    bad_named = {a for a, _ in naming_errors}

    structure_errors = tuple(a for a in albums if not has_media_sources(a))

    source_duplicate_ids = _find_source_duplicate_ids(
        [(a, meta) for a, meta in metas.items() if meta is not None],
    )

    # Albums with an unparseable name have no target and cannot be classified.
    classified = [
        _plan_album_import(
            a,
            names[a],
            metas[a],
            index,
            gallery_dir,
            reimport=reimport,
        )
        for a in albums
        if a not in bad_named
    ]
    plans, event_conflicts = _with_assignment(
        [c for c in classified if isinstance(c, AlbumPlan)],
        metas,
        index,
        gallery_dir,
        events=events,
        assignment=assignment,
        name_rules=name_rules,
    )
    clobber_conflicts = [c for c in classified if isinstance(c, ClobberConflict)]

    final_names = _names_after_import(plans, index)

    return GalleryImportPlan(
        plans=tuple(_with_gps_links(plan, index) for plan in plans),
        naming_errors=naming_errors,
        structure_errors=structure_errors,
        date_collisions=check_batch_date_collisions(final_names).date_collisions,
        lone_series=_find_new_lone_series(plans, final_names),
        source_duplicate_ids=source_duplicate_ids,
        clobber_conflicts=tuple(clobber_conflicts),
        gallery_duplicate_ids=tuple(
            GalleryDuplicate(a, meta.id, index.duplicates[meta.id])
            for a, meta in metas.items()
            if meta is not None and meta.id in index.duplicates
        ),
        reimport_losses=tuple(
            loss
            for p in plans
            if p.action is ImportAction.REIMPORT
            and p.existing is not None
            and (loss := find_reimport_loss(p.source, p.existing)) is not None
        ),
        imported_differences=tuple(
            difference
            for p in plans
            if compare_imported
            and p.action is ImportAction.SKIP
            and p.existing is not None
            and (difference := find_imported_difference(p.source, p.existing))
            is not None
        ),
        event_conflicts=tuple(event_conflicts),
        force=force,
    )
