"""The ``photree albums rename-from-csv`` command."""

from pathlib import Path
from typing import Annotated

import typer

from photree.album.store.album_discovery import discover_albums
from photree.albums.batchcli.rename import run_batch_rename_from_csv
from photree.albums.batchcli.resolution import resolve_check_batch_albums
from photree.albums.cli.app import app
from photree.albums.cli.options import ALBUM_DIR_OPTION, DIR_OPTION
from photree.albums.index import AlbumIndex, MissingAlbumIdError, build_album_index
from photree.albums.output import (
    format_duplicate_ids_report,
    format_missing_ids_report,
)
from photree.clihelpers.commands import changes_batch, logged
from photree.clihelpers.console import err_console
from photree.clihelpers.options import DRY_RUN_OPTION, GALLERY_REFRESH_OPTION
from photree.clihelpers.paths import expand_user_path
from photree.clihelpers.runtime import runtime_of
from photree.foundation.gallery_metadata import (
    GalleryNotFoundError,
    resolve_gallery_dir,
)


@app.command("rename-from-csv")
@logged("albums rename-from-csv", changes_batch(discover_albums))
def rename_from_csv_cmd(
    ctx: typer.Context,
    csv_file: Annotated[
        Path,
        typer.Argument(
            help="CSV with desired album state (from list --output csv, edited).",
            dir_okay=False,
            callback=expand_user_path(exists=True, dir_okay=False),
        ),
    ],
    base_dir: DIR_OPTION = None,
    album_dirs: ALBUM_DIR_OPTION = None,
    *,
    dry_run: DRY_RUN_OPTION = False,
    gallery_refresh: GALLERY_REFRESH_OPTION = True,
) -> None:
    """
    Rename albums from a CSV file (from list --output csv, edited).

    Uses the album ID to look up each album, then compares the
    current series, title, and location against the CSV values. Only albums
    where a mutable field changed are renamed. Immutable fields (date, part,
    tags) are preserved from the current on-disk album name.

    The CSV needs the id, series, title and location columns; other columns
    are ignored. A missing column, an album ID on more than one row, or a
    field that would not read back from the new name (one holding '/', ' - ',
    ' @ ' or a '[tag]') stops the run before anything is renamed, as does an
    album an interrupted run left in its staging area.
    """
    runtime = runtime_of(ctx)
    cwd = runtime.cwd()
    albums, _ = resolve_check_batch_albums(base_dir, album_dirs, cwd=cwd)
    index = _build_index_or_exit(albums, cwd)
    run_batch_rename_from_csv(
        index.id_to_path,
        csv_file,
        staging_root_fn=_staging_root,
        dry_run=dry_run,
        refresh_gallery=gallery_refresh,
        runtime=runtime,
    )


def _staging_root(album_dir: Path) -> Path:
    """
    Return the directory whose staging area a rename moves *album_dir* through.

    Its gallery, so the albums of a gallery are staged in one place whichever
    command renames them; outside any gallery, the directory it is renamed in.
    """
    try:
        return resolve_gallery_dir(None, start_dir=album_dir)
    except GalleryNotFoundError:
        return album_dir.parent


def _build_index_or_exit(albums: list[Path], cwd: Path) -> AlbumIndex:
    """Index albums by ID, exiting with a fix suggestion on missing/duplicate IDs."""
    try:
        index = build_album_index(albums)
    except MissingAlbumIdError as exc:
        err_console.print(
            format_missing_ids_report(exc.albums, "photree albums fix --id", cwd),
            markup=False,
        )
        raise typer.Exit(code=1) from exc
    if index.duplicates:
        err_console.print(
            format_duplicate_ids_report(index.duplicates, cwd),
            markup=False,
        )
        raise typer.Exit(code=1)
    return index
