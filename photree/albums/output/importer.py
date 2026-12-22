"""
User-facing messages for a batch import (``albums import``).

:func:`failure_reason` and :func:`skip_reason` are plain text; the other
formatters return Rich markup with user-derived text (paths, reasons) escaped
via ``markup_escape``, to print with markup enabled.
"""

from collections.abc import Sequence
from pathlib import Path

from photree.album.importer.album_import import (
    EmptyImageCaptureDirError,
    NoImportTasksError,
)
from photree.album.importer.collision import MediaSourceClashError
from photree.album.importer.output import (
    format_media_source_clash,
    format_selection_csv_problem,
    import_refusal,
)
from photree.album.importer.selection import SelectionCsvError
from photree.album.output import format_album_error
from photree.album.staging import ios_import_dir, std_import_dir
from photree.albums.cmd_handler.importer import AlbumFailure, ImportSkip, ImportSkipKind
from photree.albums.output.refresh import format_derived_failures
from photree.common.fs import relative_path
from photree.common.output.formatting import indent, markup_escape


def skip_reason(skip: ImportSkip) -> str:
    """
    Return why the batch left an album alone, as a short plain-text phrase.

    Names each empty staging entry, so a likely user mistake (std files placed
    directly in the directory instead of under ``orig/``) is easy to spot.
    """
    match skip.kind:
        case ImportSkipKind.NO_STAGING:
            return "no to-import-{ios,std}-<name> directory"
        case ImportSkipKind.EMPTY_STAGING:
            parts = [
                (
                    f"{ios_import_dir(t.name)} (empty selection)"
                    if t.is_ios
                    else f"{std_import_dir(t.name)} (no media in orig/ or edit/)"
                )
                for t in skip.empty_tasks
            ]
            return "; ".join(parts) if parts else "nothing to import"


def failure_reason(failure: AlbumFailure, cwd: Path) -> str:
    """
    Word why an album of a batch failed to import (plain text).

    A refusal or a filesystem error that stopped the import, or every part
    that failed after a completed import.
    """
    match failure.error:
        case None:
            return _partial_failure_reason(failure)
        case NoImportTasksError() | EmptyImageCaptureDirError() as refusal:
            return import_refusal(refusal, cwd)
        case MediaSourceClashError(clash=clash):
            return format_media_source_clash(clash)
        case SelectionCsvError(problem=problem):
            return format_selection_csv_problem(problem, cwd)
        case OSError(filename=str() | Path() as filename) as error:
            return (
                f"{error.strerror or type(error).__name__}: "
                f"{relative_path(Path(filename), cwd)}"
            )
        case error:
            return format_album_error(error)


def _partial_failure_reason(failure: AlbumFailure) -> str:
    """Join what failed after a completed import, in the order it ran."""
    return "; ".join(
        [
            *(
                [f"selection entries left behind: {', '.join(failure.unprocessed)}"]
                if failure.unprocessed
                else []
            ),
            *format_derived_failures(failure.jpeg_failures, failure.face_failures),
        ],
    )


def batch_summary(
    imported: int,
    skipped: int,
    failed: int = 0,
    *,
    dry_run: bool = False,
) -> str:
    """Return the closing tally of a batch import, worded for a *dry_run* too."""
    tally = (
        f"{imported} album(s) would be imported"
        if dry_run
        else f"Done. {imported} album(s) imported"
    )
    return f"\n{tally}, {failed} failed, {skipped} skipped."


def batch_failures(failures: Sequence[AlbumFailure], base: Path) -> str:
    """
    Report each album that failed, with its reason.

    The reason is what the batch loop swallowed previously; without it a run
    where every album failed was indistinguishable from one where every album
    was skipped.
    """
    return "\n".join(
        [
            "\nFailed albums:",
            *(
                indent(
                    f"{markup_escape(relative_path(failure.album_dir, base))}\n"
                    f"{indent(markup_escape(failure_reason(failure, base)))}",
                )
                for failure in failures
            ),
        ],
    )
