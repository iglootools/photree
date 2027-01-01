"""The ``photree albums fix`` command."""

from pathlib import Path
from typing import Annotated

import typer

from photree.album.batch.batchcli.fix import run_batch_fix
from photree.album.batch.batchcli.normalize import (
    require_only_normalize_names,
    run_normalize_names,
)
from photree.album.batch.batchcli.rename import staging_root
from photree.album.batch.batchcli.resolution import resolve_check_batch_albums
from photree.album.batch.cli.app import app
from photree.album.batch.cli.options import ALBUM_DIR_OPTION, DIR_OPTION
from photree.album.batch.renamer import plan_normalized_names
from photree.album.fix import FixValidationError, validate_fix_flags
from photree.album.naming import normalize_album_name
from photree.album.store.album_discovery import discover_albums
from photree.clihelpers.commands import Changes, Params, changes_batch, logged
from photree.clihelpers.options import (
    DRY_RUN_OPTION,
    FORCE_OPTION,
    GALLERY_REFRESH_OPTION,
    NORMALIZE_NAMES_OPTION,
    RM_ORPHAN_OPTION,
    RM_UPSTREAM_OPTION,
)
from photree.clihelpers.runtime import runtime_of
from photree.clihelpers.usage import invalid_fix_error, usage_error
from photree.foundation.gallery_metadata import resolve_name_rules

_NEW_ID_NEEDS_ALBUM_DIRS = (
    "--new-id needs the albums named with --album-dir: a new ID orphans every "
    "collection and face reference to the album, so it never runs on a scan.\n"
    "Run 'photree albums fix --new-id --album-dir <album>' for each album that "
    "needs a new ID."
)


def _changes(params: Params, cwd: Path) -> Changes:
    renames = params["normalize_names"]
    return changes_batch(discover_albums, renames=renames)(params, cwd)


@app.command("fix")
@logged("albums fix", _changes)
def fix_cmd(
    ctx: typer.Context,
    base_dir: DIR_OPTION = None,
    album_dirs: ALBUM_DIR_OPTION = None,
    *,
    fix_id: Annotated[
        bool,
        typer.Option("--id", help="Generate missing album IDs (.photree/album.yaml)."),
    ] = False,
    new_id: Annotated[
        bool,
        typer.Option(
            "--new-id",
            help=(
                "Regenerate the IDs of the albums named with --album-dir "
                "(replaces existing IDs). Refused on a --dir scan."
            ),
        ),
    ] = False,
    rm_upstream: RM_UPSTREAM_OPTION = False,
    rm_orphan: RM_ORPHAN_OPTION = False,
    normalize_names: NORMALIZE_NAMES_OPTION = False,
    force: FORCE_OPTION = False,
    dry_run: DRY_RUN_OPTION = False,
    gallery_refresh: GALLERY_REFRESH_OPTION = True,
) -> None:
    """
    Fix all albums under a directory or from an explicit list.

    --new-id runs only on albums named with --album-dir: a new ID orphans every
    collection and face reference to the album, so it never applies to every
    album a scan finds.

    --normalize-names leaves collections alone: for the albums of a gallery, run
    'photree gallery fix --normalize-names'.
    """
    runtime = runtime_of(ctx)
    cwd = runtime.cwd()
    if normalize_names:
        require_only_normalize_names(
            other_fixes=fix_id or new_id or rm_upstream or rm_orphan,
        )
        albums, _ = resolve_check_batch_albums(base_dir, album_dirs, cwd=cwd)
        run_normalize_names(
            plan_normalized_names(
                [album.resolve() for album in albums],
                lambda d: normalize_album_name(d.name, resolve_name_rules(d)),
            ),
            staging_root_fn=staging_root,
            dry_run=dry_run,
            refresh_gallery=gallery_refresh,
            runtime=runtime,
        )
        return
    try:
        validate_fix_flags(
            fix_id=fix_id,
            new_id=new_id,
            rm_upstream=rm_upstream,
            rm_orphan=rm_orphan,
        )
    except FixValidationError as exc:
        raise invalid_fix_error(exc, command="albums fix") from exc
    if new_id and (album_dirs is None or len(album_dirs) == 0):
        raise usage_error(_NEW_ID_NEEDS_ALBUM_DIRS, markup=False)

    albums, display_base = resolve_check_batch_albums(base_dir, album_dirs, cwd=cwd)

    run_batch_fix(
        albums,
        display_base,
        fix_id=fix_id,
        new_id=new_id,
        rm_upstream=rm_upstream,
        rm_orphan=rm_orphan,
        dry_run=dry_run,
        force=force,
        refresh_gallery=gallery_refresh,
        runtime=runtime,
    )
