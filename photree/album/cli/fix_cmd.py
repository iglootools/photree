"""The ``photree album fix`` command."""

from pathlib import Path
from typing import Annotated

import typer

from photree.album import fix as album_fixes
from photree.album.cli.app import app
from photree.album.cli.media_source_conflict import exit_on_media_source_conflict
from photree.album.fix import (
    FixValidationError,
    MissingArchiveError,
    RmUpstreamRebuildNeededError,
    RmUpstreamRefusedError,
)
from photree.album.fix.output import format_fix_result
from photree.album.id import format_album_external_id
from photree.album.store.album_id import (
    AlbumIdAction,
    AlbumIdResult,
    assign_album_id,
    plan_album_id_assignment,
)
from photree.clihelpers.commands import changes_param, logged
from photree.clihelpers.console import err_console
from photree.clihelpers.gallery_refresh import AlbumState, GalleryRefresh
from photree.clihelpers.options import (
    DRY_RUN_OPTION,
    FORCE_OPTION,
    GALLERY_REFRESH_OPTION,
    RM_ORPHAN_OPTION,
    RM_UPSTREAM_OPTION,
)
from photree.clihelpers.paths import expand_user_path
from photree.clihelpers.runtime import runtime_of
from photree.clihelpers.usage import invalid_fix_error
from photree.common.fs import relative_path
from photree.common.output.formatting import format_dry_run, format_flags


@app.command("fix")
@logged("album fix", changes_param("album_dir"))
def fix_cmd(
    ctx: typer.Context,
    album_dir: Annotated[
        Path,
        typer.Option(
            "--album-dir",
            "-a",
            help="Album directory to fix.",
            file_okay=False,
            callback=expand_user_path(exists=True, file_okay=False),
        ),
    ] = Path(),
    *,
    fix_id: Annotated[
        bool,
        typer.Option(
            "--id",
            help="Generate missing album ID (.photree/album.yaml).",
        ),
    ] = False,
    new_id: Annotated[
        bool,
        typer.Option(
            "--new-id",
            help="Regenerate album ID (replaces existing ID).",
        ),
    ] = False,
    rm_upstream: RM_UPSTREAM_OPTION = False,
    rm_orphan: RM_ORPHAN_OPTION = False,
    force: FORCE_OPTION = False,
    dry_run: DRY_RUN_OPTION = False,
    gallery_refresh: GALLERY_REFRESH_OPTION = True,
) -> None:
    """
    Fix album issues. Works on all media source types (iOS + std).

    --id: Generates a missing album ID in .photree/album.yaml. Skips
    albums that already have an ID.

    --new-id: Regenerates the album ID, replacing any existing one.

    --rm-upstream: Propagates deletions from browsing directories to
    upstream directories. A missing browsing directory, or an empty
    {name}-jpg/, is never taken as "everything was deleted"; a run that
    would delete every item of an archive is refused unless --force. A
    browsing directory whose last refresh failed or was interrupted
    is refused even with --force: run 'photree album refresh' first.

    --rm-orphan: Deletes edited and main files whose key has no
    corresponding original file in orig-img/ or orig-vid/.

    An album in a gallery that lost files is then refreshed, and its gallery
    is refreshed after any fix.
    """
    try:
        album_fixes.validate_fix_flags(
            fix_id=fix_id,
            new_id=new_id,
            rm_upstream=rm_upstream,
            rm_orphan=rm_orphan,
        )
    except FixValidationError as exc:
        raise invalid_fix_error(exc, command="album fix") from exc

    runtime = runtime_of(ctx)
    galleries = GalleryRefresh.prepare(
        runtime,
        [album_dir],
        enabled=gallery_refresh,
        dry_run=dry_run,
        leaves=AlbumState.STALE if rm_upstream or rm_orphan else AlbumState.FRESH,
    )

    id_changed = (fix_id or new_id) and _fix_album_id(
        album_dir,
        new_id=new_id,
        dry_run=dry_run,
    )
    files_changed = (rm_upstream or rm_orphan) and _run_archive_fixes(
        album_dir,
        rm_upstream=rm_upstream,
        rm_orphan=rm_orphan,
        force=force,
        dry_run=dry_run,
        cwd=runtime.cwd(),
    )
    if id_changed or files_changed:
        galleries.finish([album_dir])


def _fix_album_id(album_dir: Path, *, new_id: bool, dry_run: bool) -> bool:
    """Give the album its ID; return whether one was written, or would be."""
    # A corrupt album.yaml raises InvalidMetadataError here (reported by the
    # CLI entry point) instead of being treated as missing.
    result = (
        plan_album_id_assignment(album_dir, replace=new_id).result()
        if dry_run
        else assign_album_id(album_dir, replace=new_id)
    )
    match result:
        case AlbumIdResult(action=AlbumIdAction.KEEP, album_id=str() as existing_id):
            typer.echo(
                f"Album already has an ID: {format_album_external_id(existing_id)}",
            )
        case AlbumIdResult(album_id=str() as album_id):
            typer.echo(f"Generated album ID: {format_album_external_id(album_id)}")
        case _:
            typer.echo(format_dry_run("Would generate album ID.", dry_run=True))
    return result.action is not AlbumIdAction.KEEP


def _run_archive_fixes(
    album_dir: Path,
    *,
    rm_upstream: bool,
    rm_orphan: bool,
    force: bool,
    dry_run: bool,
    cwd: Path,
) -> bool:
    """Run the file fixes; return whether any file was removed, or would be."""
    with exit_on_media_source_conflict(cwd):
        try:
            plan = album_fixes.plan_fix(
                album_dir,
                rm_upstream_flag=rm_upstream,
                rm_orphan_flag=rm_orphan,
                force=force,
            )
            result = (
                plan.result() if dry_run else album_fixes.carry_out_fix(album_dir, plan)
            )
        except RmUpstreamRefusedError as exc:
            err_console.print(
                f"Refusing to delete all {exc.key_count} {exc.kind} of media source "
                f'"{exc.media_source}": its browsable directory looks emptied.',
                markup=False,
            )
            retry_flags = format_flags(
                [("--rm-orphan", rm_orphan), ("--dry-run", dry_run)],
            )
            err_console.print(
                "If that deletion is intended, run 'photree album fix --rm-upstream "
                f"--force{retry_flags} --album-dir "
                f'"{relative_path(album_dir, cwd)}"\'.',
                markup=False,
            )
            raise typer.Exit(code=1) from exc
        except RmUpstreamRebuildNeededError as exc:
            _print_rebuild_needed(exc, album_dir, cwd)
            raise typer.Exit(code=1) from exc
        except MissingArchiveError as exc:
            err_console.print(
                f"Archive directory {exc.archive_dir} does not exist in "
                f"{relative_path(exc.album_dir, cwd)}; archive-dependent fixes "
                "cannot run without it.",
                markup=False,
            )
            raise typer.Exit(code=1) from exc

    for line in format_fix_result(result, dry_run=dry_run):
        typer.echo(line)
    return result.changed


def _print_rebuild_needed(
    exc: RmUpstreamRebuildNeededError,
    album_dir: Path,
    cwd: Path,
) -> None:
    if exc.directories == exc.unsupported:
        err_console.print(
            "Refusing to propagate deletions from media source "
            f'"{exc.media_source}": '
            f"{', '.join(f'{d}/' for d in exc.unsupported)} lacks the JPEGs of images "
            "that the image engine does not support, which are not deletions.\n"
            "Refresh the album on a Mac, or with a later release of photree, then "
            "try again.",
            markup=False,
        )
        return
    dirs = ", ".join(f"{d}/" for d in exc.directories)
    err_console.print(
        f'Refusing to propagate deletions from media source "{exc.media_source}": '
        f"the last refresh failed or was interrupted while writing {dirs}, so the "
        "files missing there are not deletions.",
        markup=False,
    )
    err_console.print(
        f"Run 'photree album refresh --album-dir \"{relative_path(album_dir, cwd)}\"' "
        "first, then delete again any file it restores that you meant to remove.",
        markup=False,
    )
