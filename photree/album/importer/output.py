"""
User-facing messages for the importer.

Every formatter returns Rich markup with user-derived text (paths, album and
media source names, filenames, reasons) escaped via ``markup_escape``; print
the result with markup enabled. The exception is
:func:`format_archive_collision`, which is plain text because
:func:`format_task_issue` embeds and escapes it.
"""

from collections.abc import Sequence
from pathlib import Path
from textwrap import dedent

from photree.album.check.output.album import (
    format_duplicate_stem,
    format_orphan_edits,
)
from photree.album.check.output.derived import derived_failures_report
from photree.album.check.std import DuplicateStem, OrphanEdits
from photree.album.importer.album_import import (
    AlbumImportResult,
    AlbumImportValidation,
    EmptyImageCaptureDirError,
    NoImportTasksError,
    TaskIssue,
    TaskIssueDetail,
)
from photree.album.importer.collision import (
    ArchiveCollision,
    ArchiveCollisionErrorKind,
    MediaSourceClash,
    MediaSourceClashErrorKind,
)
from photree.album.importer.image_capture import (
    DedupWarning,
    ValidationError,
    ValidationErrorKind,
    ValidationWarning,
    ValidationWarningKind,
)
from photree.album.importer.naming_gate import ImportNamingCheck
from photree.album.importer.preflight import (
    IMG_PREFIX_THRESHOLD,
    ImageCaptureDirCheck,
    ImportPreflightResult,
    SelectionStatus,
)
from photree.album.importer.selection import SelectionCsvErrorKind, SelectionCsvProblem
from photree.album.importer.std import StdNoMediaError, StdUnsupportedEntries
from photree.album.output import format_os_error
from photree.album.store.media_source import MediaSource, MediaSourceType
from photree.common.fs import relative_path
from photree.common.output.formatting import CHECK, CROSS, indent, markup_escape
from photree.common.output.sysdeps import format_missing_troubleshoot, format_statuses
from photree.foundation.naming import NamingIssueCode
from photree.foundation.output import format_naming_issue

_MAX_SHOWN = 10


def _shown(path: Path, cwd: Path) -> str:
    """*path* relative to *cwd*, escaped for Rich."""
    return markup_escape(relative_path(path, cwd))


def _bullets(items: Sequence[str]) -> str:
    """``- item`` lines; *items* are Rich markup (escaped by the caller)."""
    return "\n".join(indent(f"- {item}") for item in items)


def _selection_csv_message(problem: SelectionCsvProblem, path: str) -> str:
    location = f"{path}:{problem.line}" if problem.line is not None else path
    match problem.kind:
        case SelectionCsvErrorKind.NOT_UTF8:
            return f"{location}: not UTF-8 text (save it as CSV UTF-8)"
        case SelectionCsvErrorKind.MALFORMED:
            return f"{location}: malformed CSV ({problem.cause})"


def format_selection_csv_problem(problem: SelectionCsvProblem, cwd: Path) -> str:
    """
    Word an unreadable selection CSV, located as ``csv_path[:line]`` (plain text).

    The path is relative to *cwd*, so the user can open the file as shown.
    """
    return _selection_csv_message(problem, str(relative_path(problem.csv_path, cwd)))


def import_tasks_check(
    album_dir: Path,
    *,
    found: bool,
    empty: bool = False,
    unreadable: SelectionCsvProblem | None = None,
    cwd: Path,
) -> str:
    """
    Return the preflight line for an album's import tasks.

    A cross when no ``to-import-*`` entry was *found*, when it is *empty*, or
    when a selection CSV is *unreadable*, which a bullet then names.
    """
    shown = _shown(album_dir, cwd)
    match (found, empty, unreadable):
        case (_, _, SelectionCsvProblem() as problem):
            bullet = _bullets(
                [markup_escape(format_selection_csv_problem(problem, cwd))],
            )
            return f"{CROSS} import tasks: {shown}\n{bullet}"
        case (False, _, _):
            return (
                f"{CROSS} import tasks: {shown} "
                f"(no to-import-{{ios,std}}-<name> directory)"
            )
        case (True, True, _):
            return f"{CROSS} import tasks: {shown} (nothing to import)"
        case _:
            return f"{CHECK} import tasks: {shown}"


def import_tasks_troubleshoot(album_dir: Path, *, cwd: Path) -> str:
    """Return how to create an iOS or std import staging dir in *album_dir*."""
    shown = _shown(album_dir, cwd)
    return dedent(f"""\
        Create an import staging directory inside your album directory.

        iOS (Image Capture selection — filenames matched by image number):

          mkdir -p "{shown}/to-import-ios-main"
          # Then: Photos > File > Export > Export Originals… into it,
          # or create {shown}/to-import-ios-main.csv (one filename per row).

        std (import the files directly):

          mkdir -p "{shown}/to-import-std-<name>/orig"
          # (optional) mkdir -p "{shown}/to-import-std-<name>/edit"
          # Then place the source files into orig/ (and edit/).""")


def _format_ic_dir_warnings(check: ImageCaptureDirCheck) -> list[str]:
    return [
        *(
            [
                (
                    "No recognized media files found (expected "
                    ".heic, .jpg, .mov, .aae, etc.)."
                ),
            ]
            if not check.has_media_files
            else []
        ),
        *(
            [
                (
                    f"Only {check.img_prefixed_count}/{check.total_file_count} "
                    f"files ({check.img_prefix_ratio:.0%}) have the IMG_ prefix "
                    f"(expected at least {IMG_PREFIX_THRESHOLD:.0%}). "
                    f"This may not be an Image Capture directory."
                ),
            ]
            if check.has_media_files and check.has_low_img_prefix_ratio
            else []
        ),
        *(
            [
                (
                    f"Found {len(check.subdirectory_names)} subdirectory(ies): "
                    f"{markup_escape(', '.join(check.subdirectory_names))}. "
                    "Image Capture exports to a flat directory "
                    "without subdirectories. "
                    f"You may be pointing at the wrong level "
                    f"(e.g. ~/Pictures instead of ~/Pictures/<Device>)."
                ),
            ]
            if check.has_subdirectories
            else []
        ),
    ]


def image_capture_dir_check_output(
    image_capture_dir: Path,
    *,
    found: bool,
    check: ImageCaptureDirCheck | None = None,
    preflight_skipped: bool = False,
    cwd: Path,
) -> str:
    """
    Return the preflight line for the Image Capture directory.

    A failed *check* adds one bullet per reason it does not look like one.
    """
    shown = _shown(image_capture_dir, cwd)
    match (found, check, preflight_skipped):
        case (False, _, _):
            return f"{CROSS} image capture directory: {shown} (not found)"
        case (True, ImageCaptureDirCheck() as c, _) if not c.success:
            bullet_list = _bullets(_format_ic_dir_warnings(c))
            return f"{CROSS} image capture directory: {shown}\n{bullet_list}"
        case (True, _, True):
            return f"{CHECK} image capture directory: {shown} (preflight skipped)"
        case _:
            return f"{CHECK} image capture directory: {shown}"


def _import_tasks_line(result: ImportPreflightResult, cwd: Path) -> list[str]:
    match (result.selection_status, result.selection_path):
        case (SelectionStatus.OK, Path() as path):
            return [import_tasks_check(path, found=True, cwd=cwd)]
        case (SelectionStatus.NOT_FOUND, Path() as path):
            return [import_tasks_check(path, found=False, cwd=cwd)]
        case (SelectionStatus.EMPTY, Path() as path):
            return [import_tasks_check(path, found=True, empty=True, cwd=cwd)]
        case (SelectionStatus.UNREADABLE, Path() as path):
            return [
                import_tasks_check(
                    path,
                    found=True,
                    unreadable=result.selection_problem,
                    cwd=cwd,
                ),
            ]
        case _:
            return []


def format_preflight_checks(result: ImportPreflightResult, *, cwd: Path) -> str:
    """Return one line per import preflight check: dependencies, tasks, source."""
    return "\n".join(
        [
            *([format_statuses(result.system_deps)] if result.system_deps else []),
            *_import_tasks_line(result, cwd),
            # Only meaningful when an iOS task is present.
            *(
                [
                    image_capture_dir_check_output(
                        result.image_capture_dir,
                        found=result.image_capture_dir_found,
                        check=result.image_capture_dir_check,
                        preflight_skipped=result.image_capture_dir_preflight_skipped,
                        cwd=cwd,
                    ),
                ]
                if result.ios_import_required
                else []
            ),
        ],
    )


def format_preflight_troubleshoot(
    result: ImportPreflightResult,
    *,
    cwd: Path,
) -> str | None:
    """Format troubleshooting info for failed checks. Returns None if no failures."""
    missing_deps = result.missing_system_deps
    lines = [
        *([format_missing_troubleshoot(missing_deps)] if missing_deps else []),
        *(
            [import_tasks_troubleshoot(result.selection_path, cwd=cwd)]
            if result.selection_status
            in (SelectionStatus.NOT_FOUND, SelectionStatus.EMPTY)
            and result.selection_path is not None
            else []
        ),
        *_image_capture_dir_troubleshoot_lines(result),
    ]
    return "\n".join(lines) if lines else None


def _image_capture_dir_troubleshoot_lines(result: ImportPreflightResult) -> list[str]:
    """Return how to get past a failed Image Capture directory check, if it counts."""
    match result.image_capture_dir_check:
        case ImageCaptureDirCheck() as check if (
            result.ios_import_required and not check.success
        ):
            return [image_capture_dir_troubleshoot(check)]
        case _:
            return []


def image_capture_dir_troubleshoot(check: ImageCaptureDirCheck) -> str:
    """Return why the directory does not look like Image Capture's, and ``--force``."""
    return "\n".join(
        [
            "The source directory does not look like an Image Capture folder:",
            "",
            _bullets(_format_ic_dir_warnings(check)),
            "",
            "Point --source at the directory Image Capture exports to, or add",
            "--force to the import command to skip this check and proceed anyway.",
        ],
    )


def import_refusal(
    exc: NoImportTasksError | EmptyImageCaptureDirError,
    cwd: Path,
) -> str:
    """
    Word a :func:`~photree.album.importer.album_import.run_import` refusal.

    Plain text, unlike this module's other formatters: progress-bar labels
    escape what they are given.
    """
    match exc:
        case NoImportTasksError(album_dir=album_dir):
            return (
                "No to-import-{ios,std}-<media-source> directories found in "
                f"{relative_path(album_dir, cwd)}"
            )
        case EmptyImageCaptureDirError(image_capture_dir=ic_dir):
            return (
                "Could not find any image capture files in "
                f"{relative_path(ic_dir, cwd)}"
            )


def import_error(exc: NoImportTasksError | EmptyImageCaptureDirError, cwd: Path) -> str:
    """Format a :func:`~photree.album.importer.album_import.run_import` refusal."""
    return markup_escape(import_refusal(exc, cwd))


def import_failure(exc: OSError, album_dir: Path, cwd: Path) -> str:
    """
    Word a filesystem error that stopped an import, whose changes were undone.

    Plain text, unlike this module's other formatters.
    """
    album = relative_path(album_dir, cwd)
    return (
        f"Import into {album} stopped: {format_os_error(exc, cwd)}\n"
        "Nothing was imported: the album and what is staged are as they were. "
        "Fix the problem, then run the import again."
    )


def _ios_error_message(error: ValidationError) -> str:
    files = ", ".join(error.files)
    n = error.img_number
    match error.kind:
        case ValidationErrorKind.NO_MATCHING_ORIGINAL:
            return "no matching original found in Image Capture directory"
        case ValidationErrorKind.MULTIPLE_ORIGINALS:
            return (
                f"expected 1 original media file for number {n} but found "
                f"{len(error.files)}: {files}. This may indicate a number "
                "collision with airdropped files."
            )
        case ValidationErrorKind.MULTIPLE_RENDERED:
            return (
                f"expected at most 1 rendered media file for number {n} but "
                f"found {len(error.files)}: {files}."
            )
        case ValidationErrorKind.ORPHAN_RENDERED_SIDECAR:
            return f"rendered sidecar exists ({files}) but no rendered media file"
        case ValidationErrorKind.MULTIPLE_LIVE_PHOTO_COMPANIONS:
            return (
                f"expected 1 Live Photo companion for number {n} but found "
                f"{len(error.files)}: {files}."
            )
        case ValidationErrorKind.MULTIPLE_RENDERED_LIVE_PHOTO_COMPANIONS:
            return (
                f"expected at most 1 rendered Live Photo companion for number "
                f"{n} but found {len(error.files)}: {files}."
            )


def _ios_warning_message(warning: ValidationWarning) -> str:
    match warning.kind:
        case ValidationWarningKind.MISSING_ORIGINAL_SIDECAR:
            return f"original HEIC ({warning.file}) has no AAE sidecar"
        case ValidationWarningKind.MISSING_RENDERED_SIDECAR:
            return (
                f"rendered file ({warning.file}) has no rendered sidecar (IMG_O*.AAE)"
            )


def _first_shown(items: Sequence[str]) -> str:
    """Return the first items, comma-separated, then how many more there are."""
    more = f" and {len(items) - _MAX_SHOWN} more" if len(items) > _MAX_SHOWN else ""
    return ", ".join(items[:_MAX_SHOWN]) + more


def _unsupported_entries_message(unsupported: StdUnsupportedEntries) -> str:
    return (
        f"{len(unsupported.entries)} entry(ies) would not be imported: "
        f"{_first_shown(unsupported.entries)}. Only image and video files "
        "directly under orig/ and edit/ are imported, and the staging directory "
        "is removed afterwards: move the others out of it first."
    )


def _orphan_edits_message(orphans: OrphanEdits) -> str:
    return (
        f"{format_orphan_edits(orphans)}. Std sources need the original of "
        "every edit: put it in orig/ under the same stem, or move the edit "
        "there if it is the only version."
    )


def format_archive_collision(collision: ArchiveCollision) -> str:
    """
    One-line description of an archive collision, with the way out.

    Plain text (print with ``markup=False``): :func:`format_task_issue`
    embeds it and escapes the whole line.
    """
    ms = collision.media_source
    keys = collision.keys
    staging = f"to-import-{ms.media_source_type}-{ms.name}"
    match collision.kind:
        case ArchiveCollisionErrorKind.CONFLICTING:
            return (
                f"import would conflict with {len(keys)} existing key(s) in media "
                f"source '{ms.name}': {_first_shown(keys)}. If they are new edits "
                "of the same photos, run 'photree album import --replace'; "
                f"otherwise rename {staging} to import into a different media "
                "source."
            )
        case ArchiveCollisionErrorKind.ALREADY_IMPORTED:
            return (
                f"{len(keys)} staged key(s) are already in media source "
                f"'{ms.name}', byte for byte: {_first_shown(keys)}. They have "
                f"nothing new to import: {_already_imported_way_out(ms, staging)}, "
                "then import again."
            )
        case ArchiveCollisionErrorKind.OTHER_ORIGINAL:
            return (
                f"{len(keys)} staged key(s) have another original in media source "
                f"'{ms.name}': {_first_shown(keys)}. --replace only brings in new "
                "edits of a photo whose original is unchanged, since another photo "
                f"can have the same number or name. Rename {staging} to import "
                "into a different media source, or remove the archived photos with "
                "'photree album rm-media' first."
            )


def format_replaced_files(
    replaced: Sequence[Path],
    album_dir: Path,
    *,
    dry_run: bool,
) -> str:
    """List the archived files a replacing import removes, relative to the album."""
    files = [markup_escape(f.relative_to(album_dir)) for f in replaced]
    verb = "Would replace" if dry_run else "Replacing"
    return f"\n{verb} {len(files)} file(s) of the archive:\n{_bullets(files)}"


def _already_imported_way_out(ms: MediaSource, staging: str) -> str:
    """Return which staging entries to remove for keys the archive already holds."""
    match ms.media_source_type:
        case MediaSourceType.IOS:
            return (
                "remove the selection entries of those image numbers from "
                f"{staging}/ or {staging}.csv"
            )
        case MediaSourceType.STD:
            return f"remove the files with those stems from {staging}/"


def format_media_source_clash(clash: MediaSourceClash) -> str:
    """
    One-line description of a media source name clash, with the way out.

    Plain text (print with ``markup=False``): :func:`format_task_issue`
    embeds it and escapes the whole line.
    """
    ms = clash.media_source
    staging = f"to-import-{ms.media_source_type}-{ms.name}"
    match clash.kind:
        case MediaSourceClashErrorKind.EXISTING_ARCHIVE:
            claimed_by = f"the album already has {clash.other.archive_dir}/"
        case MediaSourceClashErrorKind.STAGED:
            other = clash.other
            claimed_by = (
                f"to-import-{other.media_source_type}-{other.name} is staged too"
            )
    return (
        f"media source '{ms.name}' would have both an iOS and a std archive: "
        f"{claimed_by}, and both would share {ms.img_dir}/ and its media IDs. "
        f"Rename {staging} to import into a different media source."
    )


def _task_issue_message(detail: TaskIssueDetail) -> str:
    match detail:
        case ValidationError() as error:
            return f"{error.selection_file}: {_ios_error_message(error)}"
        case ValidationWarning() as warning:
            return f"{warning.selection_file}: {_ios_warning_message(warning)}"
        case DedupWarning(img_number=n, kept=kept, dropped=dropped):
            return f"{dropped} dropped in favor of {kept} (duplicate number {n})"
        case SelectionCsvProblem() as problem:
            # The album is named above the issue: the file name is enough.
            return _selection_csv_message(problem, problem.csv_path.name)
        case StdNoMediaError():
            return "no media files found in orig/ or edit/"
        case StdUnsupportedEntries() as unsupported:
            return _unsupported_entries_message(unsupported)
        case DuplicateStem() as dup:
            return format_duplicate_stem(dup)
        case OrphanEdits() as orphans:
            return _orphan_edits_message(orphans)
        case ArchiveCollision() as collision:
            return format_archive_collision(collision)
        case MediaSourceClash() as clash:
            return format_media_source_clash(clash)


def format_task_issue(issue: TaskIssue) -> str:
    """
    Format one validation issue, prefixed with its ``[type:source]``.

    Escaped for Rich: the ``[ios:main]`` prefix would otherwise be parsed as
    a markup tag and silently dropped.
    """
    ms = issue.media_source
    return markup_escape(
        f"[{ms.media_source_type}:{ms.name}] {_task_issue_message(issue.detail)}",
    )


def naming_check_errors(check: ImportNamingCheck, cwd: Path) -> str:
    """Report the light check failures blocking an import: names, then date clashes."""
    lines = [
        *(
            line
            for album, issues in check.naming_errors
            for line in (
                (
                    f"{CROSS} {markup_escape(relative_path(album, cwd))} — naming: "
                    f"{len(issues)} issue(s)"
                ),
                *(
                    indent(markup_escape(format_naming_issue(issue)), 2)
                    for issue in issues
                ),
                *(
                    [
                        indent(
                            "Run 'photree albums fix --normalize-names --album-dir "
                            f'"{markup_escape(relative_path(album, cwd))}"\' '
                            "to normalize it.",
                            2,
                        ),
                    ]
                    if any(i.code is NamingIssueCode.NOT_NORMALIZED for i in issues)
                    else []
                ),
            )
        ),
        *(
            line
            for album_date, names in check.date_collisions
            for line in (
                (
                    f"{CROSS} date collision on {album_date} "
                    "(add part numbers to disambiguate):"
                ),
                *(indent(markup_escape(name), 2) for name in names),
            )
        ),
    ]
    return "\n".join(lines)


def validation_errors(album_name: str, errors: Sequence[TaskIssue]) -> str:
    """Return the import-task errors of *album_name*, one bullet each."""
    bullet_list = _bullets([format_task_issue(e) for e in errors])
    return f"Validation failed for {markup_escape(album_name)}:\n{bullet_list}"


def _issue_section(title: str, issues: Sequence[TaskIssue]) -> list[str]:
    return (
        [f"{title}:\n{_bullets([format_task_issue(i) for i in issues])}"]
        if issues
        else []
    )


def validation_warnings(validation: AlbumImportValidation) -> str | None:
    """Report a validation's non-blocking warnings (dedup first), or None if none."""
    sections = [
        *_issue_section("Dedup Warnings", validation.dedup_warnings),
        *_issue_section("Warnings", validation.warnings),
    ]
    return "\n\n".join(sections) if sections else None


def unprocessed_selection_files(files: tuple[str, ...]) -> str:
    """Return the selection entries to remove before the next import, and why."""
    return "\n".join(
        [
            (
                "Some selection entries were imported but not removed from the "
                "staging dir or CSV."
            ),
            "Remove them before the next import, or it will conflict:",
            _bullets([markup_escape(f) for f in files]),
        ],
    )


def import_problems(result: AlbumImportResult, album_display: str) -> str | None:
    """
    Every problem of a finished import, ``None`` when there is none.

    A problem makes ``album import`` exit 1. JPEG failures, face detection
    failures, and unprocessed selection files are independent: reporting only
    the first would hide the others until the next run.
    """
    derived = (
        [
            "The media imported, but its derived data is incomplete:\n"
            + derived_failures_report(
                result.jpeg_failures,
                result.face_failures,
                album_display,
            ),
        ]
        if result.jpeg_failures or result.face_failures
        else []
    )
    unprocessed = (
        [unprocessed_selection_files(result.unprocessed)] if result.unprocessed else []
    )
    blocks = [*derived, *unprocessed]
    return "\n".join(blocks) if blocks else None
