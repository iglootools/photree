"""
Add, change or remove one period of an era, and leave the others alone.

A selection may be of a period, which it names by its title. So changing the
title also updates the selections of that period.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from enum import StrEnum, auto
from pathlib import Path

from photree.collection.settings import (
    ERA_KINDS,
    SettingsError,
    SettingsErrorKind,
    parse_period,
)
from photree.collection.store.collection_discovery import discover_collections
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
    find_overlapping_periods,
)
from photree.common.kebab import kebab
from photree.foundation.gallery_metadata import find_gallery_dir
from photree.foundation.layout import COLLECTIONS_DIR


class PeriodErrorKind(StrEnum):
    """Why a period of an era cannot be changed."""

    NO_SUCH_PERIOD = auto()  # *value*: neither the title nor the dates of one
    TITLE_TAKEN = auto()  # *value*
    LAST_PERIOD = auto()
    IN_USE = auto()  # *value*: the names of the selections of it


class PeriodError(Exception):
    """A change to one period of an era that cannot be made."""

    def __init__(self, kind: PeriodErrorKind, value: str = "") -> None:
        """Build the error from why the change is refused, and the value at fault."""
        self.kind = kind
        self.value = value
        super().__init__(f"{kebab(kind)}: {value}" if value else kebab(kind))


@dataclass(frozen=True)
class PeriodEdit:
    """The era before and after the change, and the selections it updates."""

    era_dir: Path
    current: CollectionMetadata
    updated: CollectionMetadata
    selections: tuple[tuple[Path, CollectionMetadata], ...] = ()


def _load_era(era_dir: Path) -> CollectionMetadata:
    metadata = load_collection_metadata(era_dir)
    if metadata is None:
        raise SettingsError(SettingsErrorKind.NO_METADATA)
    if find_collection_kind(era_dir.resolve()) is not CollectionKind.ERA:
        raise SettingsError(
            SettingsErrorKind.WRONG_KIND,
            needed_kinds=ERA_KINDS,
        )
    return metadata


def _find_period(periods: Sequence[EraPeriod], text: str) -> EraPeriod:
    """Return the period whose title or dates are *text*, a title first."""
    found = next(
        (
            period
            for period in (
                *(p for p in periods if p.title == text),
                *(p for p in periods if p.dates == text),
            )
        ),
        None,
    )
    if found is None:
        raise PeriodError(PeriodErrorKind.NO_SUCH_PERIOD, text)
    return found


def _with_periods(
    era: CollectionMetadata,
    others: Sequence[EraPeriod],
    period: EraPeriod,
) -> CollectionMetadata:
    """Return *era* with *period* among the *others*, in the order of their dates."""
    if period.title is not None and period.title in [p.title for p in others]:
        raise PeriodError(PeriodErrorKind.TITLE_TAKEN, period.title)
    periods = sorted([*others, period], key=lambda p: p.range)
    match find_overlapping_periods(periods):
        case None:
            return era.model_copy(update={"periods": periods})
        case (a, b):
            raise SettingsError(
                SettingsErrorKind.OVERLAPPING_PERIODS,
                f"{a.dates} and {b.dates}",
            )


def _selections_of(
    era_dir: Path,
    subject: SelectionSubject,
) -> list[tuple[Path, CollectionMetadata]]:
    gallery_dir = find_gallery_dir(era_dir)
    return [
        (selection_dir, metadata)
        for selection_dir in (
            discover_collections(gallery_dir / COLLECTIONS_DIR)
            if gallery_dir is not None
            else ()
        )
        if (metadata := load_collection_metadata(selection_dir)) is not None
        and metadata.of == subject
    ]


def plan_period_addition(era_dir: Path, period: str) -> PeriodEdit:
    """
    Return the era with *period*, ``DATES`` or ``DATES - Title``, writing nothing.

    Like the other plans of this module, raises :class:`PeriodError`, or
    :class:`~photree.collection.settings.SettingsError` when the collection is
    not an era or its periods would overlap.
    """
    era = _load_era(era_dir)
    added = _with_periods(era, era.periods or [], parse_period(period))
    return PeriodEdit(era_dir, era, added)


def plan_period_change(era_dir: Path, period: str, new: str) -> PeriodEdit:
    """
    Return the era with *period*, a title or dates, replaced by *new*.

    *new* is ``DATES`` or ``DATES - Title``. Dates alone keep the title. The
    selections of the period follow its new title.
    """
    era = _load_era(era_dir)
    old = _find_period(era.periods or [], period)
    given = parse_period(new)
    changed = given.model_copy(update={"title": given.title or old.title})
    others = [p for p in era.periods or [] if p != old]
    edit = PeriodEdit(era_dir, era, _with_periods(era, others, changed))
    if old.title is None or changed.title == old.title:
        return edit
    subject = SelectionSubject(collection=era.id, period=old.title)
    renamed = subject.model_copy(update={"period": changed.title})
    return replace(
        edit,
        selections=tuple(
            (d, m.model_copy(update={"of": renamed}))
            for d, m in _selections_of(era_dir, subject)
        ),
    )


def plan_period_removal(era_dir: Path, period: str) -> PeriodEdit:
    """
    Return the era without *period*, a title or dates.

    The last period stays, since an era has at least one, and so does one that a
    selection is of.
    """
    era = _load_era(era_dir)
    removed = _find_period(era.periods or [], period)
    others = [p for p in era.periods or [] if p != removed]
    if not others:
        raise PeriodError(PeriodErrorKind.LAST_PERIOD)
    if removed.title is not None:
        subject = SelectionSubject(collection=era.id, period=removed.title)
        if users := _selections_of(era_dir, subject):
            raise PeriodError(
                PeriodErrorKind.IN_USE,
                ", ".join(d.name for d, _ in users),
            )
    return PeriodEdit(era_dir, era, era.model_copy(update={"periods": others}))


def carry_out_period_edit(edit: PeriodEdit) -> None:
    """Save the era of *edit*, and the selections that follow it."""
    for collection_dir, metadata in ((edit.era_dir, edit.updated), *edit.selections):
        save_collection_metadata(collection_dir, metadata)
