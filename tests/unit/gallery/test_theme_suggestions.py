import pytest

from photree.collection.store.protocol import (
    CollectionMetadata,
    ThemeMatches,
    ThemeSuggestions,
)
from photree.gallery.theme_suggestions import (
    NamedEvent,
    SuggestedMembers,
    has_words,
    suggest_members,
)

_ALBUMS = {
    "lake": "2024-07-14 - Lake @ Sintra",
    "hills": "2024-07-15 - Hills",
    "town": "2024-07-16 - Lake town",
}


def _event(
    name: str,
    *,
    albums: tuple[str, ...] = (),
    events: tuple[str, ...] = (),
) -> NamedEvent:
    return NamedEvent(
        name,
        CollectionMetadata(id=name, albums=list(albums), collections=list(events)),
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
            (["lake"], ("lake", "town")),
            (["sintra", "hills"], ("lake", "hills")),
            (["2024"], ()),
            ([], ()),
        ],
        ids=["one-word", "either-word", "not-the-date", "no-word"],
    )
    def test_album_has_one_of_the_words(
        self,
        words: list[str],
        albums: tuple[str, ...],
    ) -> None:
        assert suggest_members(_theme(*words), _ALBUMS, {}) == SuggestedMembers(
            albums=albums,
        )

    def test_event_stands_for_what_it_holds(self) -> None:
        events = {
            "trip": _event("2024-07 - Lake week", albums=("lake",), events=("day",)),
            "day": _event("2024-07-16 - Lake day", albums=("town",)),
        }

        assert suggest_members(_theme("lake"), _ALBUMS, events) == SuggestedMembers(
            events=("trip",),
        )

    @pytest.mark.parametrize(
        "held",
        [
            {"albums": ["lake"], "matched": ThemeMatches(albums=["town"])},
            {"collections": ["day"]},
        ],
        ids=["its-albums", "the-event"],
    )
    def test_leaves_out_what_the_theme_shows(self, held: dict[str, object]) -> None:
        events = {"day": _event("2024-07 - Lake day", albums=("lake", "town"))}
        theme = _theme("lake").model_copy(update=held)

        assert suggest_members(theme, _ALBUMS, events) == SuggestedMembers()

    def test_leaves_out_what_was_declined(self) -> None:
        events = {"day": _event("2024-07-14 - Lake day", albums=("lake",))}
        theme = _theme("lake").model_copy(
            update={
                "suggestions": ThemeSuggestions(
                    words=["lake"],
                    declined_albums=["lake"],
                    declined_collections=["day"],
                ),
            },
        )

        assert suggest_members(theme, _ALBUMS, events) == SuggestedMembers(
            albums=("town",),
        )
