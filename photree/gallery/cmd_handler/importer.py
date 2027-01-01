"""Run planned gallery imports, one album or a batch, sharing exiftool across albums."""

import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from photree.album.derived.faces.detect import FaceAnalyzerFactory
from photree.album.gps_links import add_gps_links
from photree.album.refresh import RefreshFn, refresh_album_derived_data
from photree.album.store.curated import add_activities
from photree.album.store.metadata import load_album_metadata
from photree.collection.events.joining import join_event, list_member
from photree.collection.store.metadata import load_collection_metadata
from photree.collection.store.protocol import MemberType
from photree.common.exif import ExifTagReader, exiftool_session
from photree.common.journal import item_done, undone_on_failure
from photree.common.sysdeps import WhichFn
from photree.foundation.linking import LinkMode
from photree.gallery.importing.importer import (
    STAGE_COPY,
    STAGE_ID,
    STAGE_REFRESH_DERIVED,
    AlbumImportResult,
    AlbumImportSteps,
    FaceFailures,
    ImportPipeline,
    JpegFailures,
    carry_out_album_import,
    plan_album_import,
    planned_import_result,
)
from photree.gallery.importing.plan import AlbumPlan, ImportAction


class UnexecutablePlanError(ValueError):
    """A plan whose action cannot be executed reached the executor."""

    def __init__(self, action: ImportAction, existing: Path | None) -> None:
        """Build the error from the plan's action and its existing directory."""
        self.action = action
        self.existing = existing
        super().__init__(f"cannot execute a {action} plan (existing dir: {existing})")


def _execute_plan(
    plan: AlbumPlan,
    gallery_dir: Path,
    link_mode: LinkMode,
    *,
    dry_run: bool,
    exiftool: ExifTagReader | None = None,
    analyzer_factory: FaceAnalyzerFactory | None = None,
    max_workers: int | None = None,
    on_stage_start: Callable[[str], None] | None = None,
    on_stage_end: Callable[[str], None] | None = None,
    refresh: RefreshFn = refresh_album_derived_data,
) -> AlbumImportResult:
    """
    Decide the steps of a single plan, then carry them out, unless *dry_run*.

    An imported album then gets the activities of its plan, and is listed in its
    event and selections.

    A dry run reports each stage through the callbacks, as the real run does,
    and returns what the steps lead to.
    """
    pipeline = ImportPipeline(
        link_mode=link_mode,
        max_workers=max_workers,
        exiftool=exiftool,
        analyzer_factory=analyzer_factory,
        refresh=refresh,
        on_stage_start=on_stage_start,
        on_stage_end=on_stage_end,
    )
    steps = _plan_steps(plan, gallery_dir)
    if dry_run:
        for stage in (STAGE_COPY, STAGE_ID, STAGE_REFRESH_DERIVED):
            with pipeline.stage(stage):
                pass
        return planned_import_result(steps)
    result = carry_out_album_import(steps, gallery_dir, pipeline)
    # As part of importing the album: what undoes one undoes the other.
    _assign(plan, result.target_dir)
    return result


def _assign(plan: AlbumPlan, album_dir: Path) -> None:
    """Give an imported album what its plan says, and list it where it says."""
    if plan.activities:
        add_activities(album_dir, plan.activities)
    if plan.gps_links:
        add_gps_links(album_dir, plan.gps_links)
    album = load_album_metadata(album_dir)
    if album is None:
        return
    if plan.event is not None:
        join_event(plan.event, album.id)
    for selection_dir in plan.selections:
        selection = load_collection_metadata(selection_dir)
        if selection is not None:
            list_member(selection_dir, selection, MemberType.ALBUM, album.id)


def _plan_steps(plan: AlbumPlan, gallery_dir: Path) -> AlbumImportSteps:
    """Decide the import or reimport steps of *plan*."""
    match plan.action, plan.existing:
        case ImportAction.REIMPORT, Path() as existing:
            return plan_album_import(
                source_dir=plan.source,
                gallery_dir=gallery_dir,
                album_name=plan.target.name,
                existing_dir=existing,
            )
        case ImportAction.NEW, _:
            return plan_album_import(
                source_dir=plan.source,
                gallery_dir=gallery_dir,
                album_name=plan.target.name,
            )
        case action, existing:
            # SKIP plans are filtered out by the caller, and the planner
            # always attaches the existing dir to a REIMPORT plan.
            raise UnexecutablePlanError(action, existing)


def run_single_import(
    plan: AlbumPlan,
    gallery_dir: Path,
    link_mode: LinkMode,
    *,
    dry_run: bool,
    analyzer_factory: FaceAnalyzerFactory | None,
    on_stage_start: Callable[[str], None] | None = None,
    on_stage_end: Callable[[str], None] | None = None,
    max_workers: int | None = None,
    which: WhichFn = shutil.which,
    refresh: RefreshFn = refresh_album_derived_data,
) -> AlbumImportResult:
    """
    Execute a single album import/reimport with optional stage callbacks.

    Creates a shared exiftool. The refresh detects faces with
    *analyzer_factory*, called only if a source has images to detect, and
    skips face detection when it is ``None`` (the gallery's
    ``faces-enabled: false``). *refresh* builds the album's derived data.
    Raises :class:`ValueError` or :class:`OSError` on import errors.
    """
    with exiftool_session(which=which) as exiftool:
        return _execute_plan(
            plan,
            gallery_dir,
            link_mode,
            dry_run=dry_run,
            exiftool=exiftool,
            analyzer_factory=analyzer_factory,
            max_workers=max_workers,
            on_stage_start=on_stage_start,
            on_stage_end=on_stage_end,
            refresh=refresh,
        )


@dataclass(frozen=True)
class AlbumImportFailure:
    """
    Why one album of a batch did not import cleanly.

    Either *error* is set (the import raised, nothing was placed in the
    gallery) or *jpeg_failures* / *face_failures* are non-empty (the album
    imported, but some JPEGs are missing or some images are missing from face
    clustering).
    """

    source: Path
    error: ValueError | OSError | None = None
    jpeg_failures: JpegFailures = ()
    face_failures: FaceFailures = ()


@dataclass(frozen=True)
class AlbumImportOutcome:
    """
    How one album of a batch went.

    *failure* is ``None`` when it imported cleanly.
    """

    source: Path
    failure: AlbumImportFailure | None = None


@dataclass(frozen=True)
class BatchImportResult:
    """The outcome of a batch import: the sources imported cleanly and the failures."""

    imported: tuple[Path, ...] = ()
    failures: tuple[AlbumImportFailure, ...] = ()

    @property
    def placed(self) -> tuple[Path, ...]:
        """
        Return the sources now in the gallery: imported, cleanly or not.

        An album whose JPEGs or face detection partly failed is a failure, but
        it was placed; only one whose import raised was not.
        """
        return (
            *self.imported,
            *(f.source for f in self.failures if f.error is None),
        )


def _import_one(
    plan: AlbumPlan,
    gallery_dir: Path,
    link_mode: LinkMode,
    *,
    dry_run: bool,
    exiftool: ExifTagReader | None,
    analyzer_factory: FaceAnalyzerFactory | None,
    max_workers: int | None,
    refresh: RefreshFn,
) -> AlbumImportOutcome:
    """Import one album, returning how it went."""
    try:
        with undone_on_failure():
            result = _execute_plan(
                plan,
                gallery_dir,
                link_mode,
                dry_run=dry_run,
                exiftool=exiftool,
                analyzer_factory=analyzer_factory,
                max_workers=max_workers,
                refresh=refresh,
            )
        item_done(str(plan.target))
    except (ValueError, OSError) as exc:
        return AlbumImportOutcome(
            plan.source,
            failure=AlbumImportFailure(source=plan.source, error=exc),
        )
    return AlbumImportOutcome(
        plan.source,
        failure=import_failure_of(plan.source, result),
    )


def import_failure_of(
    source: Path,
    result: AlbumImportResult,
) -> AlbumImportFailure | None:
    """
    Return the failure of an album that imported, ``None`` when it is complete.

    An album whose JPEGs or face detection partly failed is in the gallery,
    but reported as failed so the batch does not exit 0 on a partial result.
    """
    return (
        None
        if result.complete
        else AlbumImportFailure(
            source=source,
            jpeg_failures=result.jpeg_failures,
            face_failures=result.face_failures,
        )
    )


def run_batch_import(
    plans: list[AlbumPlan],
    gallery_dir: Path,
    link_mode: LinkMode,
    *,
    dry_run: bool,
    analyzer_factory: FaceAnalyzerFactory | None,
    on_start: Callable[[str], None] | None = None,
    on_end: Callable[[str, AlbumImportOutcome], None] | None = None,
    max_workers: int | None = None,
    which: WhichFn = shutil.which,
    refresh: RefreshFn = refresh_album_derived_data,
) -> BatchImportResult:
    """
    Import/reimport multiple albums into a gallery.

    A shared exiftool and *analyzer_factory* are reused across albums: pass a
    memoized factory, and the model loads once, on the first album with images
    to detect; ``None`` skips face detection (the gallery's
    ``faces-enabled: false``). Calls ``on_start(name)`` before and
    ``on_end(name, outcome)`` after each album. A single album's failure is
    reported and the batch continues.
    """
    with exiftool_session(which=which) as exiftool:
        outcomes = [
            _notified(
                plan.source.name,
                lambda plan=plan: _import_one(
                    plan,
                    gallery_dir,
                    link_mode,
                    dry_run=dry_run,
                    exiftool=exiftool,
                    analyzer_factory=analyzer_factory,
                    max_workers=max_workers,
                    refresh=refresh,
                ),
                on_start=on_start,
                on_end=on_end,
            )
            for plan in plans
        ]
    return BatchImportResult(
        imported=tuple(o.source for o in outcomes if o.failure is None),
        failures=tuple(o.failure for o in outcomes if o.failure is not None),
    )


def _notified(
    name: str,
    action: Callable[[], AlbumImportOutcome],
    *,
    on_start: Callable[[str], None] | None,
    on_end: Callable[[str, AlbumImportOutcome], None] | None,
) -> AlbumImportOutcome:
    """Run *action* between the start and end notifications for *name*."""
    if on_start is not None:
        on_start(name)
    outcome = action()
    if on_end is not None:
        on_end(name, outcome)
    return outcome
