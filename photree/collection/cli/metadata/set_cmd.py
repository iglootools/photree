"""The ``photree collection metadata set`` command."""

from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

import typer

from photree.clihelpers.commands import changes_param, logged
from photree.clihelpers.gallery_refresh import GalleryRefresh
from photree.clihelpers.options import DRY_RUN_OPTION, GALLERY_REFRESH_OPTION
from photree.clihelpers.runtime import runtime_of
from photree.clihelpers.usage import no_fields_error, usage_error
from photree.collection.cli.metadata.app import app
from photree.collection.cli.options import (
    ACTIVITY_OPTION,
    ADD_ACTIVITY_OPTION,
    ADD_REGION_OPTION,
    ADD_SUGGESTION_WORD_OPTION,
    AND_ACTIVITY_OPTION,
    COLLECTION_DIR_OPTION,
    DISCARD_LIST_OPTION,
    EXCLUDE_ACTIVITY_OPTION,
    OF_OPTION,
    OF_PERIOD_OPTION,
    PERIOD_OPTION,
    REGION_OPTION,
    REMOVE_ACTIVITY_OPTION,
    REMOVE_AND_ACTIVITY_OPTION,
    REMOVE_REGION_OPTION,
    REMOVE_SUGGESTION_WORD_OPTION,
    SUGGESTION_WORD_OPTION,
    THREAD_OPTION,
    UNEXCLUDE_ACTIVITY_OPTION,
    require_known_regions,
    settings_usage_error,
    to_activities,
    to_region_ids,
)
from photree.collection.output import (
    format_left_out,
    format_listed_members,
    format_period,
    format_subject,
)
from photree.collection.settings import (
    NO_SETTINGS,
    GivenSettings,
    ListEdit,
    SettingsError,
    SettingsErrorKind,
    load_subject,
    plan_settings_update,
    update_settings,
)
from photree.collection.store.protocol import (
    COLLECTION_YAML,
    CollectionMetadata,
    ThemeSuggestions,
)
from photree.collection.theme_list import find_left_out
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


def _listed(metadata: CollectionMetadata) -> str:
    return str(len(metadata.albums) + len(metadata.collections))


def _refusal(
    error: SettingsError,
    collection_dir: Path,
    given: GivenSettings,
    cwd: Path,
) -> typer.Exit:
    """Print why *given* is refused, and what a filter would leave out of a theme."""
    if error.kind is not SettingsErrorKind.LISTED_MEMBERS:
        return settings_usage_error(error)
    update = plan_settings_update(collection_dir, replace(given, discard_list=True))
    return usage_error(
        format_listed_members(find_left_out(collection_dir, update), cwd),
        markup=False,
    )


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
            ("suggestion words", *(_joined(s.words) for s in suggestions)),
            ("listed by hand", _listed(current), _listed(updated)),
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
    suggestion_word: SUGGESTION_WORD_OPTION = None,
    add_suggestion_word: ADD_SUGGESTION_WORD_OPTION = None,
    remove_suggestion_word: REMOVE_SUGGESTION_WORD_OPTION = None,
    discard_list: DISCARD_LIST_OPTION = False,
    of: OF_OPTION = None,
    of_period: OF_PERIOD_OPTION = None,
    dry_run: DRY_RUN_OPTION = False,
    gallery_refresh: GALLERY_REFRESH_OPTION = True,
) -> None:
    """
    Set what an event, an era, a theme or a selection is about.

    That is the activities of an event, the thread and periods of an era, the
    filter and suggestion words of a theme, and what a selection is of.

    A theme has either a filter or a list made by hand. One that has a list gets
    a filter only with --discard-list; without it, this shows which albums and
    events of the list the filter does not match.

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
            suggestion_word_edit=ListEdit(
                tuple(add_suggestion_word or ()),
                tuple(remove_suggestion_word or ()),
            ),
            discard_list=discard_list,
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
                "--suggestion-word",
                "--of",
            ),
        )
    require_known_regions(collection_dir, (*given.regions, *given.region_edit.added))
    runtime = runtime_of(ctx)
    try:
        update = (plan_settings_update if dry_run else update_settings)(
            collection_dir,
            given,
        )
    except SettingsError as exc:
        raise _refusal(exc, collection_dir, given, runtime.cwd()) from exc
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
    left_out = find_left_out(collection_dir, update) if given.discard_list else ()
    if left_out not in (None, ()):
        typer.echo("No longer in the theme, since the filter does not match them:")
        typer.echo(indent(format_left_out(left_out, runtime.cwd())))
    GalleryRefresh(runtime, enabled=gallery_refresh, dry_run=dry_run).finish(
        [collection_dir],
    )
