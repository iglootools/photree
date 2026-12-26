"""
Set what a collection needs besides its members, which depends on its kind.

An era has a thread and periods, a theme has a filter, and a selection may be of
another collection.
"""

from collections.abc import Sequence
from dataclasses import dataclass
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


class SettingsErrorKind(StrEnum):
    """Why the settings given cannot be used."""

    NO_METADATA = auto()
    WRONG_KIND = auto()  # *needed_kind*: the settings given are for one
    INCOMPLETE_ERA = auto()  # an era needs a thread and a period
    INVALID_PERIOD = auto()  # *value*
    OVERLAPPING_PERIODS = auto()  # *value* names the two
    EMPTY_FILTER_VALUE = auto()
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
        needed_kind: CollectionKind | None = None,
    ) -> None:
        """Build the error from its kind and what it is about."""
        self.kind = kind
        self.value = value
        self.needed_kind = needed_kind
        super().__init__(f"{kebab(kind)}: {value}" if value else kebab(kind))


@dataclass(frozen=True)
class ListEdit:
    """Values to add to a list, and to remove from it, keeping the others."""

    added: Sequence[str] = ()
    removed: Sequence[str] = ()

    def apply(self, values: Sequence[str]) -> list[str]:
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


NO_EDIT = ListEdit()


@dataclass(frozen=True)
class GivenSettings:
    """The settings given on a command line; what is not is empty."""

    thread: Thread | None = None
    periods: Sequence[str] = ()
    activities: Sequence[str] = ()
    suggestion_words: Sequence[str] = ()
    activity_edit: ListEdit = NO_EDIT
    suggestion_word_edit: ListEdit = NO_EDIT
    subject: SelectionSubject | None = None

    @property
    def kinds(self) -> frozenset[CollectionKind]:
        """The kinds of collection these settings are for."""
        return frozenset(
            kind
            for kind, given in (
                (CollectionKind.ERA, self.thread is not None or self.periods),
                (
                    CollectionKind.THEME,
                    self.activities
                    or self.suggestion_words
                    or self.activity_edit != NO_EDIT
                    or self.suggestion_word_edit != NO_EDIT,
                ),
                (CollectionKind.SELECTION, self.subject is not None),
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


def _with_theme_settings(
    metadata: CollectionMetadata,
    given: GivenSettings,
) -> CollectionMetadata:
    values = (
        *given.activities,
        *given.suggestion_words,
        *given.activity_edit.added,
        *given.suggestion_word_edit.added,
    )
    if not all(value.strip() for value in values):
        raise SettingsError(SettingsErrorKind.EMPTY_FILTER_VALUE)
    current = metadata.filter or ThemeFilter()
    updated = ThemeFilter(
        activities=given.activity_edit.apply(
            given.activities or current.activities,
        ),
    )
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
            "filter": updated if updated != ThemeFilter() else None,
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
    for needed in sorted(given.kinds - {kind}):
        raise SettingsError(SettingsErrorKind.WRONG_KIND, needed_kind=needed)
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
            return metadata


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
            needed_kind=min(given.kinds, default=None),
        )
    return SettingsUpdate(current, with_settings(current, kind, given))


def update_settings(collection_dir: Path, given: GivenSettings) -> SettingsUpdate:
    """Save the update :func:`plan_settings_update` plans, and return it."""
    update = plan_settings_update(collection_dir, given)
    if update.updated != update.current:
        save_collection_metadata(collection_dir, update.updated)
    return update
