"""The ``photree gallery rename-collection`` command."""

from pathlib import Path
from typing import Annotated

import typer

from photree.album.batch.batchcli.rename import (
    print_renames,
    rename_or_exit,
    require_no_collision,
)
from photree.clihelpers.commands import changes_param, logged
from photree.clihelpers.console import err_console
from photree.clihelpers.gallery_refresh import GalleryRefresh, managed_gallery_of
from photree.clihelpers.options import DRY_RUN_OPTION, GALLERY_REFRESH_OPTION
from photree.clihelpers.paths import expand_user_path
from photree.clihelpers.runtime import runtime_of
from photree.common.fs import relative_path
from photree.common.output.formatting import format_dry_run, indent
from photree.foundation.output import format_naming_issue
from photree.gallery.cli.app import app
from photree.gallery.collection_renaming import (
    CollectionRenameError,
    CollectionRenameErrorKind,
    keep_event,
    plan_collection_rename,
)


@app.command("rename-collection")
@logged("gallery rename-collection", changes_param("collection_dir"))
def rename_collection_cmd(
    ctx: typer.Context,
    title: Annotated[
        str,
        typer.Argument(help="New title, without the date, location or tags."),
    ],
    collection_dir: Annotated[
        Path,
        typer.Option(
            "--collection-dir",
            "-c",
            help="Collection directory, in a gallery.",
            file_okay=False,
            callback=expand_user_path(exists=True, file_okay=False),
        ),
    ],
    *,
    rename_albums: Annotated[
        bool,
        typer.Option(
            "--rename-albums",
            help=(
                "Also rename the event's albums whose series is its old title. "
                "Events only."
            ),
        ),
    ] = False,
    dry_run: DRY_RUN_OPTION = False,
    gallery_refresh: GALLERY_REFRESH_OPTION = True,
) -> None:
    """
    Give a collection another title, and keep its date, location and tags.

    With --rename-albums, the albums of an event that have its old title as
    their series, those of its nested events included, get the new title. Either
    every name is changed or none is. An event that gallery refresh keeps for a
    single album is yours from then on, and no longer follows the album's name.
    The gallery is then refreshed.
    """
    runtime = runtime_of(ctx)
    cwd = runtime.cwd()
    gallery_dir = managed_gallery_of(collection_dir)
    if gallery_dir is None:
        err_console.print(
            f"{relative_path(collection_dir, cwd)} is not in a gallery's collections/.",
            markup=False,
        )
        raise typer.Exit(code=1)
    try:
        plan = plan_collection_rename(
            gallery_dir,
            collection_dir,
            title,
            rename_albums=rename_albums,
        )
    except CollectionRenameError as exc:
        err_console.print(_format_error(exc, collection_dir, cwd), markup=False)
        raise typer.Exit(code=1) from exc

    if not plan.actions:
        typer.echo("It has that title already. Nothing to rename.")
        return
    print_renames(plan.actions, cwd)
    require_no_collision(plan.actions)
    if dry_run:
        typer.echo(
            format_dry_run(f"{len(plan.actions)} name(s) would change.", dry_run=True),
        )
    else:
        if plan.follows_its_album:
            keep_event(collection_dir)
        rename_or_exit(plan.actions, lambda _: gallery_dir, cwd)
        typer.echo(f"Changed {len(plan.actions)} name(s).")
    if plan.left_albums:
        typer.echo(
            f"{len(plan.left_albums)} album(s) keep the old title as their series. "
            "--rename-albums renames them too.",
        )
    GalleryRefresh(runtime, enabled=gallery_refresh, dry_run=dry_run).finish(
        [a.target for a in plan.actions],
    )


def _format_error(error: CollectionRenameError, collection_dir: Path, cwd: Path) -> str:
    match error.kind:
        case CollectionRenameErrorKind.NOT_A_COLLECTION:
            return (
                f"{relative_path(collection_dir, cwd)} is not a collection. Run "
                "'photree collection init' on it first."
            )
        case CollectionRenameErrorKind.NOT_AN_EVENT:
            return (
                "--rename-albums is for events: only their title is the series of "
                "their albums."
            )
        case CollectionRenameErrorKind.TITLE_NOT_KEPT:
            return (
                f'"{error.name}" would not be read back as a title: remove the date, '
                "' @ ' and '[...]' from it."
            )
        case CollectionRenameErrorKind.BAD_NAME:
            return "\n".join(
                [
                    f"The new name breaks the naming convention: {error.name}",
                    *(indent(format_naming_issue(issue)) for issue in error.issues),
                ],
            )
