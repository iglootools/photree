"""
Suggest the albums and events a theme may lack, from the words of their names.

These are guesses: a word in a title can mean something else. So nothing applies
them by itself, and one that is wrong is declined, so that it does not come back.
"""

import re
import unicodedata
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from photree.album.naming import parse_album_name
from photree.album.store.album_discovery import discover_gallery_albums
from photree.album.store.metadata import load_album_metadata
from photree.collection.membership import reachable_collections
from photree.collection.naming import parse_collection_name
from photree.collection.store.collection_discovery import discover_collections
from photree.collection.store.kind import find_collection_kind
from photree.collection.store.metadata import load_collection_metadata
from photree.collection.store.protocol import (
    CollectionKind,
    CollectionMetadata,
    MemberId,
    MemberType,
    ThemeMatches,
    ThemeSuggestions,
)
from photree.foundation.ids import AlbumId, CollectionId
from photree.foundation.layout import COLLECTIONS_DIR


@dataclass(frozen=True)
class NamedEvent:
    """An event as the suggestions read it: its name, and what it holds."""

    name: str
    metadata: CollectionMetadata


@dataclass(frozen=True)
class SuggestedMembers:
    """The IDs of the events and albums to suggest for one theme."""

    events: tuple[CollectionId, ...] = ()
    albums: tuple[AlbumId, ...] = ()


@dataclass(frozen=True)
class ThemeSuggestion:
    """An album or an event that a theme may lack."""

    theme: Path
    theme_id: CollectionId
    member_type: MemberType
    member: Path
    member_id: MemberId


def _folded(text: str) -> str:
    """Return *text* without its case and accents."""
    return "".join(
        c
        for c in unicodedata.normalize("NFKD", text.casefold())
        if not unicodedata.combining(c)
    )


def has_words(text: str, words: Iterable[str]) -> bool:
    """Whether *text* has one of *words*, each a whole word or several in a row."""
    folded = _folded(text)
    return any(
        re.search(rf"(?<!\w){re.escape(_folded(w.strip()))}(?!\w)", folded)
        for w in words
    )


def _joined(*parts: str | None) -> str:
    return " - ".join(part for part in parts if part is not None)


def _album_text(name: str) -> str:
    """Return the series, title and location of an album's *name*, not its date."""
    parsed = parse_album_name(name)
    return (
        _joined(parsed.series, parsed.title, parsed.location)
        if parsed is not None
        else name
    )


def _event_text(name: str) -> str:
    parsed = parse_collection_name(name)
    return _joined(parsed.title, parsed.location)


def suggest_members(
    theme: CollectionMetadata,
    albums: Mapping[AlbumId, str],
    events: Mapping[CollectionId, NamedEvent],
) -> SuggestedMembers:
    """
    Return what has one of the suggestion words of *theme* and is not in it.

    *albums* maps each album to its name. An event stands for all it holds, so
    neither its albums nor its nested events are suggested beside it. One whose
    albums the theme all shows already is not suggested, nor is what was
    declined, nor the one a refresh keeps for a single album: the album is.
    """
    suggestions = theme.suggestions or ThemeSuggestions()
    nested = {event_id: e.metadata.collections for event_id, e in events.items()}

    def inside(event_ids: Iterable[CollectionId]) -> set[CollectionId]:
        return {
            found
            for event_id in event_ids
            for found in reachable_collections(event_id, nested)
            if found in events
        }

    def albums_of(event_ids: Iterable[CollectionId]) -> set[AlbumId]:
        return {
            album_id
            for event_id in inside(event_ids)
            for album_id in events[event_id].metadata.albums
        }

    matched = theme.matched or ThemeMatches()
    of_theme = (*theme.collections, *matched.collections)
    shown_events = inside(of_theme)
    shown_albums = {*theme.albums, *matched.albums, *albums_of(of_theme)}
    named = [
        event_id
        for event_id, event in events.items()
        if not event.metadata.is_automatic
        and event_id not in shown_events
        and event_id not in suggestions.declined_collections
        and not albums_of([event_id]) <= shown_albums
        and has_words(_event_text(event.name), suggestions.words)
    ]
    within = inside(sub for event_id in named for sub in nested[event_id])
    left_out = {*shown_albums, *albums_of(named), *suggestions.declined_albums}
    return SuggestedMembers(
        events=tuple(event_id for event_id in named if event_id not in within),
        albums=tuple(
            album_id
            for album_id, name in albums.items()
            if album_id not in left_out
            and has_words(_album_text(name), suggestions.words)
        ),
    )


def _suggestions_of(
    theme_dir: Path,
    theme: CollectionMetadata,
    album_dirs: Mapping[AlbumId, Path],
    event_dirs: Mapping[CollectionId, Path],
    events: Mapping[CollectionId, NamedEvent],
) -> Sequence[ThemeSuggestion]:
    found = suggest_members(
        theme,
        {album_id: d.name for album_id, d in album_dirs.items()},
        events,
    )
    return sorted(
        [
            ThemeSuggestion(theme_dir, theme.id, member_type, member, member_id)
            for member_type, members in (
                (MemberType.COLLECTION, {i: event_dirs[i] for i in found.events}),
                (MemberType.ALBUM, {i: album_dirs[i] for i in found.albums}),
            )
            for member_id, member in members.items()
        ],
        key=lambda s: s.member.name,
    )


def suggest_theme_members(
    gallery_dir: Path,
    *,
    about: Collection[AlbumId] | None = None,
) -> tuple[ThemeSuggestion, ...]:
    """
    Return what each theme of the gallery may lack, by theme then by name.

    With *about*, only the albums of these IDs, and the events that hold one,
    directly or in a nested event.

    Raises :class:`~photree.foundation.metadata_io.InvalidMetadataError` when an
    album or a collection cannot be read.
    """
    collections = [
        (d, find_collection_kind(d.resolve()), metadata)
        for d in discover_collections(gallery_dir / COLLECTIONS_DIR)
        if (metadata := load_collection_metadata(d)) is not None
    ]
    themes = sorted(
        (
            (d, metadata)
            for d, kind, metadata in collections
            if kind is CollectionKind.THEME
            and metadata.suggestions is not None
            and metadata.suggestions.words
        ),
        key=lambda theme: theme[0].name,
    )
    events = [(d, m) for d, kind, m in collections if kind is CollectionKind.EVENT]
    album_dirs = {
        metadata.id: d
        for d in (discover_gallery_albums(gallery_dir) if themes else ())
        if (metadata := load_album_metadata(d)) is not None
    }
    nested = {m.id: m.collections for _, m in events}
    listed = {m.id: m.albums for _, m in events}

    def concerned(suggestion: ThemeSuggestion) -> bool:
        return (
            about is None
            or suggestion.member_id in about
            or (
                suggestion.member_type is MemberType.COLLECTION
                and any(
                    album_id in about
                    for event_id in reachable_collections(
                        CollectionId(suggestion.member_id),
                        nested,
                    )
                    for album_id in listed.get(event_id, ())
                )
            )
        )

    return tuple(
        suggestion
        for theme_dir, theme in themes
        for suggestion in _suggestions_of(
            theme_dir,
            theme,
            album_dirs,
            {m.id: d for d, m in events},
            {m.id: NamedEvent(d.name, m) for d, m in events},
        )
        if concerned(suggestion)
    )
