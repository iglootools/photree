"""Set what an era is about and when it was: its thread and its periods."""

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
    find_overlapping_periods,
    is_directory_name,
)
from photree.common.kebab import kebab
from photree.dates import period_range


class EraSettingsErrorKind(StrEnum):
    """Why the thread or the periods given cannot be used."""

    NO_METADATA = auto()
    NOT_AN_ERA = auto()
    INCOMPLETE = auto()  # an era needs a thread and a period
    INVALID_THREAD = auto()  # *value*
    INVALID_PERIOD = auto()  # *value*
    OVERLAPPING_PERIODS = auto()  # *value* names the two


class EraSettingsError(ValueError):
    """The settings given are not those of an era, or the collection is not one."""

    def __init__(self, kind: EraSettingsErrorKind, value: str = "") -> None:
        """Build the error from its kind and the value refused, if there is one."""
        self.kind = kind
        self.value = value
        super().__init__(f"{kebab(kind)}: {value}" if value else kebab(kind))


@dataclass(frozen=True)
class EraSettings:
    """The thread and the periods of an era."""

    thread: str
    periods: tuple[EraPeriod, ...]


def parse_period(text: str) -> EraPeriod:
    """
    Parse ``DATES`` or ``DATES - Title``, as ``2024-07--2024-09 - Summer``.

    Raises :class:`EraSettingsError` when the dates are not real ones, or the
    title cannot name a directory.
    """
    dates, separator, title = text.partition(" - ")
    if period_range(dates) is None or (separator and not is_directory_name(title)):
        raise EraSettingsError(EraSettingsErrorKind.INVALID_PERIOD, text)
    return EraPeriod(dates=dates, title=title or None)


def build_era_settings(thread: str | None, periods: Sequence[str]) -> EraSettings:
    """
    Return the settings given as text, *periods* as :func:`parse_period` reads them.

    Raises :class:`EraSettingsError` when they do not make an era.
    """
    if thread is None or not periods:
        raise EraSettingsError(EraSettingsErrorKind.INCOMPLETE)
    if not is_directory_name(thread):
        raise EraSettingsError(EraSettingsErrorKind.INVALID_THREAD, thread)
    parsed = tuple(parse_period(period) for period in periods)
    match find_overlapping_periods(parsed):
        case None:
            return EraSettings(thread, parsed)
        case (a, b):
            raise EraSettingsError(
                EraSettingsErrorKind.OVERLAPPING_PERIODS,
                f"{a.dates} and {b.dates}",
            )


@dataclass(frozen=True)
class EraSettingsUpdate:
    """The metadata of an era before and after its settings change."""

    current: CollectionMetadata
    updated: CollectionMetadata


def plan_era_settings_update(
    collection_dir: Path,
    *,
    thread: str | None = None,
    periods: Sequence[str] = (),
) -> EraSettingsUpdate:
    """
    Return the era's metadata with the settings given, writing nothing.

    What is not given is kept; *periods*, when given, replace all of them.
    Raises :class:`EraSettingsError` when the collection is not an era with
    metadata, or the settings do not make one.
    """
    current = load_collection_metadata(collection_dir)
    if current is None:
        raise EraSettingsError(EraSettingsErrorKind.NO_METADATA)
    if find_collection_kind(collection_dir.resolve()) is not CollectionKind.ERA:
        raise EraSettingsError(EraSettingsErrorKind.NOT_AN_ERA)
    kept = [
        f"{p.dates} - {p.title}" if p.title is not None else p.dates
        for p in current.periods or []
    ]
    settings = build_era_settings(thread or current.thread, periods or kept)
    return EraSettingsUpdate(
        current,
        current.model_copy(
            update={"thread": settings.thread, "periods": list(settings.periods)},
        ),
    )


def update_era_settings(
    collection_dir: Path,
    *,
    thread: str | None = None,
    periods: Sequence[str] = (),
) -> EraSettingsUpdate:
    """Save the update :func:`plan_era_settings_update` plans, and return it."""
    update = plan_era_settings_update(collection_dir, thread=thread, periods=periods)
    if update.updated != update.current:
        save_collection_metadata(collection_dir, update.updated)
    return update
