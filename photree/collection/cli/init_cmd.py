"""The ``photree collection init`` command."""

from pathlib import Path

import typer

from photree.album.output import format_naming_issue
from photree.clihelpers.commands import changes_param, logged
from photree.clihelpers.console import err_console
from photree.clihelpers.gallery_refresh import GalleryRefresh
from photree.clihelpers.options import DRY_RUN_OPTION, GALLERY_REFRESH_OPTION
from photree.clihelpers.runtime import runtime_of
from photree.collection.cli.app import app
from photree.collection.cli.options import (
    COLLECTION_DIR_OPTION,
    PERIOD_OPTION,
    THREAD_OPTION,
    era_settings_usage_error,
)
from photree.collection.era_settings import (
    EraSettingsError,
    EraSettingsErrorKind,
    build_era_settings,
)
from photree.collection.id import format_collection_external_id
from photree.collection.init import (
    CollectionAlreadyInitializedError,
    CollectionWithoutKindError,
    EraSettingsMismatchError,
    InvalidCollectionNameError,
    init_collection,
    plan_collection_init,
)
from photree.collection.output import format_without_kind
from photree.collection.store.protocol import COLLECTION_YAML, CollectionKind
from photree.common.fs import relative_path
from photree.common.output.formatting import format_dry_run, indent
from photree.foundation.gallery_metadata import resolve_name_rules
from photree.foundation.layout import PHOTREE_DIR


@app.command("init")
@logged("collection init", changes_param("collection_dir"))
def init_cmd(
    ctx: typer.Context,
    collection_dir: COLLECTION_DIR_OPTION = Path(),
    thread: THREAD_OPTION = None,
    period: PERIOD_OPTION = None,
    *,
    dry_run: DRY_RUN_OPTION = False,
    gallery_refresh: GALLERY_REFRESH_OPTION = True,
) -> None:
    """
    Initialize collection metadata (.photree/collection.yaml).

    The directory the collection is in sets its kind: collections/events/,
    collections/eras/ or collections/selections/. An era needs a thread and at
    least one period. The gallery holding the collection is then refreshed.
    """
    runtime = runtime_of(ctx)
    periods = period or []
    cwd = runtime.cwd()
    collection_yaml = relative_path(collection_dir / PHOTREE_DIR / COLLECTION_YAML, cwd)

    try:
        era = (
            build_era_settings(thread, periods)
            if thread is not None or periods
            else None
        )
    except EraSettingsError as exc:
        raise era_settings_usage_error(exc) from exc
    try:
        metadata = (plan_collection_init if dry_run else init_collection)(
            collection_dir,
            era=era,
            name_rules=resolve_name_rules(collection_dir),
        )
    except CollectionAlreadyInitializedError as exc:
        err_console.print(
            "Collection already initialized: "
            f"{format_collection_external_id(exc.existing_id)}\n"
            f"{indent(str(collection_yaml))}",
            markup=False,
        )
        raise typer.Exit(code=1) from exc
    except InvalidCollectionNameError as exc:
        err_console.print(
            "\n".join(
                [
                    (
                        "Collection name breaks the naming convention: "
                        f"{relative_path(exc.collection_dir, cwd)}"
                    ),
                    *(indent(format_naming_issue(i)) for i in exc.issues),
                    (
                        "Rename the collection directory, then run "
                        "'photree collection init' again."
                    ),
                ],
            ),
            markup=False,
        )
        raise typer.Exit(code=1) from exc
    except EraSettingsMismatchError as exc:
        raise era_settings_usage_error(
            EraSettingsError(
                EraSettingsErrorKind.INCOMPLETE
                if exc.kind is CollectionKind.ERA
                else EraSettingsErrorKind.NOT_AN_ERA,
            ),
        ) from exc
    except CollectionWithoutKindError as exc:
        err_console.print(
            format_without_kind(exc.collection_dir, cwd),
            markup=False,
        )
        raise typer.Exit(code=1) from exc

    if dry_run:
        typer.echo(format_dry_run(f"Would create {collection_yaml}", dry_run=dry_run))
    else:
        typer.echo(f"Created {collection_yaml}")
        typer.echo(f"Collection ID: {format_collection_external_id(metadata.id)}")
    GalleryRefresh(runtime, enabled=gallery_refresh, dry_run=dry_run).finish(
        [collection_dir],
    )
