"""
Album import orchestrator.

Discovers all ``to-import-*`` tasks in an album, validates them, executes each
into its target media source (iOS via :mod:`image_capture`, std via
:mod:`std`), then refreshes all derived data once.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from photree.album.derived.faces.detect import FaceAnalyzerFactory
from photree.album.derived.faces.failures import FaceFailure
from photree.album.derived.jpeg import (
    ConvertFile,
    JpegConversionFailure,
    convert_single_file,
)
from photree.album.id import generate_album_id
from photree.album.importer import image_capture, std
from photree.album.importer.collision import (
    ArchiveCollision,
    ImportCollisionError,
    MediaSourceClash,
    MediaSourceClashError,
    find_media_source_clash,
)
from photree.album.importer.image_capture import (
    DedupWarning,
    IosSourceImportPlan,
    IosSourceImportResult,
    ValidationError,
    ValidationWarning,
    validate_import_plan,
)
from photree.album.importer.selection import (
    SelectionCsvError,
    SelectionCsvProblem,
    has_selection,
)
from photree.album.importer.std import (
    StdImportResult,
    StdSourceImportPlan,
    StdValidationError,
    validate_std_task,
)
from photree.album.importer.tasks import ImportTask, discover_import_tasks
from photree.album.refresh import AlbumRefreshResult, refresh_album_derived_data
from photree.album.store.media_source import (
    MediaSource,
    MediaSourceName,
    MediaSourceType,
)
from photree.album.store.metadata import save_album_metadata
from photree.album.store.needs_rebuild import mark_for_rebuild
from photree.album.store.protocol import ALBUM_YAML, AlbumMetadata
from photree.common.exif import ExifTagReader
from photree.common.filechanges import make_dirs
from photree.common.fs import list_files
from photree.common.journal import undone_on_failure
from photree.foundation.ids import AlbumId
from photree.foundation.layout import PHOTREE_DIR
from photree.foundation.linking import LinkMode

STAGE_REFRESH_DERIVED = "refresh-derived"


def _stage(task: ImportTask) -> str:
    return f"import-{task.media_source.media_source_type}-{task.name}"


def import_stage_labels(tasks: Sequence[ImportTask]) -> dict[str, str]:
    """Build ``StageProgressBar`` labels for an album's import tasks."""
    return {
        **{
            _stage(t): f"Importing {t.media_source.media_source_type} source '{t.name}'"
            for t in tasks
        },
        STAGE_REFRESH_DERIVED: "Refreshing derived data",
    }


# What can be wrong with one import task. Errors are ValidationError,
# SelectionCsvProblem, StdValidationError, ArchiveCollision and
# MediaSourceClash; ValidationWarning and DedupWarning are informational.
TaskIssueDetail = (
    ValidationError
    | ValidationWarning
    | DedupWarning
    | SelectionCsvProblem
    | StdValidationError
    | ArchiveCollision
    | MediaSourceClash
)


@dataclass(frozen=True)
class TaskIssue:
    """One problem found in an import task, with the media source it targets."""

    media_source: MediaSource
    detail: TaskIssueDetail


@dataclass(frozen=True)
class AlbumImportValidation:
    """
    The issues found validating an album's import tasks, before any copy.

    Only *errors* refuse the import; *warnings* and *dedup_warnings* are
    informational.
    """

    album_dir: Path
    errors: tuple[TaskIssue, ...] = ()
    warnings: tuple[TaskIssue, ...] = ()
    dedup_warnings: tuple[TaskIssue, ...] = ()

    @property
    def success(self) -> bool:
        """Return whether no task has an error, so the import may proceed."""
        return not self.errors


def task_has_content(task: ImportTask) -> bool:
    """
    Return True if a task has anything to import (non-empty selection/media).

    Raises :class:`~photree.album.importer.selection.SelectionCsvError` when
    an iOS task's selection CSV exists but cannot be read.
    """
    match task.media_source.media_source_type:
        case MediaSourceType.IOS:
            return has_selection(task.selection_dir, task.selection_csv)
        case MediaSourceType.STD:
            return std.has_media(task)


def _issues(
    ms: MediaSource,
    details: Sequence[TaskIssueDetail],
) -> tuple[TaskIssue, ...]:
    return tuple(TaskIssue(ms, d) for d in details)


def _validate_ios_task(
    album_dir: Path,
    task: ImportTask,
    image_capture_dir: Path,
    image_capture_files: list[str],
    *,
    replace_archived: bool,
) -> AlbumImportValidation:
    ms = task.media_source
    try:
        plan = image_capture.plan_ios_task(task, image_capture_files)
    except SelectionCsvError as exc:
        # Nothing to plan from: the unreadable CSV is the task's one error.
        return AlbumImportValidation(album_dir, errors=_issues(ms, [exc.problem]))
    plan_errors, plan_warnings = validate_import_plan(plan)
    collision = image_capture.find_ios_collision(
        album_dir,
        ms,
        plan,
        image_capture_dir,
        replace=replace_archived,
    )
    return AlbumImportValidation(
        album_dir=album_dir,
        errors=_issues(ms, [*plan_errors, *([collision] if collision else [])]),
        warnings=_issues(ms, plan_warnings),
        dedup_warnings=_issues(ms, plan.dedup_warnings),
    )


def _validate_std_task(
    album_dir: Path,
    task: ImportTask,
    *,
    replace_archived: bool,
) -> AlbumImportValidation:
    collision = std.find_std_collision(album_dir, task, replace=replace_archived)
    return AlbumImportValidation(
        album_dir=album_dir,
        errors=_issues(
            task.media_source,
            [*validate_std_task(task), *([collision] if collision else [])],
        ),
    )


def _validate_task_type(
    album_dir: Path,
    task: ImportTask,
    image_capture_dir: Path,
    image_capture_files: list[str],
    *,
    replace_archived: bool,
) -> AlbumImportValidation:
    match task.media_source.media_source_type:
        case MediaSourceType.IOS:
            return _validate_ios_task(
                album_dir,
                task,
                image_capture_dir,
                image_capture_files,
                replace_archived=replace_archived,
            )
        case MediaSourceType.STD:
            return _validate_std_task(
                album_dir,
                task,
                replace_archived=replace_archived,
            )


def _validate_task(
    album_dir: Path,
    task: ImportTask,
    tasks: Sequence[ImportTask],
    image_capture_dir: Path,
    image_capture_files: list[str],
    *,
    replace_archived: bool,
) -> AlbumImportValidation:
    validation = _validate_task_type(
        album_dir,
        task,
        image_capture_dir,
        image_capture_files,
        replace_archived=replace_archived,
    )
    clash = _find_clash(album_dir, task, tasks)
    return replace(
        validation,
        errors=(
            *validation.errors,
            *_issues(task.media_source, [clash] if clash else []),
        ),
    )


def _find_clash(
    album_dir: Path,
    task: ImportTask,
    tasks: Sequence[ImportTask],
) -> MediaSourceClash | None:
    staged = {t.media_source for t in tasks}
    return find_media_source_clash(album_dir, task.media_source, staged)


def validate_album_import(
    album_dir: Path,
    image_capture_files: list[str],
    *,
    image_capture_dir: Path,
    replace_archived: bool = False,
) -> AlbumImportValidation:
    """
    Validate every import task of an album before anything is copied.

    IOS tasks use the selection→plan validation, a selection CSV that cannot
    be read being their error; std tasks use
    :func:`photree.album.importer.std.validate_std_task`. Both also check for
    archive collisions, and for a media source name that the other type
    already claims, on disk or staged, so every reason an import would be
    refused is known before anything is copied. *image_capture_files* are
    the names of the files in *image_capture_dir*. With *replace_archived*,
    photos the archive already holds collide only when their originals differ.
    """
    tasks = discover_import_tasks(album_dir)
    per_task = [
        _validate_task(
            album_dir,
            task,
            tasks,
            image_capture_dir,
            image_capture_files,
            replace_archived=replace_archived,
        )
        for task in tasks
    ]
    return AlbumImportValidation(
        album_dir=album_dir,
        errors=tuple(i for v in per_task for i in v.errors),
        warnings=tuple(i for v in per_task for i in v.warnings),
        dedup_warnings=tuple(i for v in per_task for i in v.dedup_warnings),
    )


class NoImportTasksError(FileNotFoundError):
    """
    Raised when an album has no ``to-import-{ios,std}-<name>`` entry.

    Carries the album only: :func:`photree.album.importer.output.import_refusal`
    words it.
    """

    def __init__(self, album_dir: Path) -> None:
        """Build the error from the album that has no import task."""
        self.album_dir = album_dir
        super().__init__(album_dir)


class EmptyImageCaptureDirError(FileNotFoundError):
    """
    Raised when an iOS task needs Image Capture files but there are none.

    Carries the directory only: :func:`photree.album.importer.output.import_refusal`
    words it.
    """

    def __init__(self, image_capture_dir: Path) -> None:
        """Build the error from the empty Image Capture directory."""
        self.image_capture_dir = image_capture_dir
        super().__init__(image_capture_dir)


@dataclass(frozen=True)
class AlbumImportResult:
    """
    The outcome of an album import: one result per task, then the refresh failures.

    *jpeg_failures* and *face_failures* come from the derived-data refresh that
    follows the tasks, each paired with the media source name.
    """

    ios_results: tuple[IosSourceImportResult, ...] = ()
    std_results: tuple[StdImportResult, ...] = ()
    jpeg_failures: tuple[tuple[MediaSourceName, JpegConversionFailure], ...] = ()
    face_failures: tuple[tuple[MediaSourceName, FaceFailure], ...] = ()

    @property
    def unprocessed(self) -> tuple[str, ...]:
        """IOS selection entries left behind for a number that was imported."""
        return tuple(f for r in self.ios_results for f in r.unprocessed)

    @property
    def processed(self) -> frozenset[str]:
        """All iOS selection files processed across every source."""
        return frozenset(f for r in self.ios_results for f in r.processed)


def _notify(callback: Callable[[str], None] | None, value: str) -> None:
    if callback:
        callback(value)


def _require_tasks(album_dir: Path) -> list[ImportTask]:
    match discover_import_tasks(album_dir):
        case []:
            raise NoImportTasksError(album_dir)
        case tasks:
            return tasks


def _image_capture_files(
    tasks: Sequence[ImportTask],
    image_capture_dir: Path,
) -> list[str]:
    """Image Capture files, read only when at least one iOS task needs them."""
    if not any(t.is_ios for t in tasks):
        return []
    else:
        files = list_files(image_capture_dir)
        if not files:
            raise EmptyImageCaptureDirError(image_capture_dir)
        else:
            return files


def _find_collision(
    album_dir: Path,
    task: ImportTask,
    image_capture_dir: Path,
    image_capture_files: list[str],
    *,
    replace_archived: bool,
) -> ArchiveCollision | None:
    match task.media_source.media_source_type:
        case MediaSourceType.IOS:
            plan = image_capture.plan_ios_task(task, image_capture_files)
            return image_capture.find_ios_collision(
                album_dir,
                task.media_source,
                plan,
                image_capture_dir,
                replace=replace_archived,
            )
        case MediaSourceType.STD:
            return std.find_std_collision(album_dir, task, replace=replace_archived)


def _raise_on_clash(album_dir: Path, tasks: Sequence[ImportTask]) -> None:
    """
    Refuse the whole import before any mutation if any task's name clashes.

    Without it, the import would copy into the archive and consume the
    staging dir, and only the refresh that follows would find the name backed
    by two archives, leaving the album refused by every later command.
    """
    clash = next(
        (c for task in tasks if (c := _find_clash(album_dir, task, tasks))),
        None,
    )
    if clash is not None:
        raise MediaSourceClashError(clash)


def _raise_on_collision(
    album_dir: Path,
    tasks: Sequence[ImportTask],
    image_capture_dir: Path,
    image_capture_files: list[str],
    *,
    replace_archived: bool,
) -> None:
    """
    Refuse the whole import before any mutation if any task would collide.

    Checking every task up front is what keeps a collision in a later task
    from leaving an earlier one imported with no derived-data refresh.
    """
    collision = next(
        (
            c
            for task in tasks
            if (
                c := _find_collision(
                    album_dir,
                    task,
                    image_capture_dir,
                    image_capture_files,
                    replace_archived=replace_archived,
                )
            )
        ),
        None,
    )
    if collision is not None:
        raise ImportCollisionError(collision)


def _ensure_album_metadata(album_dir: Path, new_id: Callable[[], AlbumId]) -> None:
    """Create the album marker and metadata so gallery commands discover it."""
    make_dirs(album_dir / PHOTREE_DIR)
    if not (album_dir / PHOTREE_DIR / ALBUM_YAML).is_file():
        save_album_metadata(album_dir, AlbumMetadata(id=new_id()))


type SourceImportPlan = IosSourceImportPlan | StdSourceImportPlan


@dataclass(frozen=True)
class AlbumImportPlan:
    """
    What importing an album does, decided before anything is copied.

    One plan per ``to-import-*`` task, in the order they are imported; the
    derived-data refresh that follows is decided when it runs, as the
    imported files are what it refreshes.
    """

    sources: tuple[SourceImportPlan, ...]

    @property
    def replaced(self) -> tuple[Path, ...]:
        """Return the archived files the import replaces or removes."""
        return tuple(f for source in self.sources for f in source.replaced)

    def result(self) -> AlbumImportResult:
        """Return the import's result as the plan describes it, nothing left behind."""
        return AlbumImportResult(
            ios_results=tuple(
                p.result() for p in self.sources if isinstance(p, IosSourceImportPlan)
            ),
            std_results=tuple(
                p.result() for p in self.sources if isinstance(p, StdSourceImportPlan)
            ),
        )


def _plan_source_import(
    album_dir: Path,
    task: ImportTask,
    image_capture_dir: Path,
    image_capture_files: list[str],
    *,
    replace_archived: bool,
) -> SourceImportPlan:
    match task.media_source.media_source_type:
        case MediaSourceType.IOS:
            return image_capture.plan_ios_source_import(
                album_dir,
                task,
                image_capture_dir,
                image_capture_files,
                replace=replace_archived,
            )
        case MediaSourceType.STD:
            return std.plan_std_source_import(album_dir, task, replace=replace_archived)


def plan_album_import(
    *,
    album_dir: Path,
    image_capture_dir: Path,
    replace_archived: bool = False,
) -> AlbumImportPlan:
    """
    Decide what importing every task of an album does, copying nothing.

    The Image Capture directory is only consulted when at least one iOS task
    is present. With *replace_archived*, photos the archive already holds are
    replaced instead of refused
    (:mod:`photree.album.importer.replacement`).

    Raises :class:`NoImportTasksError` / :class:`EmptyImageCaptureDirError`
    when there is nothing to import, :class:`MediaSourceClashError` when a
    task's media source name is claimed by the other type,
    :class:`ImportCollisionError` when any task would overwrite archive keys,
    and :class:`~photree.album.importer.selection.SelectionCsvError` when a
    selection CSV cannot be read.
    """
    tasks = _require_tasks(album_dir)
    image_capture_files = _image_capture_files(tasks, image_capture_dir)
    _raise_on_clash(album_dir, tasks)
    _raise_on_collision(
        album_dir,
        tasks,
        image_capture_dir,
        image_capture_files,
        replace_archived=replace_archived,
    )
    return AlbumImportPlan(
        sources=tuple(
            _plan_source_import(
                album_dir,
                task,
                image_capture_dir,
                image_capture_files,
                replace_archived=replace_archived,
            )
            for task in tasks
        ),
    )


def planned_import_result(
    plan: AlbumImportPlan,
    *,
    on_stage_start: Callable[[str], None] | None = None,
    on_stage_end: Callable[[str], None] | None = None,
) -> AlbumImportResult:
    """
    Return what carrying out *plan* reports, without carrying it out.

    Goes through the same stages as :func:`carry_out_album_import`, so a dry
    run's progress reads as the real run's.
    """
    for stage in [*(_stage(p.task) for p in plan.sources), STAGE_REFRESH_DERIVED]:
        _notify(on_stage_start, stage)
        _notify(on_stage_end, stage)
    return plan.result()


def _carry_out_source_import(
    album_dir: Path,
    plan: SourceImportPlan,
) -> IosSourceImportResult | StdImportResult:
    match plan:
        case IosSourceImportPlan():
            return image_capture.carry_out_ios_source_import(album_dir, plan)
        case StdSourceImportPlan():
            return std.carry_out_std_source_import(album_dir, plan)


def _mark_changed_dirs(album_dir: Path, plan: SourceImportPlan) -> None:
    """
    Have the refresh rebuild the browsable dirs of the photos *plan* changes.

    The refresh looks for files missing from them, and cannot see a new edit
    under the name of the file it takes the place of.
    """
    ms = plan.task.media_source
    changed = (
        {*(f.parent for f in plan.replaced), *(dst for _, dst in plan.copies)}
        if plan.replaces
        else set()
    )
    for browsable_dir, *archive_dirs in (
        (ms.img_dir, ms.orig_img_dir, ms.edit_img_dir),
        (ms.vid_dir, ms.orig_vid_dir, ms.edit_vid_dir),
    ):
        if any(album_dir / d in changed for d in archive_dirs):
            mark_for_rebuild(album_dir, browsable_dir)


def _run_source_stage(
    album_dir: Path,
    plan: SourceImportPlan,
    *,
    on_stage_start: Callable[[str], None] | None,
    on_stage_end: Callable[[str], None] | None,
) -> IosSourceImportResult | StdImportResult:
    _notify(on_stage_start, _stage(plan.task))
    _mark_changed_dirs(album_dir, plan)
    result = _carry_out_source_import(album_dir, plan)
    _notify(on_stage_end, _stage(plan.task))
    return result


@undone_on_failure()
def carry_out_album_import(
    album_dir: Path,
    plan: AlbumImportPlan,
    *,
    link_mode: LinkMode = LinkMode.HARDLINK,
    on_stage_start: Callable[[str], None] | None = None,
    on_stage_end: Callable[[str], None] | None = None,
    convert_file: ConvertFile = convert_single_file,
    max_workers: int | None = None,
    exiftool: ExifTagReader | None = None,
    analyzer_factory: FaceAnalyzerFactory | None = None,
    new_id: Callable[[], AlbumId] = generate_album_id,
) -> AlbumImportResult:
    """
    Import every task of an album as *plan* says, then refresh its derived data.

    Stages: one ``import-ios-<name>`` / ``import-std-<name>`` stage per task,
    then a final ``refresh-derived`` stage. In a command, a failure in any of
    them undoes the import (:mod:`photree.common.journal`).

    Callbacks:

    - ``on_stage_start(stage)`` / ``on_stage_end(stage)`` — per-stage hooks.
    """
    _ensure_album_metadata(album_dir, new_id)
    results = [
        _run_source_stage(
            album_dir,
            source,
            on_stage_start=on_stage_start,
            on_stage_end=on_stage_end,
        )
        for source in plan.sources
    ]
    refresh_result = _refresh_derived(
        album_dir,
        link_mode=link_mode,
        on_stage_start=on_stage_start,
        on_stage_end=on_stage_end,
        convert_file=convert_file,
        max_workers=max_workers,
        exiftool=exiftool,
        analyzer_factory=analyzer_factory,
    )

    return AlbumImportResult(
        ios_results=tuple(r for r in results if isinstance(r, IosSourceImportResult)),
        std_results=tuple(r for r in results if isinstance(r, StdImportResult)),
        jpeg_failures=refresh_result.jpeg_failures,
        face_failures=refresh_result.face_failures,
    )


def run_import(
    *,
    album_dir: Path,
    image_capture_dir: Path,
    replace_archived: bool = False,
    link_mode: LinkMode = LinkMode.HARDLINK,
    on_stage_start: Callable[[str], None] | None = None,
    on_stage_end: Callable[[str], None] | None = None,
    convert_file: ConvertFile = convert_single_file,
    max_workers: int | None = None,
    exiftool: ExifTagReader | None = None,
    analyzer_factory: FaceAnalyzerFactory | None = None,
    new_id: Callable[[], AlbumId] = generate_album_id,
) -> AlbumImportResult:
    """
    Import every task of an album, then refresh its derived data.

    Plans the import (:func:`plan_album_import`, which raises every refusal
    before the filesystem is touched), then carries the plan out
    (:func:`carry_out_album_import`).
    """
    return carry_out_album_import(
        album_dir,
        plan_album_import(
            album_dir=album_dir,
            image_capture_dir=image_capture_dir,
            replace_archived=replace_archived,
        ),
        link_mode=link_mode,
        on_stage_start=on_stage_start,
        on_stage_end=on_stage_end,
        convert_file=convert_file,
        max_workers=max_workers,
        exiftool=exiftool,
        analyzer_factory=analyzer_factory,
        new_id=new_id,
    )


def _refresh_derived(
    album_dir: Path,
    *,
    link_mode: LinkMode,
    on_stage_start: Callable[[str], None] | None,
    on_stage_end: Callable[[str], None] | None,
    convert_file: ConvertFile,
    max_workers: int | None,
    exiftool: ExifTagReader | None,
    analyzer_factory: FaceAnalyzerFactory | None,
) -> AlbumRefreshResult:
    """
    Refresh the derived data of every media source.

    Discovers every media source and builds browsable/JPEG/media-ids/EXIF
    cache/faces per source. Returns the refresh result, whose JPEG and face
    detection failures the import surfaces.
    """
    _notify(on_stage_start, STAGE_REFRESH_DERIVED)
    refresh_result = refresh_album_derived_data(
        album_dir,
        link_mode=link_mode,
        max_workers=max_workers,
        convert_file=convert_file,
        exiftool=exiftool,
        analyzer_factory=analyzer_factory,
    )
    _notify(on_stage_end, STAGE_REFRESH_DERIVED)
    return refresh_result
