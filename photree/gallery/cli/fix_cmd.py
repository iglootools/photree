"""The ``photree gallery fix`` command."""

from typing import Annotated

import typer

from photree.album.batch.batchcli.fix import run_batch_fix
from photree.album.batch.batchcli.normalize import (
    require_only_normalize_names,
    run_normalize_names,
)
from photree.album.batch.batchcli.resolution import resolve_gallery_albums
from photree.album.fix import FixValidationError, validate_fix_flags
from photree.clihelpers.commands import changes_gallery, logged
from photree.clihelpers.options import (
    DRY_RUN_OPTION,
    FORCE_OPTION,
    GALLERY_DIR_OPTION,
    GALLERY_REFRESH_OPTION,
    NORMALIZE_NAMES_OPTION,
    RM_ORPHAN_OPTION,
    RM_UPSTREAM_OPTION,
)
from photree.clihelpers.resolution import resolve_gallery_or_exit
from photree.clihelpers.runtime import runtime_of
from photree.clihelpers.usage import invalid_fix_error
from photree.gallery.cli.app import app
from photree.gallery.names import plan_gallery_names


@app.command("fix")
@logged("gallery fix", changes_gallery)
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
    normalize_names: NORMALIZE_NAMES_OPTION = False,
    force: FORCE_OPTION = False,
    dry_run: DRY_RUN_OPTION = False,
    gallery_refresh: GALLERY_REFRESH_OPTION = True,
) -> None:
    """
    Fix all albums in the gallery, then refresh what changed.

    To give albums new IDs, name them: 'photree albums fix --new-id --album-dir
    <album>'. A gallery-wide --new-id would orphan every collection and face
    reference.

    --normalize-names renames the collections too, so an event keeps the name
    of its albums' series. Either every name is changed or none is.
    """
    runtime = runtime_of(ctx)
    cwd = runtime.cwd()
    if normalize_names:
        require_only_normalize_names(other_fixes=fix_id or rm_upstream or rm_orphan)
        resolved = resolve_gallery_or_exit(gallery_dir, cwd=cwd)
        run_normalize_names(
            plan_gallery_names(resolved),
            staging_root_fn=lambda _: resolved,
            dry_run=dry_run,
            refresh_gallery=gallery_refresh,
            runtime=runtime,
        )
        return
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

    run_batch_fix(
        albums,
        display_base,
        fix_id=fix_id,
        rm_upstream=rm_upstream,
        rm_orphan=rm_orphan,
        dry_run=dry_run,
        force=force,
        refresh_gallery=gallery_refresh,
        runtime=runtime,
    )
