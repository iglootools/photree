"""The ``photree albums merge`` command."""

from pathlib import Path
from typing import Annotated

import typer

from photree.album.regroup.merge import carry_out_album_merge, plan_album_merge
from photree.album.regroup.output import (
    format_merge,
    format_refresh_suggestions,
    format_regroup_error,
    format_updated_collections,
)
from photree.album.regroup.rules import RegroupError
from photree.albums.cli.app import app
from photree.clihelpers.commands import changes_regrouped, logged
from photree.clihelpers.console import err_console
from photree.clihelpers.gallery_refresh import (
    AlbumState,
    GalleryRefresh,
    managed_gallery_of,
)
from photree.clihelpers.options import DRY_RUN_OPTION, GALLERY_REFRESH_OPTION
from photree.clihelpers.paths import expand_user_paths
from photree.clihelpers.runtime import CollectionsUpdate, runtime_of
from photree.clihelpers.usage import too_few_albums_error
from photree.common.output.formatting import format_dry_run

_MIN_ALBUMS = 2


@app.command("merge")
@logged("albums merge", changes_regrouped("album_dirs"))
def merge_cmd(
    ctx: typer.Context,
    album_dirs: Annotated[
        list[Path] | None,
        typer.Option(
            "--album-dir",
            "-a",
            help="Album to merge (repeat for each); the first one is kept.",
            file_okay=False,
            callback=expand_user_paths(exists=True, file_okay=False),
        ),
    ] = None,
    *,
    dry_run: DRY_RUN_OPTION = False,
    gallery_refresh: GALLERY_REFRESH_OPTION = True,
) -> None:
    """
    Merge albums into the first one listed, and delete the others.

    Every album is named explicitly: unlike the other albums commands, this one
    scans no directory. The first keeps its ID, series, title and location, and
    its date is extended to cover them all. Albums of one day keep a part number
    only while the day has other albums.

    Media keep their IDs, and in a gallery the manual collections listing a merged
    album list the first instead. Albums holding the same photo, or files that
    belong to no media source, are refused.
    """
    if album_dirs is None or len(album_dirs) < _MIN_ALBUMS:
        raise too_few_albums_error()
    runtime = runtime_of(ctx)
    cwd = runtime.cwd()
    albums = [d.resolve() for d in album_dirs]
    galleries = GalleryRefresh.prepare(
        runtime,
        albums,
        enabled=gallery_refresh,
        dry_run=dry_run,
        leaves=AlbumState.STALE,
    )
    try:
        plan = plan_album_merge(albums, gallery_of=managed_gallery_of)
    except RegroupError as exc:
        err_console.print(format_regroup_error(exc, cwd), markup=False)
        raise typer.Exit(code=1) from exc

    gallery_dir = managed_gallery_of(plan.album_dir)
    collections = (
        runtime.plan_collections_update(
            gallery_dir,
            {album.album_id: (plan.album_id,) for album in plan.merged},
        )
        if gallery_dir is not None
        else CollectionsUpdate()
    )
    if not dry_run:
        carry_out_album_merge(plan)
        collections.carry_out()
    typer.echo(
        format_dry_run(format_merge(plan, cwd, dry_run=dry_run), dry_run=dry_run),
    )
    if collections.collections:
        typer.echo(
            format_dry_run(
                format_updated_collections(
                    collections.collections,
                    cwd,
                    dry_run=dry_run,
                ),
                dry_run=dry_run,
            ),
        )
    if gallery_dir is None and not dry_run:
        typer.echo(format_refresh_suggestions([plan.target], cwd))
    galleries.finish([plan.album_dir if dry_run else plan.target])
