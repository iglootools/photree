"""The ``photree gallery init`` command."""

from pathlib import Path
from typing import Annotated

import typer

from photree.clihelpers.commands import changes_param, logged
from photree.clihelpers.console import err_console
from photree.clihelpers.options import DRY_RUN_OPTION
from photree.clihelpers.paths import expand_user_path
from photree.clihelpers.resolution import format_gallery_flag
from photree.clihelpers.runtime import runtime_of
from photree.common.fs import relative_path
from photree.common.output.formatting import format_dry_run, indent
from photree.foundation.gallery_metadata import LINK_MODE_DESCRIPTION
from photree.foundation.linking import LinkMode
from photree.gallery.cli.app import app
from photree.gallery.settings import (
    GalleryAlreadyInitializedError,
    gallery_metadata_path,
    init_gallery,
    plan_gallery_init,
)


@app.command("init")
@logged("gallery init", changes_param("gallery_dir"))
def init_cmd(
    ctx: typer.Context,
    gallery_dir: Annotated[
        Path,
        typer.Option(
            "--gallery-dir",
            "-g",
            help="Gallery root directory.",
            file_okay=False,
            callback=expand_user_path(exists=True, file_okay=False),
        ),
    ] = Path(),
    link_mode: Annotated[
        LinkMode,
        typer.Option(
            "--link-mode",
            help=LINK_MODE_DESCRIPTION,
        ),
    ] = LinkMode.HARDLINK,
    *,
    dry_run: DRY_RUN_OPTION = False,
) -> None:
    """Initialize gallery metadata (.photree/gallery.yaml)."""
    runtime = runtime_of(ctx)
    cwd = runtime.cwd()
    gallery_yaml = gallery_metadata_path(gallery_dir)
    try:
        (plan_gallery_init if dry_run else init_gallery)(
            gallery_dir,
            link_mode=link_mode,
        )
    except GalleryAlreadyInitializedError as exc:
        err_console.print(
            f"Gallery already initialized: {relative_path(exc.gallery_yaml, cwd)}\n"
            "Use 'photree gallery metadata set"
            f"{format_gallery_flag(gallery_dir, cwd)}' to change settings.",
            markup=False,
        )
        raise typer.Exit(code=1) from exc

    if dry_run:
        typer.echo(
            format_dry_run(
                f"Would create {relative_path(gallery_yaml, cwd)} "
                f"(link-mode: {link_mode})",
                dry_run=dry_run,
            ),
        )
        raise typer.Exit(code=0)

    is_cwd = gallery_dir.resolve() == cwd.resolve()
    gallery_flag = (
        "" if is_cwd else f' --gallery-dir "{relative_path(gallery_dir, cwd)}"'
    )
    next_steps = [
        f"photree gallery import -a <album-dir>{gallery_flag}",
        f"photree gallery check{gallery_flag}",
        f"photree gallery stats{gallery_flag}",
        f"photree gallery export --share-dir <share-dir>{gallery_flag}",
    ]
    typer.echo(
        "\n".join(
            [
                f"Created {relative_path(gallery_yaml, cwd)} (link-mode: {link_mode})",
                "",
                "Next steps:",
                *(indent(step) for step in next_steps),
            ],
        ),
    )
