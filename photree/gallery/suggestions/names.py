"""
Suggest better album names, by comparing the names of a gallery with each other.

These are guesses, unlike the naming rules: the same place spelled two ways may
be two places. So no check fails on them, and nothing applies them by itself.
"""

import unicodedata
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum, auto
from itertools import groupby
from pathlib import Path

from photree.album.naming import ParsedAlbumName, normalize_album_name, parse_album_name
from photree.foundation.name_rules import NO_REPLACEMENTS, NameRules


class NameSuggestionKind(StrEnum):
    """What makes an album name worth a look."""

    SPELLING = auto()
    """
    A series, a title or a place that other albums spell another way: another
    case, other accents, a hyphen or a space more or less.
    """
    LOCATION_ENDING = auto()
    """Other albums follow the same place with a longer or a shorter ending."""
    LONE_SERIES_AS_TITLE = auto()
    """The series is the title again, and groups no other album."""
    TITLE_HOLDS_LOCATION = auto()
    """The title repeats the place that follows it."""


@dataclass(frozen=True)
class NameSuggestion:
    """
    Why an album's name is worth a look, and what it could become.

    *suggested* is *current* when only the user can tell what to change.
    """

    album: Path
    kinds: tuple[NameSuggestionKind, ...]
    current: ParsedAlbumName
    suggested: ParsedAlbumName


type _Place = tuple[str, ...]
"""A location, or the end of one, as its elements between commas."""


def _folded(text: str) -> str:
    """Return *text* without what tells two spellings apart: case, accents, marks."""
    return "".join(
        c for c in unicodedata.normalize("NFKD", text).casefold() if c.isalnum()
    )


def _preferred_spellings(texts: Iterable[str]) -> dict[str, str]:
    """
    Map each text spelled several ways to the spelling to prefer.

    The most common one; between equals, the one with the most accents, since
    one is more often forgotten than added, then the first in order.
    """
    spellings: defaultdict[str, Counter[str]] = defaultdict(Counter)
    for text in texts:
        spellings[_folded(text)][text] += 1

    def rank(item: tuple[str, int]) -> tuple[int, int, str]:
        text, count = item
        return (-count, -sum(not c.isascii() for c in text), text)

    return {
        text: min(counts.items(), key=rank)[0]
        for folded, counts in spellings.items()
        if folded and len(counts) > 1
        for text in counts
    }


def _places(location: str | None) -> _Place:
    return tuple(location.split(", ")) if location is not None else ()


def _is_within(short: _Place, long: _Place) -> bool:
    """Return whether *short* is *long* with some elements left out."""
    remaining = iter(long)
    return all(place in remaining for place in short)


def _is_one_place(befores: Iterable[frozenset[str]]) -> bool:
    """
    Return whether the endings of a name share what comes before it.

    *befores* holds, for each ending, the places written just before the name,
    ``""`` where the location starts with it. ``CA`` ends ``Toronto, ON, CA`` and
    is followed by ``USA`` in ``Los Angeles, CA, USA``: nothing comes before both,
    so it is the name of two places.
    """
    groups = tuple(befores)
    return len(frozenset().union(*groups)) < sum(len(group) for group in groups)


def _common_endings(locations: Iterable[_Place]) -> dict[str, _Place]:
    """
    Map each place to the ending most albums give it, where they do not agree.

    A place whose endings contradict each other is left out: it is the name of
    several places, such as San Pedro in Bolivia and in Chile. So is one that
    :func:`_is_one_place` tells apart.
    """
    endings: defaultdict[str, Counter[_Place]] = defaultdict(Counter)
    befores: defaultdict[str, defaultdict[_Place, set[str]]] = defaultdict(
        lambda: defaultdict(set),
    )
    for location in locations:
        for i, place in enumerate(location):
            ending = location[i + 1 :]
            endings[place][ending] += 1
            befores[place][ending].add(location[i - 1] if i > 0 else "")
    return {
        place: min(counts, key=lambda ending: (-counts[ending], len(ending), ending))
        for place, counts in endings.items()
        if len(counts) > 1
        for longest in [max(counts, key=len)]
        if all(_is_within(ending, longest) for ending in counts)
        and _is_one_place(frozenset(group) for group in befores[place].values())
    }


def _with_common_ending(location: _Place, endings: Mapping[str, _Place]) -> _Place:
    """
    Return *location* ended as its first place in *endings* should be.

    Only by adding to its end or taking from it: a place in the middle that the
    others lack is a detail, not another ending.
    """
    return next(
        (
            (*location[: i + 1], *common)
            for i, place in enumerate(location)
            if (common := endings.get(place)) is not None
            and _continues(location[i + 1 :], common)
        ),
        location,
    )


def _continues(one: _Place, other: _Place) -> bool:
    """Return whether one of the two endings starts with the other."""
    shared = min(len(one), len(other))
    return one[:shared] == other[:shared]


def _lone_series(names: Sequence[ParsedAlbumName]) -> frozenset[int]:
    """Return the indexes of the albums whose neighbours are of another series."""
    runs = [
        [i for i, _ in run]
        for series, run in groupby(enumerate(names), key=lambda item: item[1].series)
        if series is not None
    ]
    return frozenset(run[0] for run in runs if len(run) == 1)


def _holds_place(name: ParsedAlbumName) -> bool:
    first = next(iter(_places(name.location)), "")
    words = f" {name.title.casefold()} "
    return bool(first) and f" {first.casefold()} " in words


type _Improve = Callable[[ParsedAlbumName], ParsedAlbumName]


def _spelling_fix(names: Sequence[ParsedAlbumName]) -> _Improve:
    titles = _preferred_spellings(n.title for n in names)
    series = _preferred_spellings(n.series for n in names if n.series is not None)
    places = _preferred_spellings(p for n in names for p in _places(n.location))

    def improve(name: ParsedAlbumName) -> ParsedAlbumName:
        return replace(
            name,
            series=series.get(name.series, name.series)
            if name.series is not None
            else None,
            title=titles.get(name.title, name.title),
            location=", ".join(places.get(p, p) for p in _places(name.location))
            or None,
        )

    return improve


def _ending_fix(names: Sequence[ParsedAlbumName]) -> _Improve:
    endings = _common_endings(_places(n.location) for n in names)

    def improve(name: ParsedAlbumName) -> ParsedAlbumName:
        location = _with_common_ending(_places(name.location), endings)
        return replace(name, location=", ".join(location) or None)

    return improve


def suggest_names(
    albums: Iterable[Path],
    rules: NameRules = NO_REPLACEMENTS,
) -> tuple[NameSuggestion, ...]:
    """
    Return the albums whose name is worth a look, in the gallery's order.

    Each is compared in its normalized form, *rules* being the gallery's, so
    what ``--normalize-names`` fixes is not suggested again.
    """
    parsed = sorted(
        (
            (album, name)
            for album in albums
            if (name := parse_album_name(normalize_album_name(album.name, rules)))
            is not None
        ),
        key=lambda item: item[0].name,
    )
    names = [name for _, name in parsed]
    respell = _spelling_fix(names)
    respelled = [respell(name) for name in names]
    # On the names respelled, or two spellings of a place count as two places.
    end = _ending_fix(respelled)
    lone = _lone_series(names)

    def suggestion(i: int, album: Path) -> NameSuggestion:
        current, spelled = names[i], respelled[i]
        ended = end(spelled)
        repeats = i in lone and current.series == current.title
        return NameSuggestion(
            album=album,
            kinds=tuple(
                kind
                for kind, applies in (
                    (NameSuggestionKind.SPELLING, spelled != current),
                    (NameSuggestionKind.LOCATION_ENDING, ended != spelled),
                    (NameSuggestionKind.LONE_SERIES_AS_TITLE, repeats),
                    (NameSuggestionKind.TITLE_HOLDS_LOCATION, _holds_place(current)),
                )
                if applies
            ),
            current=current,
            suggested=replace(ended, series=None) if repeats else ended,
        )

    return tuple(
        found
        for i, (album, _) in enumerate(parsed)
        if (found := suggestion(i, album)).kinds
    )
