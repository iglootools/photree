import pytest

from photree.collection.store.protocol import (
    CollectionMetadata,
    ThemeMatches,
    ThemeSuggestions,
)
from photree.foundation.ids import AlbumId, CollectionId
from photree.gallery.theme_suggestions import (
    NamedEvent,
    SuggestedMembers,
    has_words,
    suggest_members,
)

_LAKE = AlbumId("lake")
_HILLS = AlbumId("hills")
_TOWN = AlbumId("town")
_TRIP = CollectionId("trip")
_DAY = CollectionId("day")

_ALBUMS = {
    _LAKE: "2024-07-14 - Lake @ Sintra",
    _HILLS: "2024-07-15 - Hills",
    _TOWN: "2024-07-16 - Lake town",
}


def _event(
    name: str,
    *,
    albums: tuple[AlbumId, ...] = (),
    events: tuple[CollectionId, ...] = (),
    automatic: bool | None = None,
) -> NamedEvent:
    return NamedEvent(
        name,
        CollectionMetadata(
            id=name,
            albums=list(albums),
            collections=list(events),
            automatic=automatic,
        ),
    )


def _theme(*words: str) -> CollectionMetadata:
    return CollectionMetadata(
        id="theme",
        suggestions=ThemeSuggestions(words=list(words)),
    )


class TestHasWords:
    @pytest.mark.parametrize(
        ("text", "word", "expected"),
        [
            ("Café with friends", "cafe", True),
            ("Night ride - Along the river", "NIGHT RIDE", True),
            ("Orangerie", "Orange", False),
            ("Lake O'Hara", "o'hara", True),
        ],
    )
    def test_finds_whole_words_whatever_the_case_and_accents(
        self,
        text: str,
        word: str,
        *,
        expected: bool,
    ) -> None:
        assert has_words(text, [word]) is expected


class TestSuggestMembers:
    @pytest.mark.parametrize(
        ("words", "albums"),
        [
            (["lake"], (_LAKE, _TOWN)),
            (["sintra", "hills"], (_LAKE, _HILLS)),
            (["2024"], ()),
            ([], ()),
        ],
        ids=["one-word", "either-word", "not-the-date", "no-word"],
    )
    def test_album_has_one_of_the_words(
        self,
        words: list[str],
        albums: tuple[AlbumId, ...],
    ) -> None:
        assert suggest_members(_theme(*words), _ALBUMS, {}) == SuggestedMembers(
            albums=albums,
        )

    def test_event_stands_for_what_it_holds(self) -> None:
        events = {
            _TRIP: _event("2024-07 - Lake week", albums=(_LAKE,), events=(_DAY,)),
            _DAY: _event("2024-07-16 - Lake day", albums=(_TOWN,)),
        }

        assert suggest_members(_theme("lake"), _ALBUMS, events) == SuggestedMembers(
            events=(_TRIP,),
        )

    @pytest.mark.parametrize(
        "held",
        [
            {"albums": [_LAKE], "matched": ThemeMatches(albums=[_TOWN])},
            {"collections": [_DAY]},
            {"matched": ThemeMatches(collections=[_DAY])},
        ],
        ids=["its-albums", "the-event", "the-event-matched"],
    )
    def test_leaves_out_what_the_theme_shows(self, held: dict[str, object]) -> None:
        events = {_DAY: _event("2024-07 - Lake day", albums=(_LAKE, _TOWN))}
        theme = _theme("lake").model_copy(update=held)

        assert suggest_members(theme, _ALBUMS, events) == SuggestedMembers()

    def test_leaves_out_what_was_declined(self) -> None:
        events = {_DAY: _event("2024-07-14 - Lake day", albums=(_LAKE,))}
        theme = _theme("lake").model_copy(
            update={
                "suggestions": ThemeSuggestions(
                    words=["lake"],
                    declined_albums=[_LAKE],
                    declined_collections=[_DAY],
                ),
            },
        )

        assert suggest_members(theme, _ALBUMS, events) == SuggestedMembers(
            albums=(_TOWN,),
        )

    def test_album_is_suggested_rather_than_the_event_kept_for_it(self) -> None:
        events = {_DAY: _event("2024-07-14 - Lake", albums=(_LAKE,), automatic=True)}

        assert suggest_members(_theme("Sintra", "lake"), _ALBUMS, events) == (
            SuggestedMembers(albums=(_LAKE, _TOWN))
        )
