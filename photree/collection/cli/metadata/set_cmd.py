"""The ``photree collection metadata set`` command."""

from pathlib import Path
from typing import Annotated

import typer

from photree.clihelpers.choices import kebab_choice
from photree.clihelpers.commands import changes_param, logged
from photree.clihelpers.console import err_console
from photree.clihelpers.options import DRY_RUN_OPTION
from photree.clihelpers.runtime import runtime_of
from photree.clihelpers.usage import no_fields_error, usage_error
from photree.collection.cli.metadata.app import app
from photree.collection.cli.options import COLLECTION_DIR_OPTION
from photree.collection.output import format_invalid_collection_config
from photree.collection.settings import (
    CollectionSettingsError,
    CollectionSettingsErrorKind,
    plan_collection_settings_update,
    update_collection_settings,
)
from photree.collection.store.protocol import (
    COLLECTION_YAML,
    CollectionLifecycle,
    CollectionMembers,
    CollectionMetadata,
    CollectionStrategy,
)
from photree.common.fs import relative_path
from photree.common.kebab import kebab
from photree.common.output.formatting import format_dry_run, indent
from photree.foundation.layout import PHOTREE_DIR


def _exit_on_settings_error(
    exc: CollectionSettingsError,
    cwd: Path,
) -> typer.Exit:
    """
    Print why the settings were refused, and return the exit to raise.

    An invalid combination is a usage error (exit 2), as in ``collection
    init``: the options asked for it.
    """
    collection_dir = exc.collection_dir
    match exc.kind:
        case CollectionSettingsErrorKind.NO_METADATA:
            yaml_path = relative_path(
                collection_dir / PHOTREE_DIR / COLLECTION_YAML,
                cwd,
            )
            err_console.print(
                f"No collection metadata found: {yaml_path}\n"
                "Run 'photree collection init --collection-dir "
                f'"{relative_path(collection_dir, cwd)}"\' to initialize.',
                markup=False,
            )
            return typer.Exit(code=1)
        case CollectionSettingsErrorKind.INVALID_CONFIG:
            plan = exc.plan
            message = (
                format_invalid_collection_config(
                    plan.members,
                    plan.lifecycle,
                    plan.strategy,
                )
                if plan is not None
                else "invalid combination of members, lifecycle and strategy"
            )
            return usage_error(message, markup=False)
        case CollectionSettingsErrorKind.DROPS_MEDIA:
            problem = _drop_problem(
                collection_dir,
                exc.dropped_images,
                exc.dropped_videos,
                cwd,
            )
            err_console.print(
                f"{problem}\nRe-run with --force to switch to smart anyway.",
                markup=False,
            )
            return typer.Exit(code=1)


def _drop_problem(collection_dir: Path, images: int, videos: int, cwd: Path) -> str:
    return (
        f"{relative_path(collection_dir, cwd)} has {images} image(s) and "
        f"{videos} video(s): a smart collection holds only albums and "
        "collections, so the next 'photree gallery refresh' drops them."
    )


def _format_changes(
    current: CollectionMetadata,
    updated: CollectionMetadata,
    inferred: frozenset[str],
) -> list[str]:
    """
    Return a ``field: old -> new`` line (unindented) for each changed setting.

    A value inferred from ``--lifecycle`` rather than given says so.
    """
    return [
        f"{field}: {kebab(old)} -> {kebab(new)}"
        + (" (inferred from --lifecycle)" if field in inferred else "")
        for field, old, new in (
            ("members", current.members, updated.members),
            ("lifecycle", current.lifecycle, updated.lifecycle),
            ("strategy", current.strategy, updated.strategy),
        )
        if old != new
    ]


@app.command("set")
@logged("collection metadata set", changes_param("collection_dir"))
def set_cmd(
    ctx: typer.Context,
    collection_dir: COLLECTION_DIR_OPTION = Path(),
    members: Annotated[
        CollectionMembers | None,
        typer.Option(
            "--members",
            help="How members are determined: smart (auto by date range) or manual.",
        ),
    ] = None,
    lifecycle: Annotated[
        CollectionLifecycle | None,
        typer.Option(
            "--lifecycle",
            help=(
                "How the collection is managed: explicit (user) "
                "or implicit (from album series). Converting infers the "
                "members and strategy not given: smart and album-series for "
                "implicit, manual and import for explicit, keeping the "
                "current members."
            ),
        ),
    ] = None,
    strategy: Annotated[
        CollectionStrategy | None,
        typer.Option(
            "--strategy",
            **kebab_choice(CollectionStrategy),
            help=(
                "Rule for member selection: import, "
                "date-range, album-series, or chapter."
            ),
        ),
    ] = None,
    *,
    force: Annotated[
        bool,
        typer.Option(
            "--force",
            help=(
                "Switch a collection holding images or videos to smart members, "
                "which the next 'gallery refresh' drops."
            ),
        ),
    ] = False,
    dry_run: DRY_RUN_OPTION = False,
) -> None:
    """Update collection metadata fields."""
    if members is None and lifecycle is None and strategy is None:
        raise no_fields_error(("--members", "--lifecycle", "--strategy"))

    cwd = runtime_of(ctx).cwd()
    try:
        update = (
            plan_collection_settings_update if dry_run else update_collection_settings
        )(
            collection_dir,
            members=members,
            lifecycle=lifecycle,
            strategy=strategy,
            force=force,
        )
    except CollectionSettingsError as exc:
        raise _exit_on_settings_error(exc, cwd) from exc
    if not update.changed:
        typer.echo("No changes — metadata is already up to date.")
        raise typer.Exit(code=0)
    if update.dropped_images or update.dropped_videos:
        problem = _drop_problem(
            collection_dir,
            update.dropped_images,
            update.dropped_videos,
            cwd,
        )
        err_console.print(f"warning: {problem}", markup=False)

    yaml_path = relative_path(collection_dir / PHOTREE_DIR / COLLECTION_YAML, cwd)
    verb = "Would update" if dry_run else "Updated"
    typer.echo(format_dry_run(f"{verb} {yaml_path}", dry_run=dry_run))
    typer.echo(
        indent(
            "\n".join(
                _format_changes(update.current, update.updated, update.plan.inferred),
            ),
        ),
    )
