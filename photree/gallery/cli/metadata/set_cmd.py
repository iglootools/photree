"""The ``photree gallery metadata set`` command."""

from collections.abc import Callable
from typing import Annotated

import typer

from photree.clihelpers.commands import changes_gallery, logged
from photree.clihelpers.options import (
    DRY_RUN_OPTION,
    GALLERY_DIR_OPTION,
    GALLERY_LINK_MODE_OPTION,
)
from photree.clihelpers.resolution import resolve_gallery_or_exit
from photree.clihelpers.runtime import runtime_of
from photree.clihelpers.usage import no_fields_error
from photree.common.fs import relative_path
from photree.common.output.formatting import format_dry_run, indent
from photree.foundation.gallery_metadata import GalleryMetadata
from photree.gallery.cli.face_ops import require_valid_threshold
from photree.gallery.cli.metadata.app import app
from photree.gallery.settings import (
    gallery_metadata_path,
    plan_gallery_settings_update,
    update_gallery_settings,
)


@app.command("set")
@logged("gallery metadata set", changes_gallery)
def set_cmd(
    ctx: typer.Context,
    gallery_dir: GALLERY_DIR_OPTION = None,
    link_mode: GALLERY_LINK_MODE_OPTION = None,
    faces_enabled: Annotated[
        bool | None,
        typer.Option(
            "--faces-enabled/--no-faces-enabled",
            help=(
                "Enable or disable face detection and clustering when refresh "
                "and import build an album's derived data. detect-faces and "
                "cluster-faces still run when asked."
            ),
        ),
    ] = None,
    face_cluster_threshold: Annotated[
        float | None,
        typer.Option(
            "--face-cluster-threshold",
            help="Cosine distance threshold for face clustering (0.0-1.0).",
        ),
    ] = None,
    *,
    dry_run: DRY_RUN_OPTION = False,
) -> None:
    """Update gallery metadata fields."""
    runtime = runtime_of(ctx)
    cwd = runtime.cwd()
    if link_mode is None and faces_enabled is None and face_cluster_threshold is None:
        raise no_fields_error(
            ("--link-mode", "--faces-enabled", "--face-cluster-threshold"),
        )
    require_valid_threshold(face_cluster_threshold, "--face-cluster-threshold")

    resolved = resolve_gallery_or_exit(gallery_dir, cwd=cwd)
    update = (plan_gallery_settings_update if dry_run else update_gallery_settings)(
        resolved,
        link_mode=link_mode,
        faces_enabled=faces_enabled,
        face_cluster_threshold=face_cluster_threshold,
    )
    if not update.changed:
        typer.echo("No changes — metadata is already up to date.")
        raise typer.Exit(code=0)

    verb = "Would update" if dry_run else "Updated"
    typer.echo(
        "\n".join(
            [
                format_dry_run(
                    f"{verb} {relative_path(gallery_metadata_path(resolved), cwd)}",
                    dry_run=dry_run,
                ),
                *(
                    indent(line)
                    for line in _changed_fields(update.current, update.updated)
                ),
            ],
        ),
    )


_FIELDS: tuple[tuple[str, Callable[[GalleryMetadata], object]], ...] = (
    ("link-mode", lambda m: m.link_mode),
    ("faces-enabled", lambda m: m.faces_enabled),
    ("face-cluster-threshold", lambda m: m.face_cluster_threshold),
)


def _changed_fields(before: GalleryMetadata, after: GalleryMetadata) -> list[str]:
    """``<field>: <old> -> <new>`` for every field that changed."""
    return [
        f"{label}: {get(before)} -> {get(after)}"
        for label, get in _FIELDS
        if get(before) != get(after)
    ]
