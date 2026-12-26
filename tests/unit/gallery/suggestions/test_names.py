from pathlib import Path

from photree.album.naming import reconstruct_name
from photree.foundation.name_rules import NameRules
from photree.gallery.suggestions.names import NameSuggestionKind, suggest_names


def _suggested(
    *names: str,
    rules: NameRules = NameRules(),  # noqa: B008  frozen, so safe to share
) -> list[tuple[str, str, tuple[NameSuggestionKind, ...]]]:
    """Return the names suggestions are for, with the name suggested and why."""
    return [
        (s.album.name, reconstruct_name(s.suggested), s.kinds)
        for s in suggest_names([Path(n) for n in names], rules)
    ]


class TestSuggestNames:
    def test_title_takes_its_most_common_spelling(self) -> None:
        assert _suggested(
            "2024-01-01 - Cold dip",
            "2024-01-02 - Cold Dip",
            "2024-01-03 - Cold dip",
        ) == [
            (
                "2024-01-02 - Cold Dip",
                "2024-01-02 - Cold dip",
                (NameSuggestionKind.SPELLING,),
            ),
        ]

    def test_equally_common_spellings_prefer_the_accents(self) -> None:
        assert [
            new
            for _, new, _ in _suggested(
                "2024-01-01 - Chez Emilie",
                "2024-01-02 - Chez Émilie",
            )
        ] == ["2024-01-01 - Chez Émilie"]

    def test_location_takes_its_most_common_ending(self) -> None:
        assert _suggested(
            "2024-01-01 - A @ Lake Louise, Banff NP",
            "2024-01-02 - B @ Banff NP",
            "2024-01-03 - C @ Banff NP, AB, Canada",
        ) == [
            (
                "2024-01-03 - C @ Banff NP, AB, Canada",
                "2024-01-03 - C @ Banff NP",
                (NameSuggestionKind.LOCATION_ENDING,),
            ),
        ]

    def test_places_sharing_a_name_keep_their_endings(self) -> None:
        assert (
            _suggested(
                "2024-01-01 - A @ San Pedro, Chile",
                "2024-01-02 - B @ San Pedro, Chile",
                "2024-01-03 - C @ San Pedro, Bolivia",
            )
            == []
        )

    def test_region_and_country_sharing_a_name_keep_their_endings(self) -> None:
        assert (
            _suggested(
                "2024-01-01 - A @ Toronto, ON, CA",
                "2024-01-02 - B @ Vancouver, BC, CA",
                "2024-01-03 - C @ Los Angeles, CA, USA",
            )
            == []
        )

    def test_detail_in_the_middle_of_a_location_is_kept(self) -> None:
        assert (
            _suggested(
                "2024-01-01 - A @ Pemberton, BC",
                "2024-01-02 - B @ Pemberton, BC",
                "2024-01-03 - C @ Pemberton, Nairn Falls, BC",
            )
            == []
        )

    def test_series_repeating_the_title_is_dropped_when_alone(self) -> None:
        assert _suggested(
            "2024-01-01 - Skating - Skating",
            "2024-01-02 - Rockies - Rockies",
            "2024-01-03 - Rockies - Lake",
        ) == [
            (
                "2024-01-01 - Skating - Skating",
                "2024-01-01 - Skating",
                (NameSuggestionKind.LONE_SERIES_AS_TITLE,),
            ),
        ]

    def test_title_repeating_the_location_is_left_to_the_user(self) -> None:
        assert _suggested("2024-01-01 - Skating in Canmore @ Canmore, AB") == [
            (
                "2024-01-01 - Skating in Canmore @ Canmore, AB",
                "2024-01-01 - Skating in Canmore @ Canmore, AB",
                (NameSuggestionKind.TITLE_HOLDS_LOCATION,),
            ),
        ]

    def test_what_normalizing_fixes_is_not_suggested(self) -> None:
        rules = NameRules.of({"National Park": "NP"}, {})

        assert (
            _suggested(
                "2024-01-01 - A @ Banff National Park",
                "2024-01-02 - B @ Banff NP",
                rules=rules,
            )
            == []
        )
