"""The ``photree collection metadata set`` command."""

from pathlib import Path

import typer

from photree.clihelpers.commands import changes_param, logged
from photree.clihelpers.gallery_refresh import GalleryRefresh
from photree.clihelpers.options import DRY_RUN_OPTION, GALLERY_REFRESH_OPTION
from photree.clihelpers.runtime import runtime_of
from photree.clihelpers.usage import no_fields_error
from photree.collection.cli.metadata.app import app
from photree.collection.cli.options import (
    COLLECTION_DIR_OPTION,
    PERIOD_OPTION,
    THREAD_OPTION,
    era_settings_usage_error,
)
from photree.collection.era_settings import (
    EraSettingsError,
    plan_era_settings_update,
    update_era_settings,
)
from photree.collection.output import format_period
from photree.collection.store.protocol import COLLECTION_YAML, CollectionMetadata
from photree.common.fs import relative_path
from photree.common.output.formatting import format_dry_run, indent
from photree.foundation.layout import PHOTREE_DIR


def _periods(metadata: CollectionMetadata) -> str:
    return ", ".join(format_period(p) for p in metadata.periods or []) or "(none)"


def _format_changes(
    current: CollectionMetadata,
    updated: CollectionMetadata,
) -> list[str]:
    """Return a ``field: old -> new`` line (unindented) for each changed setting."""
    return [
        f"{field}: {old} -> {new}"
        for field, old, new in (
            ("thread", current.thread or "(none)", updated.thread),
            ("periods", _periods(current), _periods(updated)),
        )
        if old != new
    ]


@app.command("set")
@logged("collection metadata set", changes_param("collection_dir"))
def set_cmd(
    ctx: typer.Context,
    collection_dir: COLLECTION_DIR_OPTION = Path(),
    thread: THREAD_OPTION = None,
    period: PERIOD_OPTION = None,
    *,
    dry_run: DRY_RUN_OPTION = False,
    gallery_refresh: GALLERY_REFRESH_OPTION = True,
) -> None:
    """
    Set the thread and the periods of an era.

    The periods given replace all of the era's. The gallery holding it is then
    refreshed, which works out what the era holds.
    """
    periods = period or []
    if thread is None and not periods:
        raise no_fields_error(("--thread", "--period"))
    runtime = runtime_of(ctx)
    try:
        update = (plan_era_settings_update if dry_run else update_era_settings)(
            collection_dir,
            thread=thread,
            periods=periods,
        )
    except EraSettingsError as exc:
        raise era_settings_usage_error(exc) from exc
    changes = _format_changes(update.current, update.updated)
    if not changes:
        typer.echo("No changes: the metadata is already up to date.")
        return

    yaml_path = relative_path(
        collection_dir / PHOTREE_DIR / COLLECTION_YAML,
        runtime.cwd(),
    )
    verb = "Would update" if dry_run else "Updated"
    typer.echo(format_dry_run(f"{verb} {yaml_path}", dry_run=dry_run))
    typer.echo(indent("\n".join(changes)))
    GalleryRefresh(runtime, enabled=gallery_refresh, dry_run=dry_run).finish(
        [collection_dir],
    )
