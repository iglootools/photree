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
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from photree.album.naming import (
    NamingIssue,
    check_album_naming,
    check_batch_date_collisions,
    parse_album_name,
)
from photree.album.store.album_discovery import has_media_sources
from photree.album.store.hidden_names import backed_up_album_dir, find_reimport_backups
from photree.album.store.metadata import load_album_metadata
from photree.album.store.partial_import import find_partial_import
from photree.album.store.protocol import AlbumMetadata
from photree.albums.index import AlbumIndex
from photree.gallery.importer import compute_target_dir
from photree.gallery.reimport_loss import ReimportLoss, find_reimport_loss


class ImportAction(StrEnum):
    """What to do with a source album during import."""

    NEW = "new"
    """Not in the gallery — copy it in normally."""

    REIMPORT = "reimport"
    """Already imported and ``--reimport`` given — replace its media."""

    SKIP = "skip"
    """Already imported, no ``--reimport`` — leave it untouched."""


@dataclass(frozen=True)
class AlbumPlan:
    """What to do with one source album and where it ends up in the gallery."""

    source: Path
    action: ImportAction
    target: Path
    """``<gallery>/albums/YYYY/<source-name>`` — the post-import location."""

    existing: Path | None = None
    """Current gallery directory; differs from *target* on a rename."""


@dataclass(frozen=True)
class SourceDuplicate:
    """A set of source albums in the batch sharing the same ID."""

    album_id: str
    paths: tuple[Path, ...]


@dataclass(frozen=True)
class GalleryDuplicate:
    """
    A source album whose ID several gallery albums share.

    Which of *paths* the source would replace cannot be told, so it is not
    imported until the duplicates get distinct IDs.
    """

    source: Path
    album_id: str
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
    source_id: str
    existing_id: str | None


@dataclass(frozen=True)
class InterruptedReimport:
    """
    A gallery album a reimport moved aside and did not remove.

    *live* is the gallery album holding the same ID: the reimport finished
    and *backup* is a stale copy. ``None`` means the album exists only as
    *backup*, hidden from the gallery, and belongs back at *album_dir*.
    """

    backup: Path
    album_dir: Path
    live: Path | None


@dataclass(frozen=True)
class GalleryImportPlan:
    """
    The planned outcome of importing a batch of albums into a gallery.

    *reimport_losses* are the files reimports would lose, which refuse the
    batch unless *force*.
    """

    plans: tuple[AlbumPlan, ...]
    naming_errors: tuple[tuple[Path, tuple[NamingIssue, ...]], ...] = ()
    structure_errors: tuple[Path, ...] = ()
    partial_imports: tuple[Path, ...] = ()
    date_collisions: tuple[tuple[str, tuple[str, ...]], ...] = ()
    source_duplicate_ids: tuple[SourceDuplicate, ...] = ()
    clobber_conflicts: tuple[ClobberConflict, ...] = ()
    gallery_duplicate_ids: tuple[GalleryDuplicate, ...] = ()
    interrupted_reimports: tuple[InterruptedReimport, ...] = ()
    reimport_losses: tuple[ReimportLoss, ...] = ()
    force: bool = False

    @property
    def has_errors(self) -> bool:
        """Whether any batch-level validation failed, so nothing should be imported."""
        return bool(
            self.naming_errors
            or self.structure_errors
            or self.partial_imports
            or self.date_collisions
            or self.source_duplicate_ids
            or self.clobber_conflicts
            or self.gallery_duplicate_ids
            or self.interrupted_reimports
            or self.refused_losses,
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


def _detect_collisions(
    plans: list[AlbumPlan],
    index: AlbumIndex,
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """
    Detect date collisions over the gallery's *post-import* album names.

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
    inputs = [
        (name, parsed)
        for name in final_names
        if (parsed := parse_album_name(name)) is not None
    ]
    return check_batch_date_collisions(inputs).date_collisions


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


def _find_interrupted_reimports(
    gallery_dir: Path,
    index: AlbumIndex,
) -> tuple[InterruptedReimport, ...]:
    """
    Find the albums an interrupted reimport left moved aside.

    Importing on top of one would not see the hidden album: its source would be
    imported as new, with fresh media IDs that orphan every collection
    referring to the album's media.
    """
    return tuple(
        InterruptedReimport(
            backup=backup,
            album_dir=backed_up_album_dir(gallery_dir, backup),
            live=index.id_to_path.get(meta.id) if meta is not None else None,
        )
        for backup in find_reimport_backups(gallery_dir)
        for meta in [load_album_metadata(backup)]
    )


def _plan_album_import(
    source: Path,
    meta: AlbumMetadata | None,
    index: AlbumIndex,
    gallery_dir: Path,
    *,
    reimport: bool,
) -> AlbumPlan | ClobberConflict:
    """Plan the import of one validly-named album into a plan or clobber conflict."""
    target = compute_target_dir(gallery_dir, source.name)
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


def plan_imports(
    albums: list[Path],
    index: AlbumIndex,
    gallery_dir: Path,
    *,
    reimport: bool,
    force: bool = False,
) -> GalleryImportPlan:
    """
    Plan the import of *albums* and collect all pre-import validation errors.

    The returned :class:`GalleryImportPlan` carries a per-album plan plus
    any naming, structure, unfinished album import, collision, duplicate-ID
    (in the batch or the gallery), clobber or interrupted-reimport errors, and
    the files reimports would lose, which are errors unless *force*. The caller
    must abort (import nothing) when ``has_errors`` is true.
    """
    metas = {a: load_album_metadata(a) for a in albums}

    naming_errors = tuple(
        (a, issues) for a in albums if (issues := check_album_naming(a.name))
    )
    bad_named = {a for a, _ in naming_errors}

    structure_errors = tuple(a for a in albums if not has_media_sources(a))

    source_duplicate_ids = _find_source_duplicate_ids(
        [(a, meta) for a, meta in metas.items() if meta is not None],
    )

    # Albums with an unparseable name have no target and cannot be classified.
    classified = [
        _plan_album_import(a, metas[a], index, gallery_dir, reimport=reimport)
        for a in albums
        if a not in bad_named
    ]
    plans = [c for c in classified if isinstance(c, AlbumPlan)]
    clobber_conflicts = [c for c in classified if isinstance(c, ClobberConflict)]

    date_collisions = _detect_collisions(plans, index)

    return GalleryImportPlan(
        plans=tuple(plans),
        naming_errors=naming_errors,
        structure_errors=structure_errors,
        partial_imports=tuple(a for a in albums if find_partial_import(a)),
        date_collisions=date_collisions,
        source_duplicate_ids=source_duplicate_ids,
        clobber_conflicts=tuple(clobber_conflicts),
        gallery_duplicate_ids=tuple(
            GalleryDuplicate(a, meta.id, index.duplicates[meta.id])
            for a, meta in metas.items()
            if meta is not None and meta.id in index.duplicates
        ),
        interrupted_reimports=_find_interrupted_reimports(gallery_dir, index),
        reimport_losses=tuple(
            loss
            for p in plans
            if p.action is ImportAction.REIMPORT
            and p.existing is not None
            and (loss := find_reimport_loss(p.source, p.existing)) is not None
        ),
        force=force,
    )
