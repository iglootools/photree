"""
Rendering shared by every batch operation.

Domain-specific rendering belongs with its domain (``album/check/output.py``,
``album/fix/output.py``, …). What lives here is the part that is the same
whatever the operation: how a failed item and its follow-up command read.

Both helpers return Rich markup with user text (paths, reasons) escaped, so
an album tagged ``[private]`` is printed as-is instead of being swallowed as
a markup tag.
"""

from collections.abc import Callable, Iterable, Sequence
from pathlib import Path

import typer

from photree.album.batch.cmd_handler import BatchFailure
from photree.album.batch.output.step import format_step_error, format_step_error_labels
from photree.clihelpers.console import err_console
from photree.clihelpers.gallery_refresh import GalleryRefresh
from photree.clihelpers.progress import BatchProgressBar
from photree.common.fs import relative_path
from photree.common.output.formatting import format_flags, indent, markup_escape


def batch_failures_report(failures: Iterable[BatchFailure], base: Path) -> str:
    """Format each failed album with the reason it failed."""
    return "\n".join(
        [
            "\nFailed albums:",
            *(
                indent(f"{markup_escape(relative_path(f.album_dir, base))}\n")
                + indent(markup_escape(format_step_error(f.error)), 2)
                for f in failures
            ),
        ],
    )


def on_step_end(
    progress: BatchProgressBar,
) -> Callable[[str, Exception | None], None]:
    """
    Return the ``on_end`` callback that draws an album step's end on *progress*.

    The handler passes the error the step raised, or ``None``; this words it.
    """

    def on_end(name: str, error: Exception | None) -> None:
        progress.on_end(
            name,
            success=error is None,
            error_labels=() if error is None else format_step_error_labels(error),
        )

    return on_end


def investigate_commands(
    command: str,
    albums: Iterable[Path],
    base: Path,
    *,
    extra_flags: str = "",
) -> str:
    """
    Copy-pasteable commands for reproducing the failures.

    One single-album command per failure, to investigate it alone, and, when
    more than one album failed, one ``photree albums`` command that retries
    them all, so a large batch can be re-run on its failures only.

    *command* is the verb the ``album`` and ``albums`` groups share
    (``check``, ``fix``, ``refresh``, …), with the same options in both.
    Paths are relative to *base* so the suggestion runs as printed.
    """
    shown = [f'"{relative_path(album_dir, base)}"' for album_dir in albums]
    retry_all = (
        [
            "\nTo retry them all:",
            indent(
                markup_escape(
                    f"photree albums {command} "
                    + " ".join(f"-a {path}" for path in shown)
                    + extra_flags,
                ),
            ),
        ]
        if len(shown) > 1
        else []
    )
    return "\n".join(
        [
            "\nTo investigate failures:",
            *(
                indent(
                    markup_escape(
                        f"photree album {command} --album-dir {path}{extra_flags}",
                    ),
                )
                for path in shown
            ),
            *retry_all,
        ],
    )


def album_reports_block(reports: Iterable[tuple[str, str]]) -> str:
    """Per-album detail blocks emitted by the fix operations."""
    return "\n".join(f"{name}:\n{report}" for name, report in reports)


def exit_with_failures(
    failures: Sequence[BatchFailure],
    command: str,
    base: Path,
    *,
    extra_flags: str,
) -> None:
    """
    Print each failure with its reason and a retry command, then exit 1.

    *extra_flags* repeats the run's own options on the retry command
    (:func:`~photree.common.output.formatting.format_flags`), so a retry copied
    from a ``--dry-run`` stays a dry run; it is required so that no caller
    forgets them. Does nothing when there are no failures.
    """
    if failures:
        err_console.print(batch_failures_report(failures, base))
        err_console.print(
            investigate_commands(
                command,
                [f.album_dir for f in failures],
                base,
                extra_flags=extra_flags,
            ),
        )
        raise typer.Exit(code=1)


def finish_batch(
    failures: Sequence[BatchFailure],
    command: str,
    base: Path,
    *,
    extra_flags: str,
    changed: Sequence[Path],
    gallery_refresh: GalleryRefresh | None,
) -> None:
    """
    Refresh the galleries of the *changed* albums, report *failures*, exit 1 on any.

    The galleries are refreshed even when some albums failed: the others did
    change. *gallery_refresh* is ``None`` for ``gallery refresh`` and
    ``cluster-faces``, whose album refresh is a step of their own work.
    """
    refreshed = gallery_refresh is None or gallery_refresh.run(changed)
    skipped = gallery_refresh is not None and not gallery_refresh.enabled
    exit_with_failures(
        failures,
        command,
        base,
        extra_flags=extra_flags + format_flags([("--no-gallery-refresh", skipped)]),
    )
    if not refreshed:
        raise typer.Exit(code=1)


def announce_albums(
    albums: Sequence[Path],
    display_base: Path | None,
    *,
    noun: str = "album",
) -> bool:
    """
    Say how many albums the batch holds, or that it holds none.

    Returns whether there is anything to do. The count is printed only for a
    scanned batch (*display_base* set), where it is not already obvious.
    """
    if not albums:
        typer.echo(f"\nNo {noun}s found.")
    elif display_base is not None:
        typer.echo(f"\nFound {len(albums)} {noun}(s).\n")
    return bool(albums)


def exit_if_no_albums(
    albums: Sequence[Path],
    display_base: Path | None,
    *,
    noun: str = "album",
) -> None:
    """Exit 0 ("nothing to do") on an empty batch, else announce its size."""
    if not announce_albums(albums, display_base, noun=noun):
        raise typer.Exit(code=0)
