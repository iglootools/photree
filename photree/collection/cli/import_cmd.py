"""The ``photree collection import`` command."""

from pathlib import Path
from typing import Annotated

import typer

from photree.clihelpers.commands import changes_param, logged
from photree.clihelpers.console import console, err_console
from photree.clihelpers.gallery_refresh import GalleryRefresh
from photree.clihelpers.options import (
    DRY_RUN_OPTION,
    GALLERY_DIR_OPTION,
    GALLERY_REFRESH_OPTION,
)
from photree.clihelpers.paths import expand_user_path
from photree.clihelpers.progress import run_with_spinner
from photree.clihelpers.resolution import resolve_gallery_or_exit
from photree.clihelpers.runtime import runtime_of
from photree.clihelpers.sysdeps import EXIF_DEPS, require_system_deps
from photree.collection.cli.app import app
from photree.collection.id import format_collection_external_id
from photree.collection.importer.import_members import (
    CollectionImportError,
    CollectionImportResult,
    carry_out_collection_import,
    plan_collection_import,
)
from photree.collection.importer.output import (
    format_import_error,
    format_member_counts,
    format_resolution_warning,
    format_result_errors,
    format_unreadable_warnings,
)
from photree.collection.member_resolution import scan_gallery
from photree.common.exif import ExifTagReader, exiftool_session
from photree.common.fs import relative_path
from photree.common.output.formatting import format_dry_run, indent


def _import(
    collection_dir: Path,
    gallery_dir: Path,
    *,
    dry_run: bool,
    exiftool: ExifTagReader | None,
) -> CollectionImportResult:
    plan = plan_collection_import(
        collection_dir,
        lambda: scan_gallery(gallery_dir),
        exiftool=exiftool,
    )
    return plan.result if dry_run else carry_out_collection_import(plan)


def _run_import(
    collection_dir: Path,
    gallery_dir: Path,
    *,
    dry_run: bool,
    exiftool: ExifTagReader | None,
    cwd: Path,
) -> CollectionImportResult:
    """Run the import behind a spinner, exiting on a collection-level error."""
    try:
        return run_with_spinner(
            "Resolving members...",
            lambda: _import(
                collection_dir,
                gallery_dir,
                dry_run=dry_run,
                exiftool=exiftool,
            ),
        )
    except CollectionImportError as exc:
        err_console.print(format_import_error(exc, cwd), markup=False)
        raise typer.Exit(code=1) from exc


def _print_result(result: CollectionImportResult, *, dry_run: bool, cwd: Path) -> None:
    for warning in format_unreadable_warnings(
        result.unreadable_albums,
        result.unreadable_collections,
        cwd,
    ):
        err_console.print(warning, markup=False)
    # markup=False: entries and paths are user text and may contain [brackets]
    # (e.g. a "[private]" tag) that Rich would otherwise swallow as markup.
    if not result.success:
        err_console.print("Import errors:")
        err_console.print(
            "\n".join(
                indent(f"- {line}") for line in format_result_errors(result, cwd)
            ),
            markup=False,
        )
        raise typer.Exit(code=1)

    for warning in result.warnings:
        console.print(indent(format_resolution_warning(warning)), markup=False)

    into = "Would import into" if dry_run else "Imported into"
    typer.echo(f"{into}: {relative_path(result.collection_dir, cwd)}")
    typer.echo(
        indent(
            "\n".join(
                [
                    (
                        "Collection: "
                        f"{format_collection_external_id(result.collection_id)}"
                    ),
                    *format_member_counts(result.members),
                ],
            ),
        ),
    )
    typer.echo(
        format_dry_run("\nNo changes made.", dry_run=True)
        if dry_run
        else "Import complete.",
    )


@app.command("import")
@logged("collection import", changes_param("collection_dir"))
def import_cmd(
    ctx: typer.Context,
    collection_dir: Annotated[
        Path,
        typer.Option(
            "--collection-dir",
            "-c",
            help="Collection directory (must be initialized).",
            file_okay=False,
            callback=expand_user_path(exists=True, file_okay=False),
        ),
    ] = Path(),
    gallery_dir: GALLERY_DIR_OPTION = None,
    *,
    dry_run: DRY_RUN_OPTION = False,
    gallery_refresh: GALLERY_REFRESH_OPTION = True,
) -> None:
    """
    Import members into a collection from to-import/ or to-import.csv.

    The gallery holding the collection is then refreshed.
    """
    runtime = runtime_of(ctx)
    cwd = runtime.cwd()
    which = runtime.which
    # Selection entries are resolved to media items by EXIF timestamp.
    require_system_deps(EXIF_DEPS, which=which)

    resolved_gallery = resolve_gallery_or_exit(gallery_dir, cwd=cwd)
    with exiftool_session(which=which) as exiftool:
        result = _run_import(
            collection_dir,
            resolved_gallery,
            dry_run=dry_run,
            exiftool=exiftool,
            cwd=cwd,
        )
    _print_result(result, dry_run=dry_run, cwd=cwd)
    GalleryRefresh(runtime, enabled=gallery_refresh, dry_run=dry_run).finish(
        [collection_dir],
    )
