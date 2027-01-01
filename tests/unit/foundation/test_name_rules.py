from unicodedata import normalize

import pytest

from photree.foundation.name_rules import (
    InvalidReplacementError,
    NameRules,
    ReplacementProblem,
    find_spaced_dashes,
    find_unportable_characters,
    has_unportable_ending,
    is_device_name,
    normalize_text,
    replace_unportable_characters,
)

_CASES = [
    pytest.param(normalize("NFD", "Été"), "Été", id="decomposed accents"),
    pytest.param("A -> B", "A → B", id="arrow"),
    pytest.param("A->B", "A → B", id="arrow without spaces"),
    pytest.param("A→B", "A → B", id="one-character arrow without spaces"),
    pytest.param("A --> B => C", "A → B → C", id="longer arrows"),
    pytest.param("A <-> B", "A ↔ B", id="two-way arrow"),
    pytest.param("L\u2019été", "L'été", id="apostrophe"),
    pytest.param("\u201cBe\u201d", "'Be'", id="curly double quotes"),
    pytest.param('"Be"', "'Be'", id="straight double quotes"),
    pytest.param("Wait\u2026", "Wait...", id="ellipsis"),
    pytest.param("Paris\u2013Lyon", "Paris-Lyon", id="dash inside a word"),
    pytest.param("A   B", "A B", id="several spaces"),
    pytest.param("A\u00a0B\u202f!", "A B !", id="no-break spaces"),
    pytest.param("A\u200bB\ufeff", "AB", id="invisible characters"),
    pytest.param("Banff ,AB", "Banff, AB", id="comma"),
    pytest.param("A ( b )", "A (b)", id="parentheses"),
    pytest.param(" A ", "A", id="outer spaces"),
    pytest.param("2024 -  ", "2024 - ", id="separator of a missing title"),
]

_UNCHANGED = [
    "Bien sympa !",
    "¡Ya se siente diciembre!",
    "1,5 km, 10,000 steps",
    "Paris \u2013 Lyon",
    "Sainte-Anne - Percé",
    "Family \U0001f468\u200d\U0001f469\u200d\U0001f467",
    "-5°C",
]


class TestNormalizeText:
    @pytest.mark.parametrize(("text", "expected"), _CASES)
    def test_text_is_written_one_way(self, text: str, expected: str) -> None:
        assert normalize_text(text) == expected

    @pytest.mark.parametrize("text", _UNCHANGED)
    def test_text_with_nothing_to_normalize_is_kept(self, text: str) -> None:
        assert normalize_text(text) == text

    @pytest.mark.parametrize(("text", "expected"), _CASES)
    def test_normalizing_again_changes_nothing(self, text: str, expected: str) -> None:
        assert normalize_text(normalize_text(text)) == expected


class TestFindSpacedDashes:
    def test_dash_beside_a_space_is_found_with_its_neighbours(self) -> None:
        text = "Paris \u2013Lyon and Nice\u2014 Menton"

        assert find_spaced_dashes(text) == ("Paris \u2013Lyon", "Nice\u2014 Menton")

    def test_dash_inside_a_word_is_not(self) -> None:
        assert find_spaced_dashes("Paris\u2013Lyon - Nice") == ()


class TestPortableNames:
    @pytest.mark.parametrize("character", [*':<>\\|?*"', "\x07", "\x7f"])
    def test_character_windows_refuses_is_found(self, character: str) -> None:
        text = f"A {character} B {character}"

        assert find_unportable_characters(text) == (character,)
        assert replace_unportable_characters(text, "-") == "A - B -"

    def test_other_punctuation_is_portable(self) -> None:
        text = "Bien sympa ! A, B & C (d) [e] #1 + 'f' → ¡g! 5% ~ $ ; ="

        assert find_unportable_characters(text) == ()

    def test_only_a_dot_or_a_space_at_the_end_is_dropped_by_windows(self) -> None:
        assert has_unportable_ending("Wait...")
        assert has_unportable_ending("Wait ")
        assert not has_unportable_ending("St. John's")

    @pytest.mark.parametrize("name", ["CON", "nul", "Com1", "LPT\u00b9", "NUL.old"])
    def test_device_of_windows_is_recognized(self, name: str) -> None:
        assert is_device_name(name)

    @pytest.mark.parametrize("name", ["Concert", "COM", "COM10", "2024 - CON"])
    def test_name_that_only_holds_that_of_a_device_is_not_one(self, name: str) -> None:
        assert not is_device_name(name)


class TestNameRules:
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("Banff National Park", "Banff NP"),
            ("National Parks", "National Parks"),
            ("national park", "national park"),
            ("InterNational Park", "InterNational Park"),
            ("National Park Reserve", "NPR"),
            ("(National Park)", "(NP)"),
        ],
    )
    def test_whole_words_are_replaced(self, text: str, expected: str) -> None:
        rules = NameRules.of(
            {"National Park": "NP", "National Park Reserve": "NPR"},
            {},
        )

        assert rules.replace_words(text) == expected

    def test_place_is_a_whole_element_of_the_location(self) -> None:
        rules = NameRules.of({}, {"Alberta": "AB"})

        location = rules.replace_places("Alberta Falls, Alberta, Canada")

        assert location == "Alberta Falls, AB, Canada"

    @pytest.mark.parametrize(
        ("names", "places", "problem"),
        [
            ({"National Park": ""}, {}, ReplacementProblem.EMPTY),
            ({"NP": "National - Park"}, {}, ReplacementProblem.RESERVED_TEXT),
            ({"at": "@"}, {}, ReplacementProblem.RESERVED_TEXT),
            ({"to": "->"}, {}, ReplacementProblem.NOT_NORMALIZED),
            ({"Trip": "Trip:"}, {}, ReplacementProblem.UNPORTABLE),
            ({"Mt": "Mount", "Mount": "Mt"}, {}, ReplacementProblem.UNSTABLE),
            ({"Mt": "Mt Mt"}, {}, ReplacementProblem.UNSTABLE),
            ({"AB": "Alb."}, {"Alberta": "AB"}, ReplacementProblem.UNSTABLE),
            ({}, {"Alberta, Canada": "AB"}, ReplacementProblem.SEVERAL_PLACES),
        ],
    )
    def test_unusable_replacement_is_refused(
        self,
        names: dict[str, str],
        places: dict[str, str],
        problem: ReplacementProblem,
    ) -> None:
        with pytest.raises(InvalidReplacementError) as caught:
            NameRules.of(names, places)

        assert caught.value.problem is problem
