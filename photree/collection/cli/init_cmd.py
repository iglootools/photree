"""The ``photree collection init`` command."""

from pathlib import Path
from typing import Annotated

import typer

from photree.album.output import format_naming_issue
from photree.clihelpers.choices import kebab_choice
from photree.clihelpers.commands import changes_param, logged
from photree.clihelpers.console import err_console
from photree.clihelpers.gallery_refresh import GalleryRefresh
from photree.clihelpers.options import DRY_RUN_OPTION, GALLERY_REFRESH_OPTION
from photree.clihelpers.runtime import runtime_of
from photree.clihelpers.usage import usage_error
from photree.collection.cli.app import app
from photree.collection.cli.options import COLLECTION_DIR_OPTION
from photree.collection.id import format_collection_external_id
from photree.collection.init import (
    CollectionAlreadyInitializedError,
    InvalidCollectionNameError,
    init_collection,
    plan_collection_init,
)
from photree.collection.output import format_invalid_collection_config
from photree.collection.store.protocol import (
    COLLECTION_YAML,
    CollectionLifecycle,
    CollectionMembers,
    CollectionStrategy,
    default_strategy,
    is_valid_collection_config,
)
from photree.common.fs import relative_path
from photree.common.kebab import kebab
from photree.common.output.formatting import format_dry_run, indent
from photree.foundation.gallery_metadata import resolve_name_rules
from photree.foundation.layout import PHOTREE_DIR


@app.command("init")
@logged("collection init", changes_param("collection_dir"))
def init_cmd(
    ctx: typer.Context,
    collection_dir: COLLECTION_DIR_OPTION = Path(),
    members: Annotated[
        CollectionMembers,
        typer.Option(
            "--members",
            help="How members are determined: smart (auto by date range) or manual.",
        ),
    ] = CollectionMembers.MANUAL,
    lifecycle: Annotated[
        CollectionLifecycle,
        typer.Option(
            "--lifecycle",
            help=(
                "How the collection is managed: explicit (user) "
                "or implicit (from album series)."
            ),
        ),
    ] = CollectionLifecycle.EXPLICIT,
    strategy: Annotated[
        CollectionStrategy | None,
        typer.Option(
            "--strategy",
            **kebab_choice(CollectionStrategy),
            help=(
                "Rule for member selection: import, "
                "date-range, album-series, or chapter. "
                "Default: import for manual members, date-range for smart "
                "ones, album-series for an implicit collection."
            ),
            show_default=False,
        ),
    ] = None,
    *,
    dry_run: DRY_RUN_OPTION = False,
    gallery_refresh: GALLERY_REFRESH_OPTION = True,
) -> None:
    """
    Initialize collection metadata (.photree/collection.yaml).

    The gallery holding the collection is then refreshed, which fills a smart
    collection. Not for an implicit one: a refresh deletes it when no album
    series matches it.
    """
    runtime = runtime_of(ctx)
    cwd = runtime.cwd()
    collection_yaml = relative_path(collection_dir / PHOTREE_DIR / COLLECTION_YAML, cwd)
    resolved_strategy = (
        strategy if strategy is not None else default_strategy(members, lifecycle)
    )

    if not is_valid_collection_config(members, lifecycle, resolved_strategy):
        raise usage_error(
            format_invalid_collection_config(members, lifecycle, resolved_strategy),
            markup=False,
        )

    try:
        metadata = (plan_collection_init if dry_run else init_collection)(
            collection_dir,
            members=members,
            lifecycle=lifecycle,
            strategy=resolved_strategy,
            name_rules=resolve_name_rules(collection_dir),
        )
    except CollectionAlreadyInitializedError as exc:
        err_console.print(
            "Collection already initialized: "
            f"{format_collection_external_id(exc.existing_id)}\n"
            f"{indent(str(collection_yaml))}\n"
            "Run 'photree collection metadata set --collection-dir "
            f'"{relative_path(collection_dir, cwd)}"\' to change settings.',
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

    if dry_run:
        typer.echo(format_dry_run(f"Would create {collection_yaml}", dry_run=dry_run))
    else:
        typer.echo(f"Created {collection_yaml}")
        typer.echo(f"Collection ID: {format_collection_external_id(metadata.id)}")
    typer.echo(
        indent(
            f"members: {members}\nlifecycle: {lifecycle}\n"
            f"strategy: {kebab(resolved_strategy)}",
        ),
    )
    GalleryRefresh(
        runtime,
        # A refresh deletes an implicit collection no album series matches: the
        # user runs it once the albums are named.
        enabled=gallery_refresh and lifecycle is not CollectionLifecycle.IMPLICIT,
        dry_run=dry_run,
    ).finish([collection_dir])
