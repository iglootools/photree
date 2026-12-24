"""The ``photree gallery fix`` command."""

from typing import Annotated

import typer

from photree.album.fix import FixValidationError, validate_fix_flags
from photree.albums.batchcli.fix import run_batch_fix
from photree.albums.batchcli.resolution import resolve_gallery_albums
from photree.clihelpers.gallery_refresh import GalleryRefresh
from photree.clihelpers.options import (
    DRY_RUN_OPTION,
    FORCE_OPTION,
    GALLERY_DIR_OPTION,
    GALLERY_REFRESH_OPTION,
    RM_ORPHAN_OPTION,
    RM_UPSTREAM_OPTION,
)
from photree.clihelpers.resolution import resolve_gallery_or_exit
from photree.clihelpers.runtime import runtime_of
from photree.clihelpers.usage import invalid_fix_error
from photree.gallery.cli.app import app


@app.command("fix")
def fix_cmd(
    ctx: typer.Context,
    gallery_dir: GALLERY_DIR_OPTION = None,
    *,
    fix_id: Annotated[
        bool,
        typer.Option("--id", help="Generate missing album IDs (.photree/album.yaml)."),
    ] = False,
    rm_upstream: RM_UPSTREAM_OPTION = False,
    rm_orphan: RM_ORPHAN_OPTION = False,
    force: FORCE_OPTION = False,
    dry_run: DRY_RUN_OPTION = False,
    gallery_refresh: GALLERY_REFRESH_OPTION = True,
) -> None:
    """
    Fix all albums in the gallery, then refresh what changed.

    To give albums new IDs, name them: 'photree albums fix --new-id --album-dir
    <album>'. A gallery-wide --new-id would orphan every collection and face
    reference.
    """
    runtime = runtime_of(ctx)
    cwd = runtime.cwd()
    try:
        validate_fix_flags(
            fix_id=fix_id,
            rm_upstream=rm_upstream,
            rm_orphan=rm_orphan,
        )
    except FixValidationError as exc:
        raise invalid_fix_error(exc, command="gallery fix") from exc

    resolved = resolve_gallery_or_exit(gallery_dir, cwd=cwd)
    albums, display_base = resolve_gallery_albums(resolved)

    galleries = GalleryRefresh(
        runtime,
        enabled=gallery_refresh,
        dry_run=dry_run,
        refresh_albums=rm_upstream or rm_orphan,
    )
    galleries.require_deps(albums)
    run_batch_fix(
        albums,
        display_base,
        fix_id=fix_id,
        rm_upstream=rm_upstream,
        rm_orphan=rm_orphan,
        dry_run=dry_run,
        force=force,
        cwd=cwd,
        gallery_refresh=galleries,
    )
