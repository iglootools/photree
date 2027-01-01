"""The ``photree collection metadata set`` command."""

from collections.abc import Sequence
from pathlib import Path

import typer

from photree.clihelpers.commands import changes_param, logged
from photree.clihelpers.gallery_refresh import GalleryRefresh
from photree.clihelpers.options import DRY_RUN_OPTION, GALLERY_REFRESH_OPTION
from photree.clihelpers.runtime import runtime_of
from photree.clihelpers.usage import no_fields_error
from photree.collection.cli.metadata.app import app
from photree.collection.cli.options import (
    ACTIVITY_OPTION,
    ADD_ACTIVITY_OPTION,
    ADD_REGION_OPTION,
    ADD_SUGGESTION_WORD_OPTION,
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
    REMOVE_ACTIVITY_OPTION,
    REMOVE_AND_ACTIVITY_OPTION,
    REMOVE_ERA_OPTION,
    REMOVE_GROUP_OPTION,
    REMOVE_REGION_OPTION,
    REMOVE_SUGGESTION_WORD_OPTION,
    SUGGESTION_WORD_OPTION,
    THREAD_OPTION,
    UNEXCLUDE_ACTIVITY_OPTION,
    UNEXCLUDE_ERA_OPTION,
    require_known_groups,
    require_known_regions,
    settings_usage_error,
    to_activities,
    to_era_ids,
    to_region_ids,
)
from photree.collection.output import format_era_ids, format_period, format_subject
from photree.collection.settings import (
    NO_SETTINGS,
    GivenSettings,
    ListEdit,
    SettingsError,
    load_subject,
    plan_settings_update,
    update_settings,
)
from photree.collection.store.protocol import (
    COLLECTION_YAML,
    CollectionMetadata,
    ThemeSuggestions,
)
from photree.common.fs import relative_path
from photree.common.output.formatting import format_dry_run, indent
from photree.foundation.layout import PHOTREE_DIR


def _joined(values: Sequence[str]) -> str:
    return ", ".join(values) or "(none)"


def _periods(metadata: CollectionMetadata) -> str:
    return _joined([format_period(p) for p in metadata.periods or []])


def _activities(metadata: CollectionMetadata) -> str:
    """Return the activities of an event, or those a theme looks for."""
    return _joined((metadata.filter or metadata).activities or [])


def _regions(metadata: CollectionMetadata) -> str:
    return _joined(metadata.filter.regions if metadata.filter is not None else [])


def _and_activities(metadata: CollectionMetadata) -> str:
    return _joined(
        metadata.filter.and_activities if metadata.filter is not None else [],
    )


def _excluded(metadata: CollectionMetadata) -> str:
    return _joined(
        metadata.filter.excluded_activities if metadata.filter is not None else [],
    )


def _eras(metadata: CollectionMetadata) -> str:
    return _joined(format_era_ids(metadata.filter.eras if metadata.filter else []))


def _excluded_eras(metadata: CollectionMetadata) -> str:
    return _joined(
        format_era_ids(metadata.filter.excluded_eras if metadata.filter else []),
    )


def _people(metadata: CollectionMetadata) -> str:
    wanted = metadata.filter.people_at_least if metadata.filter is not None else None
    return str(wanted) if wanted is not None else "(any)"


def _groups(metadata: CollectionMetadata) -> str:
    return _joined(metadata.filter.groups if metadata.filter is not None else [])


def _group_people(metadata: CollectionMetadata) -> str:
    return str((metadata.filter and metadata.filter.group_people_at_least) or 1)


def _format_changes(
    current: CollectionMetadata,
    updated: CollectionMetadata,
) -> list[str]:
    """Return a ``field: old -> new`` line (unindented) for each changed setting."""
    suggestions = [m.suggestions or ThemeSuggestions() for m in (current, updated)]
    return [
        f"{field}: {old} -> {new}"
        for field, old, new in (
            ("thread", current.thread or "(none)", updated.thread or "(none)"),
            ("periods", _periods(current), _periods(updated)),
            ("activities", _activities(current), _activities(updated)),
            ("and activities", _and_activities(current), _and_activities(updated)),
            ("regions", _regions(current), _regions(updated)),
            ("excluded activities", _excluded(current), _excluded(updated)),
            ("eras", _eras(current), _eras(updated)),
            ("excluded eras", _excluded_eras(current), _excluded_eras(updated)),
            ("people at least", _people(current), _people(updated)),
            ("groups", _groups(current), _groups(updated)),
            (
                "people of the groups at least",
                _group_people(current),
                _group_people(updated),
            ),
            ("suggestion words", *(_joined(s.words) for s in suggestions)),
            ("of", format_subject(current.of), format_subject(updated.of)),
        )
        if old != new
    ]


@app.command("set")
@logged("collection metadata set", changes_param("collection_dir"))
def set_cmd(
    ctx: typer.Context,
    collection_dir: COLLECTION_DIR_OPTION = Path(),
    *,
    thread: THREAD_OPTION = None,
    period: PERIOD_OPTION = None,
    activity: ACTIVITY_OPTION = None,
    add_activity: ADD_ACTIVITY_OPTION = None,
    remove_activity: REMOVE_ACTIVITY_OPTION = None,
    region: REGION_OPTION = None,
    add_region: ADD_REGION_OPTION = None,
    remove_region: REMOVE_REGION_OPTION = None,
    and_activity: AND_ACTIVITY_OPTION = None,
    remove_and_activity: REMOVE_AND_ACTIVITY_OPTION = None,
    exclude_activity: EXCLUDE_ACTIVITY_OPTION = None,
    unexclude_activity: UNEXCLUDE_ACTIVITY_OPTION = None,
    era: ERA_OPTION = None,
    remove_era: REMOVE_ERA_OPTION = None,
    exclude_era: EXCLUDE_ERA_OPTION = None,
    unexclude_era: UNEXCLUDE_ERA_OPTION = None,
    people_at_least: PEOPLE_AT_LEAST_OPTION = None,
    group: GROUP_OPTION = None,
    remove_group: REMOVE_GROUP_OPTION = None,
    group_people_at_least: GROUP_PEOPLE_AT_LEAST_OPTION = None,
    suggestion_word: SUGGESTION_WORD_OPTION = None,
    add_suggestion_word: ADD_SUGGESTION_WORD_OPTION = None,
    remove_suggestion_word: REMOVE_SUGGESTION_WORD_OPTION = None,
    of: OF_OPTION = None,
    of_period: OF_PERIOD_OPTION = None,
    dry_run: DRY_RUN_OPTION = False,
    gallery_refresh: GALLERY_REFRESH_OPTION = True,
) -> None:
    """
    Set what an event, an era, a theme or a selection is about.

    That is the activities of an event, the thread and periods of an era, the
    filter and suggestion words of a theme, and what a selection is of.

    The periods, activities, regions or words given replace all of those there. To
    change one, use the --add and --remove options, or 'photree collection
    period'. The gallery holding the collection is then refreshed, which works
    out what it holds.
    """
    try:
        given = GivenSettings(
            thread=thread,
            periods=tuple(period or ()),
            activities=to_activities(activity),
            regions=to_region_ids(region),
            suggestion_words=tuple(suggestion_word or ()),
            activity_edit=ListEdit(
                to_activities(add_activity),
                to_activities(remove_activity),
            ),
            region_edit=ListEdit(
                to_region_ids(add_region),
                to_region_ids(remove_region),
            ),
            and_activity_edit=ListEdit(
                to_activities(and_activity),
                to_activities(remove_and_activity),
            ),
            excluded_activity_edit=ListEdit(
                to_activities(exclude_activity),
                to_activities(unexclude_activity),
            ),
            era_edit=ListEdit(to_era_ids(era), to_era_ids(remove_era)),
            excluded_era_edit=ListEdit(
                to_era_ids(exclude_era),
                to_era_ids(unexclude_era),
            ),
            suggestion_word_edit=ListEdit(
                tuple(add_suggestion_word or ()),
                tuple(remove_suggestion_word or ()),
            ),
            people_at_least=people_at_least,
            group_edit=ListEdit(tuple(group or ()), tuple(remove_group or ())),
            group_people_at_least=group_people_at_least,
            subject=load_subject(of, of_period),
        )
    except SettingsError as exc:
        raise settings_usage_error(exc) from exc
    if given == NO_SETTINGS:
        raise no_fields_error(
            (
                "--thread",
                "--period",
                "--activity",
                "--region",
                "--and-activity",
                "--exclude-activity",
                "--era",
                "--exclude-era",
                "--people-at-least",
                "--group",
                "--group-people-at-least",
                "--suggestion-word",
                "--of",
            ),
        )
    require_known_regions(collection_dir, (*given.regions, *given.region_edit.added))
    require_known_groups(collection_dir, given.group_edit.added)
    runtime = runtime_of(ctx)
    try:
        update = (plan_settings_update if dry_run else update_settings)(
            collection_dir,
            given,
        )
    except SettingsError as exc:
        raise settings_usage_error(exc) from exc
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
