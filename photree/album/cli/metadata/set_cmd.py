"""The ``photree album metadata set`` command."""

from pathlib import Path
from typing import Annotated

import typer

from photree.album.cli.metadata.app import app
from photree.album.cli.metadata.edit_ops import (
    ALBUM_DIR_OPTION,
    make_edit,
    require_album,
)
from photree.album.curating import CuratedEdit
from photree.album.store.curated import AlbumKind
from photree.clihelpers.choices import kebab_choice
from photree.clihelpers.commands import changes_param, logged
from photree.clihelpers.options import DRY_RUN_OPTION, GALLERY_REFRESH_OPTION
from photree.clihelpers.runtime import runtime_of
from photree.clihelpers.usage import no_fields_error, usage_error
from photree.foundation.activity import Activity


@app.command("set")
@logged("album metadata set", changes_param("album_dir"))
def set_cmd(
    ctx: typer.Context,
    album_dir: ALBUM_DIR_OPTION = Path(),
    *,
    kind: Annotated[
        AlbumKind | None,
        typer.Option(
            "--kind",
            help=(
                "What the album is: event for something that happened, as an album "
                "is when nothing is said, or miscellaneous for pictures only kept "
                "together, which get no event."
            ),
            **kebab_choice(AlbumKind),
        ),
    ] = None,
    add_activity: Annotated[
        list[str] | None,
        typer.Option(
            "--add-activity",
            help=(
                "Activity to add, such as hiking (repeatable). The themes that look "
                "for it show the album."
            ),
        ),
    ] = None,
    remove_activity: Annotated[
        list[str] | None,
        typer.Option("--remove-activity", help="Activity to remove (repeatable)."),
    ] = None,
    dry_run: DRY_RUN_OPTION = False,
    gallery_refresh: GALLERY_REFRESH_OPTION = True,
) -> None:
    """
    Set the kind of an album, and add or remove activities.

    They are written in its .photree/curated/, whose other lines and comments
    stay as they are. The gallery holding the album is then refreshed.
    """
    added = [Activity(a.strip()) for a in add_activity or ()]
    removed = [Activity(a.strip()) for a in remove_activity or ()]
    if kind is None and not added and not removed:
        raise no_fields_error(("--kind", "--add-activity", "--remove-activity"))
    if not all((*added, *removed)):
        msg = "An activity cannot be empty."
        raise usage_error(msg)
    runtime = runtime_of(ctx)
    require_album(album_dir, runtime.cwd())
    make_edit(
        album_dir,
        CuratedEdit(kind, added, removed),
        dry_run=dry_run,
        gallery_refresh=gallery_refresh,
        runtime=runtime,
    )
