"""The ``photree gallery show`` command."""

import typer

from photree.album.store.album_discovery import discover_gallery_albums
from photree.clihelpers.options import GALLERY_DIR_OPTION
from photree.clihelpers.resolution import resolve_gallery_or_exit
from photree.clihelpers.runtime import runtime_of
from photree.common.fs import relative_path
from photree.common.output.formatting import indent
from photree.foundation.gallery_metadata import GALLERY_YAML, load_gallery_metadata
from photree.foundation.layout import PHOTREE_DIR
from photree.foundation.output import format_replacements
from photree.gallery.cli.app import app


@app.command("show")
def show_cmd(
    ctx: typer.Context,
    gallery_dir: GALLERY_DIR_OPTION = None,
) -> None:
    """Display gallery metadata."""
    runtime = runtime_of(ctx)
    cwd = runtime.cwd()
    resolved = resolve_gallery_or_exit(gallery_dir, cwd=cwd)
    metadata = load_gallery_metadata(resolved / PHOTREE_DIR / GALLERY_YAML)
    albums = discover_gallery_albums(resolved)

    typer.echo(
        "\n".join(
            [
                f"Gallery: {relative_path(resolved, cwd)}",
                indent(f"link-mode: {metadata.link_mode}"),
                *(
                    indent(f"{field}: {format_replacements(replacements)}")
                    for field, replacements in (
                        ("name-replacements", metadata.name_replacements),
                        ("location-replacements", metadata.location_replacements),
                    )
                    if replacements
                ),
                indent(f"albums: {len(albums)}"),
            ],
        ),
    )
