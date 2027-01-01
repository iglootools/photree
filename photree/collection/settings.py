"""
Set what a collection needs besides its members, which depends on its kind.

An era has a thread and periods, a theme has a filter, an event may have
activities, and a selection may be of another collection.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum, auto
from pathlib import Path

from photree.collection.store.kind import find_collection_kind
from photree.collection.store.metadata import (
    load_collection_metadata,
    save_collection_metadata,
)
from photree.collection.store.protocol import (
    CollectionKind,
    CollectionMetadata,
    EraPeriod,
    SelectionSubject,
    ThemeFilter,
    ThemeSuggestions,
    Thread,
    find_overlapping_periods,
    is_directory_name,
)
from photree.common.kebab import kebab
from photree.dates import period_range
from photree.foundation.activity import Activity
from photree.foundation.ids import CollectionId, RegionId


class SettingsErrorKind(StrEnum):
    """Why the settings given cannot be used."""

    NO_METADATA = auto()
    WRONG_KIND = auto()  # *needed_kinds*: what the setting given is for
    INCOMPLETE_ERA = auto()  # an era needs a thread and a period
    INVALID_PERIOD = auto()  # *value*
    OVERLAPPING_PERIODS = auto()  # *value* names the two
    EMPTY_FILTER_VALUE = auto()
    THEME_WITHOUT_FILTER = auto()  # nothing else fills a theme
    AND_ALONE = auto()  # a second activity is needed beside no first one
    NARROWING_ALONE = auto()  # nothing is looked for, so nothing can be narrowed
    GROUP_COUNT_ALONE = auto()  # a number of people of no group
    NOT_AN_ERA = auto()  # *value*: a directory that holds no era
    NOT_LISTED = auto()  # *value*: to remove from a list it is not in
    SUBJECT_NOT_USABLE = auto()  # *value*: no event, era or theme
    UNKNOWN_PERIOD = auto()  # *value*: no period of the subject has that title
    PERIOD_WITHOUT_SUBJECT = auto()


class SettingsError(ValueError):
    """The settings given do not make a collection of its kind."""

    def __init__(
        self,
        kind: SettingsErrorKind,
        value: str = "",
        *,
        needed_kinds: frozenset[CollectionKind] = frozenset(),
    ) -> None:
        """Build the error from its kind and what it is about."""
        self.kind = kind
        self.value = value
        self.needed_kinds = needed_kinds
        super().__init__(f"{kebab(kind)}: {value}" if value else kebab(kind))


ERA_KINDS = frozenset({CollectionKind.ERA})
"""What a thread and periods are for."""

ACTIVITY_KINDS = frozenset({CollectionKind.EVENT, CollectionKind.THEME})
"""What activities are for: an event has them, and a theme looks for them."""

THEME_KINDS = frozenset({CollectionKind.THEME})
"""What regions, eras, people and suggestion words are for."""

SUBJECT_KINDS = frozenset({CollectionKind.SELECTION})
"""What another collection to be of is for."""


@dataclass(frozen=True)
class ListEdit[T: str]:
    """Values to add to a list, and to remove from it, keeping the others."""

    added: Sequence[T] = ()
    removed: Sequence[T] = ()

    def apply(self, values: Sequence[T]) -> list[T]:
        """
        Return *values* with this edit made.

        Raises :class:`SettingsError` when one to remove is not there: it is
        likely misspelled.
        """
        for value in self.removed:
            if value not in values:
                raise SettingsError(SettingsErrorKind.NOT_LISTED, value)
        kept = [value for value in values if value not in self.removed]
        return list(dict.fromkeys([*kept, *self.added]))


NO_EDIT = ListEdit[str]()


@dataclass(frozen=True)
class GivenSettings:
    """The settings given on a command line; what is not is empty."""

    thread: Thread | None = None
    periods: Sequence[str] = ()
    activities: Sequence[Activity] = ()
    regions: Sequence[RegionId] = ()
    suggestion_words: Sequence[str] = ()
    activity_edit: ListEdit[Activity] = field(default_factory=ListEdit)
    region_edit: ListEdit[RegionId] = field(default_factory=ListEdit)
    and_activity_edit: ListEdit[Activity] = field(default_factory=ListEdit)
    excluded_activity_edit: ListEdit[Activity] = field(default_factory=ListEdit)
    era_edit: ListEdit[CollectionId] = field(default_factory=ListEdit)
    excluded_era_edit: ListEdit[CollectionId] = field(default_factory=ListEdit)
    suggestion_word_edit: ListEdit[str] = field(default_factory=ListEdit)
    people_at_least: int | None = None
    """How many people a theme looks for: 0 for any number."""
    group_edit: ListEdit[str] = field(default_factory=ListEdit)
    group_people_at_least: int | None = None
    subject: SelectionSubject | None = None

    @property
    def needed_kinds(self) -> tuple[frozenset[CollectionKind], ...]:
        """For each setting given, the kinds of collection it is for."""
        return tuple(
            kinds
            for kinds, given in (
                (ERA_KINDS, self.thread is not None or self.periods),
                (ACTIVITY_KINDS, self.activities or self.activity_edit != NO_EDIT),
                (THEME_KINDS, self.regions or self.region_edit != NO_EDIT),
                (THEME_KINDS, self.and_activity_edit != NO_EDIT),
                (THEME_KINDS, self.excluded_activity_edit != NO_EDIT),
                (THEME_KINDS, self.era_edit != NO_EDIT),
                (THEME_KINDS, self.excluded_era_edit != NO_EDIT),
                (
                    THEME_KINDS,
                    self.suggestion_words or self.suggestion_word_edit != NO_EDIT,
                ),
                (THEME_KINDS, self.people_at_least is not None),
                (THEME_KINDS, self.group_edit != NO_EDIT),
                (THEME_KINDS, self.group_people_at_least is not None),
                (SUBJECT_KINDS, self.subject is not None),
            )
            if given
        )


NO_SETTINGS = GivenSettings()


def load_subject(
    collection_dir: Path | None,
    period: str | None = None,
) -> SelectionSubject | None:
    """
    Return the collection at *collection_dir*, or its *period*, as a subject.

    ``None`` when there is neither. Raises :class:`SettingsError` when the
    directory is not an event, an era or a theme, or the era has no period of
    that title.
    """
    if collection_dir is None:
        if period is not None:
            raise SettingsError(SettingsErrorKind.PERIOD_WITHOUT_SUBJECT)
        return None
    metadata = load_collection_metadata(collection_dir)
    if metadata is None or find_collection_kind(collection_dir.resolve()) in (
        None,
        CollectionKind.SELECTION,
    ):
        raise SettingsError(
            SettingsErrorKind.SUBJECT_NOT_USABLE,
            collection_dir.name,
        )
    if period is not None and not has_period(metadata, period):
        raise SettingsError(SettingsErrorKind.UNKNOWN_PERIOD, period)
    return SelectionSubject(collection=metadata.id, period=period)


def load_era_id(era_dir: Path) -> CollectionId:
    """
    Return the ID of the era at *era_dir*.

    Raises :class:`SettingsError` when it holds none.
    """
    metadata = load_collection_metadata(era_dir)
    if (
        metadata is None
        or find_collection_kind(era_dir.resolve()) is not CollectionKind.ERA
    ):
        raise SettingsError(SettingsErrorKind.NOT_AN_ERA, era_dir.name)
    return metadata.id


def has_period(metadata: CollectionMetadata, title: str) -> bool:
    """Whether the collection has a period of that *title*, as an era may."""
    return any(p.title == title for p in metadata.periods or [])


def parse_period(text: str) -> EraPeriod:
    """
    Parse ``DATES`` or ``DATES - Title``, as ``2024-07--2024-09 - Summer``.

    Raises :class:`SettingsError` when the dates are not real ones, or the
    title cannot name a directory.
    """
    dates, separator, title = text.partition(" - ")
    if period_range(dates) is None or (separator and not is_directory_name(title)):
        raise SettingsError(SettingsErrorKind.INVALID_PERIOD, text)
    return EraPeriod(dates=dates, title=title or None)


def _with_era_settings(
    metadata: CollectionMetadata,
    given: GivenSettings,
) -> CollectionMetadata:
    thread = given.thread if given.thread is not None else metadata.thread
    periods = [parse_period(p) for p in given.periods] or metadata.periods or []
    if thread is None or not periods:
        raise SettingsError(SettingsErrorKind.INCOMPLETE_ERA)
    match find_overlapping_periods(periods):
        case None:
            return metadata.model_copy(update={"thread": thread, "periods": periods})
        case (a, b):
            raise SettingsError(
                SettingsErrorKind.OVERLAPPING_PERIODS,
                f"{a.dates} and {b.dates}",
            )


def _with_event_settings(
    metadata: CollectionMetadata,
    given: GivenSettings,
) -> CollectionMetadata:
    activities = given.activity_edit.apply(
        given.activities or metadata.activities or [],
    )
    return metadata.model_copy(update={"activities": activities or None})


def _with_theme_settings(
    metadata: CollectionMetadata,
    given: GivenSettings,
) -> CollectionMetadata:
    current = metadata.filter or ThemeFilter()
    groups = given.group_edit.apply(current.groups)
    if given.group_people_at_least is not None and not groups:
        raise SettingsError(SettingsErrorKind.GROUP_COUNT_ALONE)
    updated = ThemeFilter(
        activities=given.activity_edit.apply(
            given.activities or current.activities,
        ),
        regions=given.region_edit.apply(given.regions or current.regions),
        and_activities=given.and_activity_edit.apply(current.and_activities),
        excluded_activities=given.excluded_activity_edit.apply(
            current.excluded_activities,
        ),
        eras=given.era_edit.apply(current.eras),
        excluded_eras=given.excluded_era_edit.apply(current.excluded_eras),
        people_at_least=(
            current.people_at_least
            if given.people_at_least is None
            else given.people_at_least or None
        ),
        groups=groups,
        group_people_at_least=(
            (given.group_people_at_least or current.group_people_at_least)
            if groups
            else None
        ),
    )
    if updated.and_activities and not updated.activities:
        raise SettingsError(SettingsErrorKind.AND_ALONE)
    narrowed = updated.excluded_activities or updated.eras or updated.excluded_eras
    if narrowed and not updated.looks_for_something:
        raise SettingsError(SettingsErrorKind.NARROWING_ALONE)
    if updated == ThemeFilter():
        raise SettingsError(SettingsErrorKind.THEME_WITHOUT_FILTER)
    suggestions = metadata.suggestions or ThemeSuggestions()
    updated_suggestions = suggestions.model_copy(
        update={
            "words": given.suggestion_word_edit.apply(
                given.suggestion_words or suggestions.words,
            ),
        },
    )
    return metadata.model_copy(
        update={
            "filter": updated,
            "suggestions": (
                updated_suggestions
                if updated_suggestions != ThemeSuggestions()
                else None
            ),
        },
    )


def with_settings(
    metadata: CollectionMetadata,
    kind: CollectionKind,
    given: GivenSettings,
) -> CollectionMetadata:
    """
    Return *metadata*, of a collection of *kind*, with the settings *given*.

    What is not given is kept; a list, when given, replaces the one there.
    Raises :class:`SettingsError` when they are for another kind, or do not make
    a complete collection of this one.
    """
    for needed in given.needed_kinds:
        if kind not in needed:
            raise SettingsError(SettingsErrorKind.WRONG_KIND, needed_kinds=needed)
    values = (
        *given.activities,
        *given.regions,
        *given.suggestion_words,
        *given.activity_edit.added,
        *given.region_edit.added,
        *given.and_activity_edit.added,
        *given.excluded_activity_edit.added,
        *given.suggestion_word_edit.added,
    )
    if not all(value.strip() for value in values):
        raise SettingsError(SettingsErrorKind.EMPTY_FILTER_VALUE)
    match kind:
        case CollectionKind.ERA:
            return _with_era_settings(metadata, given)
        case CollectionKind.THEME:
            return _with_theme_settings(metadata, given)
        case CollectionKind.SELECTION:
            return (
                metadata.model_copy(update={"of": given.subject})
                if given.subject is not None
                else metadata
            )
        case CollectionKind.EVENT:
            return _with_event_settings(metadata, given)


@dataclass(frozen=True)
class SettingsUpdate:
    """The metadata of a collection before and after its settings change."""

    current: CollectionMetadata
    updated: CollectionMetadata


def plan_settings_update(collection_dir: Path, given: GivenSettings) -> SettingsUpdate:
    """
    Return the collection's metadata with the settings *given*, writing nothing.

    Raises :class:`SettingsError` when the collection has no metadata, and as
    :func:`with_settings` does.
    """
    current = load_collection_metadata(collection_dir)
    if current is None:
        raise SettingsError(SettingsErrorKind.NO_METADATA)
    kind = find_collection_kind(collection_dir.resolve())
    if kind is None:
        # In no kind's directory, it is of none of the kinds these are for.
        raise SettingsError(
            SettingsErrorKind.WRONG_KIND,
            needed_kinds=next(iter(given.needed_kinds), frozenset()),
        )
    return SettingsUpdate(current, with_settings(current, kind, given))


def update_settings(collection_dir: Path, given: GivenSettings) -> SettingsUpdate:
    """Save the update :func:`plan_settings_update` plans, and return it."""
    update = plan_settings_update(collection_dir, given)
    if update.updated != update.current:
        save_collection_metadata(collection_dir, update.updated)
    return update
