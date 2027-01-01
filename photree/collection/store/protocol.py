"""The schema of a collection's ``.photree/collection.yaml``, and the kinds."""

from collections.abc import Mapping, Sequence
from datetime import date
from enum import StrEnum, auto
from itertools import combinations
from typing import Annotated

from pydantic import AfterValidator, BeforeValidator, Field

from photree.dates import DateRange, InvalidDateError, period_range, ranges_overlap
from photree.foundation.activity import Activity
from photree.foundation.ids import AlbumId, CollectionId, MediaId, RegionId
from photree.foundation.layout import (
    ERAS_DIR,
    EVENTS_DIR,
    SELECTIONS_DIR,
    THEMES_DIR,
)
from photree.foundation.model import PhotreeModel
from photree.foundation.name_rules import (
    find_unportable_characters,
    has_unportable_ending,
)

COLLECTION_YAML = "collection.yaml"


class MemberType(StrEnum):
    """Kind of a collection member: which of the member lists holds it."""

    ALBUM = auto()
    COLLECTION = auto()
    IMAGE = auto()
    VIDEO = auto()


type MemberId = AlbumId | CollectionId | MediaId
"""The internal ID of a collection member, of the kind its :class:`MemberType` says."""


class CollectionKind(StrEnum):
    """What a collection is, set by the directory of ``collections/`` it is in."""

    EVENT = auto()
    """Something that happened: albums and smaller events, in no other event."""

    ERA = auto()
    """A part of a life, whose members follow from its dates."""

    THEME = auto()
    """What keeps coming back: the albums and events its filter matches."""

    SELECTION = auto()
    """What the user picked by hand: photos, videos, albums and events."""


class Thread(StrEnum):
    """What an era is about. Eras of different threads overlap freely."""

    HOME = auto()
    """Where the user lived, one season a year included."""

    OCCUPATION = auto()
    """Studies, jobs, and the time between them."""

    LIFESTYLE = auto()  # noqa: DC06 -- given on the command line
    """How the user lived, such as on the road."""

    RELATIONSHIP = auto()  # noqa: DC06 -- given on the command line
    """Whom the user shared their life with."""


class ThemeCategory(StrEnum):
    """What sort of theme one is, set by the directory of ``themes/`` it is in."""

    CELEBRATIONS = auto()
    EVERYDAY_LIFE = auto()
    FOOD_AND_PARTIES = auto()
    MUSIC_AND_SHOWS = auto()
    OUTDOORS_AND_SPORTS = auto()
    PEOPLE = auto()
    PLACES_AND_TRIPS = auto()


KIND_DIRS = {
    CollectionKind.EVENT: EVENTS_DIR,
    CollectionKind.ERA: ERAS_DIR,
    CollectionKind.THEME: THEMES_DIR,
    CollectionKind.SELECTION: SELECTIONS_DIR,
}
"""The directory of ``collections/`` that holds each kind."""

CATEGORY_DIRS = {
    ThemeCategory.CELEBRATIONS: "Celebrations",
    ThemeCategory.EVERYDAY_LIFE: "Everyday life",
    ThemeCategory.FOOD_AND_PARTIES: "Food and parties",
    ThemeCategory.MUSIC_AND_SHOWS: "Music and shows",
    ThemeCategory.OUTDOORS_AND_SPORTS: "Outdoors and sports",
    ThemeCategory.PEOPLE: "People",
    ThemeCategory.PLACES_AND_TRIPS: "Places and trips",
}
"""The directory of ``collections/themes/`` that holds each category."""

MEMBER_TYPES = {
    CollectionKind.EVENT: frozenset({MemberType.ALBUM, MemberType.COLLECTION}),
    CollectionKind.ERA: frozenset({MemberType.ALBUM, MemberType.COLLECTION}),
    CollectionKind.THEME: frozenset(),
    CollectionKind.SELECTION: frozenset(MemberType),
}
"""What a collection of each kind may list. What a theme holds is in ``matched``."""


def _as_text(value: object) -> object:
    # YAML reads 2024 as a number, and 2024-07-14 as a date.
    match value:
        case bool():
            return value
        case int() | date():
            return str(value)
        case _:
            return value


def _check_period_dates(period: str) -> str:
    if period_range(period) is None:
        raise InvalidDateError(period)
    return period


def is_directory_name(text: str) -> bool:
    """Whether *text* can end the name of a directory of the browsable tree."""
    return (
        bool(text.strip())
        and "/" not in text
        and not text.startswith(".")
        and not find_unportable_characters(text)
        and not has_unportable_ending(text)
    )


def _check_directory_name(text: str) -> str:
    if not is_directory_name(text):
        msg = f"{text!r} cannot name a directory"
        raise ValueError(msg)
    return text


type PeriodDates = Annotated[
    str,
    BeforeValidator(_as_text),
    AfterValidator(_check_period_dates),
]
type DirectoryName = Annotated[
    str,
    BeforeValidator(_as_text),
    AfterValidator(_check_directory_name),
]


_THREAD_NAMES = ", ".join(f"`{thread}`" for thread in Thread)


class EraPeriod(PhotreeModel):
    """One of the stretches of time an era is made of."""

    dates: PeriodDates = Field(
        description="Dates as in a name, or `2024-07--` for a period without an end.",
    )
    title: DirectoryName | None = Field(
        default=None,
        description="Name of the period, when the era has several.",
    )

    @property
    def range(self) -> DateRange:
        """The first and last day of the period, both included."""
        rng = period_range(self.dates)
        if rng is None:
            raise InvalidDateError(self.dates)
        return rng


def find_overlapping_periods(
    periods: Sequence[EraPeriod],
) -> tuple[EraPeriod, EraPeriod] | None:
    """Return the first two of *periods* that share a day, if any do."""
    return next(
        (
            (a, b)
            for a, b in combinations(periods, 2)
            if ranges_overlap(a.range, b.range)
        ),
        None,
    )


def _check_periods(periods: list[EraPeriod]) -> list[EraPeriod]:
    match find_overlapping_periods(periods):
        case None:
            return periods
        case (a, b):
            msg = f"the periods {a.dates} and {b.dates} overlap"
            raise ValueError(msg)


class ThemeFilter(PhotreeModel):
    """What the albums and events of a theme have in common."""

    activities: list[Activity] = Field(
        default_factory=list,
        description=(
            "Activities, as the `type` of an entry of the album's "
            "`curated/activities.yaml`, or as an event has them. One is enough."
        ),
    )
    regions: list[RegionId] = Field(
        default_factory=list,
        description=(
            "Regions, as the `id` of a feature of the gallery's "
            "`curated/regions.geojson`. One is enough. With activities, both are "
            "needed."
        ),
    )
    and_activities: list[Activity] = Field(
        default_factory=list,
        description=(
            "Activities of which an album or an event needs one too, beside one of "
            "``activities``."
        ),
    )
    excluded_activities: list[Activity] = Field(
        default_factory=list,
        description=(
            "Activities that leave an album or an event out of what the others "
            "match, those of the events it is in included."
        ),
    )
    eras: list[CollectionId] = Field(
        default_factory=list,
        description=(
            "Internal UUIDs of the eras an album or an event starts during. One is "
            "enough, beside what the others need."
        ),
    )
    excluded_eras: list[CollectionId] = Field(
        default_factory=list,
        description=(
            "Internal UUIDs of the eras whose albums and events are left out of "
            "what the others match."
        ),
    )
    people_at_least: int | None = Field(
        default=None,
        ge=1,
        description=(
            "How many people an album needs: those it names, or the clear faces of "
            "one photo, whichever is more. With activities or regions, both are "
            "needed."
        ),
    )
    groups: list[str] = Field(
        default_factory=list,
        description=(
            "Groups of people, as the `name` of one in the gallery's "
            "`curated/people-groups.yaml`. An album needs someone of one of them, "
            "beside what the others need."
        ),
    )
    group_people_at_least: int | None = Field(
        default=None,
        ge=1,
        description=(
            "How many people of ``groups`` an album needs, all of them taken "
            "together. One when left out. The `at-least` of a group is not used."
        ),
    )

    @property
    def looks_for_something(self) -> bool:
        """Whether it has what can match by itself, and not only what narrows that."""
        return bool(
            self.activities
            or self.regions
            or self.people_at_least is not None
            or self.groups,
        )


class ThemeMatches(PhotreeModel):
    """What a theme's filter matched at the last refresh."""

    albums: list[AlbumId] = Field(
        default_factory=list,
        description="Album internal UUIDs.",
    )
    collections: list[CollectionId] = Field(
        default_factory=list,
        description="Event internal UUIDs.",
    )


class ThemeSuggestions(PhotreeModel):
    """What to suggest for a theme, and which suggestions were declined."""

    words: list[str] = Field(
        default_factory=list,
        description=(
            "Whole words of a series, title or location, in any case and with or "
            "without accents. They suggest albums and events, and add none."
        ),
    )
    declined_albums: list[AlbumId] = Field(
        default_factory=list,
        description="Internal UUIDs of the albums not to suggest again.",
    )
    declined_collections: list[CollectionId] = Field(
        default_factory=list,
        description="Internal UUIDs of the events not to suggest again.",
    )


class SelectionSubject(PhotreeModel):
    """What a selection shows the best of: a collection, or a period of an era."""

    collection: CollectionId = Field(description="Collection internal UUID.")
    period: str | None = Field(
        default=None,
        description="Title of the period, when the collection is an era.",
    )


class CollectionMetadata(PhotreeModel):
    """Per-collection metadata stored in ``.photree/collection.yaml``."""

    id: CollectionId = Field(description="UUID v7 identifying the collection.")
    thread: Thread | None = Field(
        default=None,
        description=f"What an era is about: {_THREAD_NAMES}. Eras only.",
    )
    periods: Annotated[list[EraPeriod], AfterValidator(_check_periods)] | None = Field(
        default=None,
        description="When an era was. Eras only.",
    )
    follows_album: bool | None = Field(
        default=None,
        description=(
            "Whether the event is that of an album in no other: a refresh makes, "
            "renames and removes it as its album changes. Events only."
        ),
    )
    activities: list[Activity] | None = Field(
        default=None,
        description="What an event as a whole was, such as `trip`. Events only.",
    )
    filter: ThemeFilter | None = Field(
        default=None,
        description="What a theme looks for. Themes only, and each needs one.",
    )
    matched: ThemeMatches | None = Field(
        default=None,
        description="What the filter matched, written by a refresh. Themes only.",
    )
    suggestions: ThemeSuggestions | None = Field(
        default=None,
        description="What to suggest for a theme. Themes only.",
    )
    of: SelectionSubject | None = Field(
        default=None,
        description="What a selection shows the best of. Selections only.",
    )
    albums: list[AlbumId] = Field(
        default_factory=list,
        description="Album internal UUIDs.",
    )
    collections: list[CollectionId] = Field(
        default_factory=list,
        description="Collection internal UUIDs.",
    )
    images: list[MediaId] = Field(
        default_factory=list,
        description="Image internal UUIDs.",
    )
    videos: list[MediaId] = Field(
        default_factory=list,
        description="Video internal UUIDs.",
    )

    @property
    def follows_its_album(self) -> bool:
        """Whether a refresh makes, renames and removes this event with its album."""
        return self.follows_album is True

    def members(self) -> Mapping[MemberType, Sequence[MemberId]]:
        """Return the member lists by the type of member each holds."""
        return {
            MemberType.ALBUM: self.albums,
            MemberType.COLLECTION: self.collections,
            MemberType.IMAGE: self.images,
            MemberType.VIDEO: self.videos,
        }
