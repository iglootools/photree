"""Import many albums at once, after validating them all."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum, auto
from pathlib import Path

from photree.album.derived.faces.detect import FaceAnalyzerFactory
from photree.album.derived.faces.failures import FaceFailure
from photree.album.derived.jpeg import (
    ConvertFile,
    JpegConversionFailure,
    convert_single_file,
)
from photree.album.importer import album_import
from photree.album.importer.album_import import (
    AlbumImportResult,
    TaskIssue,
    task_has_content,
    validate_album_import,
)
from photree.album.importer.archive_copy import clear_interrupted_import
from photree.album.importer.naming_gate import ImportNamingCheck, check_import_naming
from photree.album.importer.selection import SelectionCsvError
from photree.album.importer.tasks import (
    ImportTask,
    discover_import_tasks,
    has_import_tasks,
)
from photree.album.store.album_discovery import AlbumSelectionError, is_album
from photree.album.store.media_source import MediaSourceName
from photree.common.exif import ExifTagReader
from photree.common.fs import list_files, matching_subdirectories
from photree.common.journal import item_done, undone_on_failure
from photree.foundation.layout import PHOTREE_DIR
from photree.foundation.linking import LinkMode
from photree.foundation.name_rules import NO_REPLACEMENTS, NameRules


class ImportSkipKind(StrEnum):
    """Why a batch import leaves an album alone."""

    NO_STAGING = auto()
    """No ``to-import-*`` entry at all: nothing was staged."""
    EMPTY_STAGING = auto()
    """``to-import-*`` entries that hold nothing: most likely a user mistake."""


@dataclass(frozen=True)
class ImportSkip:
    """
    An album the batch does not attempt, and why.

    *empty_tasks* are the staging entries that hold nothing, for
    :attr:`ImportSkipKind.EMPTY_STAGING`.
    """

    kind: ImportSkipKind
    empty_tasks: tuple[ImportTask, ...] = ()


type OnSkipped = Callable[[str, ImportSkip], None]
"""Called with an album's name for each album the batch does not attempt."""


@dataclass(frozen=True)
class AlbumScan:
    """Albums sorted by what they have to import; see :func:`categorize_albums`."""

    no_selection: tuple[Path, ...] = ()
    empty_selection: tuple[Path, ...] = ()
    to_import: tuple[Path, ...] = ()

    @property
    def total(self) -> int:
        """Return how many albums were scanned."""
        return len(self.no_selection) + len(self.empty_selection) + len(self.to_import)


@dataclass(frozen=True)
class AlbumValidation:
    """The import-task errors found in one album of a batch."""

    album_dir: Path
    errors: tuple[TaskIssue, ...] = ()

    @property
    def success(self) -> bool:
        """Return whether the album has no import-task error."""
        return len(self.errors) == 0


class ImportFailureStage(StrEnum):
    """
    What went wrong — and therefore what a retry has to run.

    ``IMPORT`` means the import itself did not complete (staging may still
    be in place, so re-running the import is the retry). The other stages
    are partial failures of an import that *did* complete: its staging was
    consumed, so re-running the import would find nothing to do.
    """

    IMPORT = auto()
    JPEG = auto()
    FACES = auto()
    UNPROCESSED_SELECTION = auto()


@dataclass(frozen=True)
class AlbumFailure:
    """
    An album whose import was attempted and failed, and what failed.

    *error* is what stopped the import itself. Otherwise the import completed,
    and *unprocessed* (selection entries left behind), *jpeg_failures* and
    *face_failures* hold what failed after it. The CLI words them
    (:func:`photree.album.batch.output.importer.failure_reason`), and suggests the
    command that retries each of the :attr:`stages`.
    """

    album_dir: Path
    error: OSError | ValueError | None = None
    unprocessed: tuple[str, ...] = ()
    jpeg_failures: tuple[tuple[MediaSourceName, JpegConversionFailure], ...] = ()
    face_failures: tuple[tuple[MediaSourceName, FaceFailure], ...] = ()

    @property
    def stages(self) -> frozenset[ImportFailureStage]:
        """
        Return the stages that failed, and so what a retry has to run.

        :attr:`ImportFailureStage.IMPORT` when the import itself failed.
        """
        partial = frozenset(
            stage
            for stage, failed in (
                (ImportFailureStage.UNPROCESSED_SELECTION, self.unprocessed),
                (ImportFailureStage.JPEG, self.jpeg_failures),
                (ImportFailureStage.FACES, self.face_failures),
            )
            if failed
        )
        return partial or frozenset({ImportFailureStage.IMPORT})


@dataclass(frozen=True)
class BatchResult:
    """
    The outcome of a batch import.

    When the light check (*naming_check*) or the task validation
    (*validation_failures*) refused the batch, nothing was imported and
    *failed* is empty: see :attr:`refused`.
    """

    imported: int = 0
    failed: tuple[AlbumFailure, ...] = ()
    validation_failures: tuple[AlbumValidation, ...] = ()
    naming_check: ImportNamingCheck = field(default_factory=ImportNamingCheck)
    scan: AlbumScan = AlbumScan()

    @property
    def refused(self) -> bool:
        """Return whether the light check or the task validation refused the batch."""
        return bool(self.validation_failures) or not self.naming_check.success

    @property
    def skipped(self) -> int:
        """
        Albums that were never attempted (no staging entry, or an empty one).

        Failures are counted separately: an album whose import raised was
        attempted and needs reporting, not quiet lumping in with the skips.
        """
        return len(self.scan.no_selection) + len(self.scan.empty_selection)

    @property
    def failed_count(self) -> int:
        """Return the number of albums whose import was attempted and failed."""
        return len(self.failed)

    @property
    def success(self) -> bool:
        """Return whether the batch was not refused and no album import failed."""
        return not self.failed and not self.refused


def scan_albums(albums_dir: Path) -> AlbumScan:
    """
    Sort the albums under *albums_dir*, at any depth, by what they have to import.

    An album being filled for the first time has no ``album.yaml`` yet, so a
    directory with a staging entry counts as one too. An immediate
    subdirectory holding neither is kept, to be reported as skipped.
    """
    albums = matching_subdirectories(
        albums_dir,
        lambda d: has_import_tasks(d) or is_album(d),
    )
    holds_none = [
        p
        for p in albums_dir.iterdir()
        if p.is_dir()
        and p.name != PHOTREE_DIR
        and not any(a.is_relative_to(p) for a in albums)
    ]
    return categorize_albums(sorted([*albums, *holds_none]))


def _album_has_content(album_dir: Path) -> bool:
    try:
        return any(task_has_content(t) for t in discover_import_tasks(album_dir))
    except SelectionCsvError:
        # The CSV holds rows the user staged, unread: counted as content, the
        # album reaches validation, which refuses the batch and names the
        # file, rather than being skipped as if nothing were staged.
        return True


def _empty_tasks(album_dir: Path) -> tuple[ImportTask, ...]:
    """Return the staging entries of *album_dir* that hold nothing to import."""
    return tuple(t for t in discover_import_tasks(album_dir) if not task_has_content(t))


def categorize_albums(album_dirs: Sequence[Path]) -> AlbumScan:
    """
    Sort albums by what they have to import.

    - ``no_selection``: no ``to-import-*`` entry at all.
    - ``empty_selection``: has ``to-import-*`` entries but nothing to import.
    - ``to_import``: has at least one non-empty task, or a selection CSV
      that cannot be read, which the validation reports.
    """
    with_tasks = {d for d in album_dirs if has_import_tasks(d)}

    return AlbumScan(
        no_selection=tuple(d for d in album_dirs if d not in with_tasks),
        empty_selection=tuple(
            d for d in album_dirs if d in with_tasks and not _album_has_content(d)
        ),
        to_import=tuple(
            d for d in album_dirs if d in with_tasks and _album_has_content(d)
        ),
    )


def validate_albums(
    albums: list[Path] | tuple[Path, ...],
    image_capture_files: list[str],
    *,
    image_capture_dir: Path,
) -> list[AlbumValidation]:
    """
    Validate the import tasks of each album in *albums*, one result per album.

    *image_capture_files* are the file names in *image_capture_dir*.
    """
    return [
        AlbumValidation(
            album_dir=album_dir,
            errors=validate_album_import(
                album_dir,
                image_capture_files,
                image_capture_dir=image_capture_dir,
            ).errors,
        )
        for album_dir in albums
    ]


@dataclass(frozen=True)
class _ImportOptions:
    image_capture_dir: Path
    link_mode_for: Callable[[Path], LinkMode]
    faces_enabled_for: Callable[[Path], bool]
    dry_run: bool
    convert_file: ConvertFile
    max_workers: int | None
    analyzer_factory: FaceAnalyzerFactory | None
    exiftool: ExifTagReader | None


@dataclass(frozen=True)
class _Callbacks:
    on_importing: Callable[[str], None] | None
    on_imported: Callable[[str], None] | None
    on_error: Callable[[str, AlbumFailure], None] | None


def _scan(albums_dir: Path | None, album_dirs: Sequence[Path] | None) -> AlbumScan:
    match (albums_dir, album_dirs):
        case (Path() as base, None):
            return scan_albums(base)
        case (None, [*dirs]):
            return categorize_albums(dirs)
        case _:
            raise AlbumSelectionError(("albums_dir", "album_dirs"))


def _clear_interrupted_imports(scan: AlbumScan) -> None:
    """
    Clear every scanned album's leftover in-progress copies, before validation.

    Albums with nothing staged too: their staging entries may have been
    removed after an interrupted import left copies behind.
    """
    for album_dir in (*scan.no_selection, *scan.empty_selection, *scan.to_import):
        clear_interrupted_import(album_dir)


def _report_skips(scan: AlbumScan, on_skipped: OnSkipped | None) -> None:
    if on_skipped:
        for album_dir in scan.no_selection:
            on_skipped(album_dir.name, ImportSkip(ImportSkipKind.NO_STAGING))
        for album_dir in scan.empty_selection:
            on_skipped(
                album_dir.name,
                ImportSkip(ImportSkipKind.EMPTY_STAGING, _empty_tasks(album_dir)),
            )


def result_failure(album_dir: Path, result: AlbumImportResult) -> AlbumFailure | None:
    """
    Return the failure of an import that ran to completion, if it failed in part.

    Every partial failure is kept: reporting only the first would hide the
    others until the next run.
    """
    failure = AlbumFailure(
        album_dir,
        unprocessed=result.unprocessed,
        jpeg_failures=result.jpeg_failures,
        face_failures=result.face_failures,
    )
    return (
        failure
        if result.unprocessed or result.jpeg_failures or result.face_failures
        else None
    )


def _import_album(album_dir: Path, options: _ImportOptions) -> AlbumImportResult:
    plan = album_import.plan_album_import(
        album_dir=album_dir,
        image_capture_dir=options.image_capture_dir,
    )
    if options.dry_run:
        return plan.result()
    else:
        return album_import.carry_out_album_import(
            album_dir,
            plan,
            link_mode=options.link_mode_for(album_dir),
            convert_file=options.convert_file,
            max_workers=options.max_workers,
            analyzer_factory=(
                options.analyzer_factory
                if options.faces_enabled_for(album_dir)
                else None
            ),
            exiftool=options.exiftool,
        )


def _import_one(
    album_dir: Path,
    options: _ImportOptions,
    callbacks: _Callbacks,
) -> AlbumFailure | None:
    if callbacks.on_importing:
        callbacks.on_importing(album_dir.name)
    try:
        with undone_on_failure():
            failure = result_failure(album_dir, _import_album(album_dir, options))
        item_done(str(album_dir))
    # OSError rather than FileNotFoundError alone: a batch should report
    # any per-album filesystem failure and carry on, matching the gallery
    # batch importer. A missing system dependency is deliberately not
    # caught here — it is machine-wide, so it aborts the whole run.
    except (OSError, ValueError) as exc:
        failure = AlbumFailure(album_dir, error=exc)

    match failure:
        case None:
            if callbacks.on_imported:
                callbacks.on_imported(album_dir.name)
        case AlbumFailure():
            if callbacks.on_error:
                callbacks.on_error(album_dir.name, failure)
    return failure


def run_batch_import(
    *,
    albums_dir: Path | None = None,
    album_dirs: Sequence[Path] | None = None,
    image_capture_dir: Path,
    link_mode_for: Callable[[Path], LinkMode] = lambda _: LinkMode.HARDLINK,
    faces_enabled_for: Callable[[Path], bool] = lambda _: True,
    gallery_of: Callable[[Path], Path | None] = lambda _: None,
    name_rules_for: Callable[[Path], NameRules] = lambda _: NO_REPLACEMENTS,
    dry_run: bool = False,
    on_importing: Callable[[str], None] | None = None,
    on_imported: Callable[[str], None] | None = None,
    on_skipped: OnSkipped | None = None,
    on_error: Callable[[str, AlbumFailure], None] | None = None,
    on_validation_error: Callable[[str, list[TaskIssue]], None] | None = None,
    convert_file: ConvertFile = convert_single_file,
    max_workers: int | None = None,
    analyzer_factory: FaceAnalyzerFactory | None = None,
    exiftool: ExifTagReader | None = None,
) -> BatchResult:
    """
    Import each album, after validating them all.

    Provide exactly one of *albums_dir* (scan it, see :func:`scan_albums`) or
    *album_dirs* (explicit list of album directories).

    Validates ALL albums before importing ANY: first the light check (names
    and date collisions, see :mod:`photree.album.importer.naming_gate`), then
    the import tasks. If any album fails, no imports are performed and the
    failures are returned in :attr:`BatchResult.naming_check` or
    :attr:`BatchResult.validation_failures`. Before validating, a non-dry run
    clears the copies an interrupted import left in each scanned album
    (:func:`~photree.album.importer.archive_copy.clear_interrupted_import`).

    Callbacks are optional hooks for the CLI layer to print status:

    - ``on_importing(album_name)`` — called before importing an album
    - ``on_imported(album_name)`` — called after a successful album import
    - ``on_skipped(album_name, skip)`` — called for each skipped album, with
      its :class:`ImportSkip`
    - ``on_error(album_name, failure)`` — called when an album import fails
    - ``on_validation_error(album_name, errors)`` — called when validation fails

    *exiftool* is shared across the albums; ``None`` lets each album's EXIF
    cache refresh start its own. *link_mode_for* gives each album's link mode,
    since the albums may live in different galleries; an album whose link mode
    cannot be resolved fails, and the batch carries on. *faces_enabled_for*
    says, the same way, whether an album detects faces with
    *analyzer_factory* (its gallery's ``faces-enabled``). *gallery_of* gives the
    gallery an album is in, whose albums its date must not collide with, and
    *name_rules_for* that gallery's naming rules.
    """
    scan = _scan(albums_dir, album_dirs)
    if not dry_run:
        _clear_interrupted_imports(scan)
    _report_skips(scan, on_skipped)

    naming_check = check_import_naming(
        scan.to_import,
        gallery_of=gallery_of,
        name_rules_for=name_rules_for,
    )
    if not naming_check.success:
        return BatchResult(scan=scan, naming_check=naming_check)

    ic_files = list_files(image_capture_dir) if scan.to_import else []
    validation_failures = tuple(
        v
        for v in validate_albums(
            scan.to_import,
            ic_files,
            image_capture_dir=image_capture_dir,
        )
        if not v.success
    )
    if validation_failures:
        if on_validation_error:
            for v in validation_failures:
                on_validation_error(v.album_dir.name, list(v.errors))
        return BatchResult(scan=scan, validation_failures=validation_failures)
    else:
        options = _ImportOptions(
            image_capture_dir=image_capture_dir,
            link_mode_for=link_mode_for,
            faces_enabled_for=faces_enabled_for,
            dry_run=dry_run,
            convert_file=convert_file,
            max_workers=max_workers,
            analyzer_factory=analyzer_factory,
            exiftool=exiftool,
        )
        callbacks = _Callbacks(on_importing, on_imported, on_error)
        outcomes = [_import_one(d, options, callbacks) for d in scan.to_import]
        failures = tuple(f for f in outcomes if f is not None)
        return BatchResult(
            imported=len(outcomes) - len(failures),
            failed=failures,
            scan=scan,
        )
