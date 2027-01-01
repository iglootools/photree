"""The ``photree albums init`` command."""

import typer

from photree.album.batch.batchcli.init import run_batch_init
from photree.album.batch.batchcli.resolution import resolve_init_batch_albums
from photree.album.batch.cli.app import app
from photree.album.batch.cli.options import ALBUM_DIR_OPTION, DIR_OPTION
from photree.album.store.album_discovery import discover_potential_albums
from photree.clihelpers.commands import changes_batch, logged
from photree.clihelpers.options import DRY_RUN_OPTION, GALLERY_REFRESH_OPTION
from photree.clihelpers.runtime import runtime_of


@app.command("init")
@logged("albums init", changes_batch(lambda d: discover_potential_albums(d)[0]))
def init_cmd(
    ctx: typer.Context,
    base_dir: DIR_OPTION = None,
    album_dirs: ALBUM_DIR_OPTION = None,
    *,
    dry_run: DRY_RUN_OPTION = False,
    gallery_refresh: GALLERY_REFRESH_OPTION = True,
) -> None:
    """
    Initialize album metadata (.photree/album.yaml) for multiple albums.

    Albums that already have an ID are skipped and keep it, so re-running
    init over a directory initializes only the albums added since.
    """
    runtime = runtime_of(ctx)
    cwd = runtime.cwd()
    albums, display_base = resolve_init_batch_albums(base_dir, album_dirs, cwd=cwd)
    run_batch_init(
        albums,
        display_base,
        dry_run=dry_run,
        refresh_gallery=gallery_refresh,
        runtime=runtime,
    )
