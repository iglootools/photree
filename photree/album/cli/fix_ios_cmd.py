"""The ``photree album fix-ios`` command."""

from pathlib import Path
from typing import Annotated

import typer

from photree.album.cli.app import app
from photree.album.cli.media_source_conflict import exit_on_media_source_conflict
from photree.album.fix.ios import (
    FixIosValidationError,
    MiscategorizedMoveConflictError,
    carry_out_fix_ios,
    plan_fix_ios,
    validate_fix_flags,
)
from photree.album.fix.ios.output import format_fix_ios_result
from photree.clihelpers.commands import changes_param, logged
from photree.clihelpers.console import err_console
from photree.clihelpers.gallery_refresh import AlbumState, GalleryRefresh
from photree.clihelpers.options import (
    DRY_RUN_OPTION,
    GALLERY_REFRESH_OPTION,
    MV_MISCATEGORIZED_OPTION,
    PREFER_HIGHER_QUALITY_OPTION,
    RM_MISCATEGORIZED_OPTION,
    RM_MISCATEGORIZED_SAFE_OPTION,
    RM_ORPHAN_SIDECAR_OPTION,
)
from photree.clihelpers.paths import expand_user_path
from photree.clihelpers.runtime import runtime_of
from photree.clihelpers.usage import invalid_fix_error
from photree.common.fs import relative_path


@app.command("fix-ios")
@logged("album fix-ios", changes_param("album_dir"))
def fix_ios_cmd(
    ctx: typer.Context,
    album_dir: Annotated[
        Path,
        typer.Option(
            "--album-dir",
            "-a",
            help="iOS album directory to fix.",
            file_okay=False,
            callback=expand_user_path(exists=True, file_okay=False),
        ),
    ] = Path(),
    *,
    prefer_higher_quality_when_dups: PREFER_HIGHER_QUALITY_OPTION = False,
    rm_orphan_sidecar: RM_ORPHAN_SIDECAR_OPTION = False,
    rm_miscategorized: RM_MISCATEGORIZED_OPTION = False,
    rm_miscategorized_safe: RM_MISCATEGORIZED_SAFE_OPTION = False,
    mv_miscategorized: MV_MISCATEGORIZED_OPTION = False,
    dry_run: DRY_RUN_OPTION = False,
    gallery_refresh: GALLERY_REFRESH_OPTION = True,
) -> None:
    """
    Fix iOS-specific album issues. At least one fix flag must be specified.

    Available fixes:

    --rm-orphan-sidecar: Deletes AAE sidecar files in orig-img/,
    edit-img/, orig-vid/, and edit-vid/ that have no matching
    media file.

    --prefer-higher-quality-when-dups: When multiple format variants exist for the
    same image number (e.g. DNG + HEIC, or HEIC + JPG), deletes the lower-quality
    file from all image subdirectories. Priority: DNG > HEIC > JPG/PNG.

    --rm-miscategorized: Deletes files that are in the wrong directory
    (e.g. edited files in orig-img/ or original files in edit-img/).

    --rm-miscategorized-safe: Like --rm-miscategorized, but only deletes
    a miscategorized file if it already exists in the correct directory.
    Safe to run when you're unsure whether the file was copied or moved.

    --mv-miscategorized: Moves files to the correct directory instead of
    deleting them (e.g. edited files from orig-img/ to edit-img/).

    An album in a gallery is refreshed after a fix, and its gallery with it.
    """
    flags = {
        "rm_orphan_sidecar": rm_orphan_sidecar,
        "prefer_higher_quality_when_dups": prefer_higher_quality_when_dups,
        "rm_miscategorized": rm_miscategorized,
        "rm_miscategorized_safe": rm_miscategorized_safe,
        "mv_miscategorized": mv_miscategorized,
    }
    try:
        validate_fix_flags(**flags)
    except FixIosValidationError as exc:
        raise invalid_fix_error(exc, command="album fix-ios") from exc

    runtime = runtime_of(ctx)
    cwd = runtime.cwd()
    galleries = GalleryRefresh.prepare(
        runtime,
        [album_dir],
        enabled=gallery_refresh,
        dry_run=dry_run,
        leaves=AlbumState.STALE,
    )
    with exit_on_media_source_conflict(cwd):
        try:
            plan = plan_fix_ios(album_dir, **flags)
            result = plan.result() if dry_run else carry_out_fix_ios(album_dir, plan)
        except MiscategorizedMoveConflictError as exc:
            _report_move_conflict(exc, relative_path(album_dir, cwd))
            raise typer.Exit(code=1) from exc

    if result.no_ios_media_sources:
        err_console.print(
            "No iOS media sources found. fix-ios only supports iOS albums; "
            "run 'photree album fix --help' for fixes that apply to all sources.",
        )
        raise typer.Exit(code=1)

    for line in format_fix_ios_result(result, dry_run=dry_run):
        typer.echo(line)
    if result.changed:
        galleries.finish([album_dir])


def _report_move_conflict(exc: MiscategorizedMoveConflictError, album: Path) -> None:
    err_console.print(
        f"--mv-miscategorized would overwrite {len(exc.conflicts)} file(s) "
        f"already in {exc.target_dir}: {', '.join(exc.conflicts)}",
        markup=False,
    )
    err_console.print(
        "Run 'photree album fix-ios --rm-miscategorized-safe --album-dir "
        f'"{album}"\' to drop those duplicates.',
        markup=False,
    )
