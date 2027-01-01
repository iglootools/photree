"""The ``photree collection init`` command."""

from pathlib import Path

import typer

from photree.clihelpers.commands import changes_param, logged
from photree.clihelpers.console import err_console
from photree.clihelpers.gallery_refresh import GalleryRefresh
from photree.clihelpers.options import DRY_RUN_OPTION, GALLERY_REFRESH_OPTION
from photree.clihelpers.runtime import runtime_of
from photree.collection.cli.app import app
from photree.collection.cli.options import (
    ACTIVITY_OPTION,
    AND_ACTIVITY_OPTION,
    COLLECTION_DIR_OPTION,
    ERA_OPTION,
    EXCLUDE_ACTIVITY_OPTION,
    EXCLUDE_ERA_OPTION,
    GROUP_OPTION,
    GROUP_PEOPLE_AT_LEAST_OPTION,
    OF_OPTION,
    OF_PERIOD_OPTION,
    PEOPLE_AT_LEAST_OPTION,
    PERIOD_OPTION,
    REGION_OPTION,
    SUGGESTION_WORD_OPTION,
    THREAD_OPTION,
    require_known_groups,
    require_known_regions,
    settings_usage_error,
    to_activities,
    to_era_ids,
    to_region_ids,
)
from photree.collection.id import format_collection_external_id
from photree.collection.init import (
    CollectionAlreadyInitializedError,
    CollectionWithoutKindError,
    InvalidCollectionNameError,
    ThemeInsideThemeError,
    ThemeWithoutCategoryError,
    init_collection,
    plan_collection_init,
)
from photree.collection.output import format_without_category, format_without_kind
from photree.collection.settings import (
    GivenSettings,
    ListEdit,
    SettingsError,
    load_subject,
)
from photree.collection.store.protocol import COLLECTION_YAML
from photree.common.fs import relative_path
from photree.common.output.formatting import format_dry_run, indent
from photree.foundation.gallery_metadata import resolve_name_rules
from photree.foundation.layout import PHOTREE_DIR
from photree.foundation.output import format_naming_issue


@app.command("init")
@logged("collection init", changes_param("collection_dir"))
def init_cmd(
    ctx: typer.Context,
    collection_dir: COLLECTION_DIR_OPTION = Path(),
    *,
    thread: THREAD_OPTION = None,
    period: PERIOD_OPTION = None,
    activity: ACTIVITY_OPTION = None,
    region: REGION_OPTION = None,
    and_activity: AND_ACTIVITY_OPTION = None,
    exclude_activity: EXCLUDE_ACTIVITY_OPTION = None,
    era: ERA_OPTION = None,
    exclude_era: EXCLUDE_ERA_OPTION = None,
    people_at_least: PEOPLE_AT_LEAST_OPTION = None,
    group: GROUP_OPTION = None,
    group_people_at_least: GROUP_PEOPLE_AT_LEAST_OPTION = None,
    suggestion_word: SUGGESTION_WORD_OPTION = None,
    of: OF_OPTION = None,
    of_period: OF_PERIOD_OPTION = None,
    dry_run: DRY_RUN_OPTION = False,
    gallery_refresh: GALLERY_REFRESH_OPTION = True,
) -> None:
    """
    Initialize collection metadata (.photree/collection.yaml).

    The directory the collection is in sets its kind: collections/events/,
    collections/eras/, collections/themes/ or collections/selections/. A theme
    goes in the directory of its category there, such as People/, which 'photree
    gallery refresh' creates, or in a folder inside it. An era needs a thread and
    at least one period, and a theme something to look for: an activity, a
    region, a number of people or a group of them. An event may have activities, and
    a selection may be of another collection. The gallery holding the collection is
    then refreshed.
    """
    runtime = runtime_of(ctx)
    cwd = runtime.cwd()
    collection_yaml = relative_path(collection_dir / PHOTREE_DIR / COLLECTION_YAML, cwd)

    require_known_regions(collection_dir, to_region_ids(region))
    require_known_groups(collection_dir, group or ())
    try:
        metadata = (plan_collection_init if dry_run else init_collection)(
            collection_dir,
            settings=GivenSettings(
                thread=thread,
                periods=period or (),
                activities=to_activities(activity),
                regions=to_region_ids(region),
                and_activity_edit=ListEdit(to_activities(and_activity)),
                excluded_activity_edit=ListEdit(to_activities(exclude_activity)),
                era_edit=ListEdit(to_era_ids(era)),
                excluded_era_edit=ListEdit(to_era_ids(exclude_era)),
                people_at_least=people_at_least,
                group_edit=ListEdit(tuple(group or ())),
                group_people_at_least=group_people_at_least,
                suggestion_words=suggestion_word or (),
                subject=load_subject(of, of_period),
            ),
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
    except SettingsError as exc:
        raise settings_usage_error(exc) from exc
    except (
        CollectionWithoutKindError,
        ThemeInsideThemeError,
        ThemeWithoutCategoryError,
    ) as exc:
        err_console.print(_format_misplaced(exc, cwd), markup=False)
        raise typer.Exit(code=1) from exc

    if dry_run:
        typer.echo(format_dry_run(f"Would create {collection_yaml}", dry_run=dry_run))
    else:
        typer.echo(f"Created {collection_yaml}")
        typer.echo(f"Collection ID: {format_collection_external_id(metadata.id)}")
    GalleryRefresh(runtime, enabled=gallery_refresh, dry_run=dry_run).finish(
        [collection_dir],
    )


def _format_misplaced(
    error: CollectionWithoutKindError
    | ThemeInsideThemeError
    | ThemeWithoutCategoryError,
    cwd: Path,
) -> str:
    match error:
        case CollectionWithoutKindError():
            return format_without_kind(error.collection_dir, cwd)
        case ThemeWithoutCategoryError():
            return format_without_category(error.theme_dir, cwd)
        case ThemeInsideThemeError():
            return (
                f"{relative_path(error.theme_dir, cwd)} is inside the theme "
                f"{error.outer_dir.name}. A theme holds no other: group both in a "
                "folder that is no theme."
            )
