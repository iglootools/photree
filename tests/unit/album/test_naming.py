from unicodedata import normalize

import pytest

from photree.album.naming import (
    ParsedAlbumName,
    check_album_naming,
    check_batch_date_collisions,
    find_lone_series,
    normalize_album_name,
    parse_album_name,
    reconstruct_name,
)
from photree.foundation.name_rules import NameRules
from photree.foundation.naming import (
    NameField,
    NamingIssueCode,
    check_name_fields,
    check_tag_groups,
)


class TestParseAlbumName:
    def test_simple_date_and_title(self) -> None:
        result = parse_album_name("2024-06-15 - Beach Day")
        assert result == ParsedAlbumName(
            date="2024-06-15",
            part=None,
            private=False,
            series=None,
            title="Beach Day",
            location=None,
        )

    def test_date_range(self) -> None:
        result = parse_album_name("2024-06-15--2024-06-20 - Road Trip")
        assert result == ParsedAlbumName(
            date="2024-06-15--2024-06-20",
            part=None,
            private=False,
            series=None,
            title="Road Trip",
            location=None,
        )

    def test_with_part_number(self) -> None:
        result = parse_album_name("2024-06-15 - 01 - Morning Walk")
        assert result == ParsedAlbumName(
            date="2024-06-15",
            part="01",
            private=False,
            series=None,
            title="Morning Walk",
            location=None,
        )

    def test_with_series(self) -> None:
        result = parse_album_name("2024-06-15 - Canadian Rockies - Morning Walk")
        assert result == ParsedAlbumName(
            date="2024-06-15",
            part=None,
            private=False,
            series="Canadian Rockies",
            title="Morning Walk",
            location=None,
        )

    def test_with_part_and_series(self) -> None:
        result = parse_album_name("2024-06-15 - 01 - Canadian Rockies - Morning Walk")
        assert result == ParsedAlbumName(
            date="2024-06-15",
            part="01",
            private=False,
            series="Canadian Rockies",
            title="Morning Walk",
            location=None,
        )

    def test_with_private_tag(self) -> None:
        result = parse_album_name("2024-06-15 - Beach Day [private]")
        assert result == ParsedAlbumName(
            date="2024-06-15",
            part=None,
            private=True,
            series=None,
            title="Beach Day",
            location=None,
        )

    def test_with_part_series_and_private(self) -> None:
        result = parse_album_name("2024-06-15 - 02 - Vacation - Dinner [private]")
        assert result == ParsedAlbumName(
            date="2024-06-15",
            part="02",
            private=True,
            series="Vacation",
            title="Dinner",
            location=None,
        )

    def test_parenthesized_content_in_title(self) -> None:
        result = parse_album_name("2024-06-15 - Hiking (Day 2)")
        assert result == ParsedAlbumName(
            date="2024-06-15",
            part=None,
            private=False,
            series=None,
            title="Hiking (Day 2)",
            location=None,
        )

    def test_parenthesized_content_with_series(self) -> None:
        result = parse_album_name("2024-06-15 - Alps - Hiking (Day 2)")
        assert result == ParsedAlbumName(
            date="2024-06-15",
            part=None,
            private=False,
            series="Alps",
            title="Hiking (Day 2)",
            location=None,
        )

    def test_series_with_part_after_series(self) -> None:
        result = parse_album_name("2024-06-15 - Trace des Caps - 01 - Anse Caritan")
        assert result == ParsedAlbumName(
            date="2024-06-15",
            part="01",
            private=False,
            series="Trace des Caps",
            title="Anse Caritan",
            location=None,
        )

    def test_returns_none_for_no_date(self) -> None:
        assert parse_album_name("random folder") is None

    def test_year_only(self) -> None:
        result = parse_album_name("2024 - Year Album")
        assert result is not None
        assert result.date == "2024"
        assert result.title == "Year Album"

    def test_year_month(self) -> None:
        result = parse_album_name("2024-06 - Summer")
        assert result is not None
        assert result.date == "2024-06"
        assert result.title == "Summer"

    def test_year_range(self) -> None:
        result = parse_album_name("2023--2024 - Two Years")
        assert result is not None
        assert result.date == "2023--2024"

    def test_mixed_precision_range(self) -> None:
        result = parse_album_name("2024-06--2024-08-15 - Summer Trip")
        assert result is not None
        assert result.date == "2024-06--2024-08-15"

    def test_month_range(self) -> None:
        result = parse_album_name("2024-06--2024-08 - Summer")
        assert result is not None
        assert result.date == "2024-06--2024-08"

    def test_returns_none_for_legacy_day_range(self) -> None:
        assert parse_album_name("2024-06-15-17 - Weekend Trip") is None

    def test_returns_none_for_legacy_enumerated_days(self) -> None:
        assert parse_album_name("2024-06-15,16 - Two Days") is None

    def test_extra_dashes_merged_to_spaces(self) -> None:
        result = parse_album_name("2024-06-15 - Trip - Lake Louise - Morning Walk")
        assert result is not None
        assert result.series == "Trip"
        assert result.title == "Lake Louise Morning Walk"

    def test_comma_in_title_preserved(self) -> None:
        result = parse_album_name("2024-06-15 - BBQ with friends, family")
        assert result is not None
        assert result.title == "BBQ with friends, family"
        assert result.location is None

    def test_location_extracted(self) -> None:
        result = parse_album_name("2024-06-15 - Beach Day @ Malibu")
        assert result == ParsedAlbumName(
            date="2024-06-15",
            part=None,
            private=False,
            series=None,
            title="Beach Day",
            location="Malibu",
        )

    def test_location_with_commas(self) -> None:
        result = parse_album_name("2024-06-15 - Hike @ Banff NP, AB, CA")
        assert result is not None
        assert result.title == "Hike"
        assert result.location == "Banff NP, AB, CA"

    def test_location_with_series_and_private(self) -> None:
        result = parse_album_name(
            "2024-06-15 - 01 - Rockies - Hike @ Banff NP [private]",
        )
        assert result is not None
        assert result.part == "01"
        assert result.series == "Rockies"
        assert result.title == "Hike"
        assert result.location == "Banff NP"
        assert result.private is True

    def test_no_location_without_at(self) -> None:
        result = parse_album_name("2024-06-15 - Beach Day")
        assert result is not None
        assert result.location is None


class TestReconstructName:
    def test_simple(self) -> None:
        parsed = ParsedAlbumName(
            date="2024-06-15",
            part=None,
            private=False,
            series=None,
            title="Beach Day",
            location=None,
        )
        assert reconstruct_name(parsed) == "2024-06-15 - Beach Day"

    def test_with_part(self) -> None:
        parsed = ParsedAlbumName(
            date="2024-06-15",
            part="1",
            private=False,
            series=None,
            title="Walk",
            location=None,
        )
        assert reconstruct_name(parsed) == "2024-06-15 - 01 - Walk"

    def test_with_series(self) -> None:
        parsed = ParsedAlbumName(
            date="2024-06-15",
            part=None,
            private=False,
            series="Rockies",
            title="Hike",
            location=None,
        )
        assert reconstruct_name(parsed) == "2024-06-15 - Rockies - Hike"

    def test_with_private(self) -> None:
        parsed = ParsedAlbumName(
            date="2024-06-15",
            part=None,
            private=True,
            series=None,
            title="Dinner",
            location=None,
        )
        assert reconstruct_name(parsed) == "2024-06-15 - Dinner [private]"

    def test_full(self) -> None:
        parsed = ParsedAlbumName(
            date="2024-06-15",
            part="3",
            private=True,
            series="Vacation",
            title="Beach",
            location=None,
        )
        assert reconstruct_name(parsed) == (
            "2024-06-15 - 03 - Vacation - Beach [private]"
        )

    def test_date_range(self) -> None:
        parsed = ParsedAlbumName(
            date="2024-06-15--2024-06-20",
            part=None,
            private=False,
            series=None,
            title="Trip",
            location=None,
        )
        assert reconstruct_name(parsed) == "2024-06-15--2024-06-20 - Trip"

    def test_with_location(self) -> None:
        parsed = ParsedAlbumName(
            date="2024-06-15",
            part=None,
            private=False,
            series=None,
            title="Hike",
            location="Banff NP, AB, CA",
        )
        assert reconstruct_name(parsed) == "2024-06-15 - Hike @ Banff NP, AB, CA"

    def test_full_with_location(self) -> None:
        parsed = ParsedAlbumName(
            date="2024-06-15",
            part="1",
            private=True,
            series="Rockies",
            title="Hike",
            location="Banff NP",
        )
        assert reconstruct_name(parsed) == (
            "2024-06-15 - 01 - Rockies - Hike @ Banff NP [private]"
        )

    def test_roundtrip_canonical_names(self) -> None:
        canonical_names = [
            "2024-06-15 - Beach Day",
            "2024-06-15 - 01 - Morning Walk",
            "2024-06-15 - Canadian Rockies - Morning Walk",
            "2024-06-15 - 01 - Canadian Rockies - Morning Walk",
            "2024-06-15 - Beach Day [private]",
            "2024-06-15--2024-06-20 - Road Trip",
            "2024 - Year Album",
            "2024-06 - Summer",
            "2023--2024 - Two Years",
            "2024-06--2024-08-15 - Summer Trip",
            "2024-06-15 - Hiking (Day 2)",
            "2024-06-15 - Beach Day (bis)",
            "2024-06-15 - Hike @ Banff NP, AB, CA",
            "2024-06-15 - 01 - Rockies - Hike @ Banff NP [private]",
        ]
        for name in canonical_names:
            parsed = parse_album_name(name)
            assert parsed is not None, f"failed to parse: {name}"
            assert reconstruct_name(parsed) == name, f"roundtrip failed: {name}"


class TestCheckAlbumNaming:
    def test_valid_name_no_issues(self) -> None:
        assert check_album_naming("2024-06-15 - Beach Day") == ()

    def test_valid_with_private(self) -> None:
        assert check_album_naming("2024-06-15 - Beach Day [private]") == ()

    def test_valid_with_part_and_series(self) -> None:
        assert check_album_naming("2024-06-15 - 01 - Trip - Hike") == ()

    def test_valid_date_range(self) -> None:
        assert check_album_naming("2024-06-15--2024-06-20 - Road Trip") == ()

    def test_unparseable(self) -> None:
        issues = check_album_naming("random folder")
        assert len(issues) == 1
        assert issues[0].code == "unparseable"

    def test_valid_year_only(self) -> None:
        assert check_album_naming("2024 - Year Album") == ()

    def test_valid_month_only(self) -> None:
        assert check_album_naming("2024-06 - Summer") == ()

    def test_valid_mixed_range(self) -> None:
        assert check_album_naming("2024-06--2024-08-15 - Summer Trip") == ()

    def test_legacy_date_format_day_range(self) -> None:
        issues = check_album_naming("2024-06-15-17 - Weekend")
        codes = [i.code for i in issues]
        assert NamingIssueCode.INVALID_DATE_FORMAT in codes

    def test_invalid_tag(self) -> None:
        issues = check_album_naming("2024-06-15 - Beach Day [hiking]")
        codes = [i.code for i in issues]
        assert NamingIssueCode.INVALID_TAG in codes

    def test_invalid_tag_format_not_kebab(self) -> None:
        issues = check_album_naming("2024-06-15 - Beach Day [My Tag]")
        codes = [i.code for i in issues]
        assert NamingIssueCode.INVALID_TAG_FORMAT in codes

    def test_non_canonical_spacing(self) -> None:
        # This would parse but reconstruct differently if there were
        # extra dashes in the title — but spacing normalization is handled
        # by the parse/reconstruct roundtrip
        issues = check_album_naming("2024-06-15 - Trip - Sub - Title")
        codes = [i.code for i in issues]
        assert NamingIssueCode.NON_CANONICAL_SPACING in codes

    def test_separator_missing_space_after_part(self) -> None:
        # Parses as title "01- Hike" with no part number.
        codes = [i.code for i in check_album_naming("2024-06-15 - 01- Hike")]
        assert codes == [NamingIssueCode.MALFORMED_SEPARATOR]

    def test_separator_missing_space_before_title(self) -> None:
        codes = [i.code for i in check_album_naming("2024-06-15 - 01 -Hike")]
        assert codes == [NamingIssueCode.MALFORMED_SEPARATOR]

    def test_separator_missing_space_after_series(self) -> None:
        # Parses as title "Rockies- Hike" with no series.
        issues = check_album_naming("2024-06-15 - 01 - Rockies- Hike")
        assert [(i.code, i.text) for i in issues] == [
            (NamingIssueCode.MALFORMED_SEPARATOR, "Rockies- Hike"),
        ]

    def test_arrow_is_fine(self) -> None:
        name = "2024-06-15 - 01 - Banff → Jasper - Lake Louise → Jasper @ AB, CA"

        assert check_album_naming(name) == ()

    def test_two_character_arrow_is_not_normalized(self) -> None:
        issues = check_album_naming("2024-06-15 - Banff -> Jasper")

        assert [(i.code, i.text) for i in issues] == [
            (NamingIssueCode.NOT_NORMALIZED, "2024-06-15 - Banff → Jasper"),
        ]

    def test_decomposed_accents_are_fine(self) -> None:
        assert check_album_naming(normalize("NFD", "2024-06-15 - Été @ Québec")) == ()

    def test_spaced_long_dash_is_reported_not_rewritten(self) -> None:
        issues = check_album_naming("2024-06-15 - Paris \u2013 Lyon")

        assert [(i.code, i.text) for i in issues] == [
            (NamingIssueCode.SPACED_DASH, "Paris \u2013"),
        ]

    def test_name_the_gallery_replaces_words_of_is_not_normalized(self) -> None:
        rules = NameRules.of({"National Park": "NP"}, {})

        issues = check_album_naming("2024-06-15 - Hike @ Banff National Park", rules)

        assert [(i.code, i.text) for i in issues] == [
            (NamingIssueCode.NOT_NORMALIZED, "2024-06-15 - Hike @ Banff NP"),
        ]

    def test_issues_left_once_normalized_are_reported_too(self) -> None:
        issues = check_album_naming("2024-02-30 - Banff  -> Jasper")

        assert [i.code for i in issues] == [
            NamingIssueCode.NOT_NORMALIZED,
            NamingIssueCode.INVALID_DATE,
        ]

    def test_hyphenated_words_are_fine(self) -> None:
        assert check_album_naming("2024-06-15 - Saint-Jean - Hike") == ()
        assert check_album_naming("2024-06--2024-08-15 - Summer Trip") == ()

    def test_parenthesized_content_is_fine(self) -> None:
        assert check_album_naming("2024-06-15 - Beach Day (bis)") == ()
        assert check_album_naming("2024-06-15 - Hiking (Day 2)") == ()

    def test_name_too_long(self) -> None:
        long_title = "A" * 250
        name = f"2024-06-15 - {long_title}"
        issues = check_album_naming(name)
        codes = [i.code for i in issues]
        assert NamingIssueCode.NAME_TOO_LONG in codes

    def test_valid_with_location(self) -> None:
        assert check_album_naming("2024-06-15 - Beach Day @ Malibu, CA") == ()

    def test_valid_with_all_fields(self) -> None:
        assert (
            check_album_naming(
                "2024-06-15 - 01 - Rockies - Hike @ Banff NP, AB, CA [private]",
            )
            == ()
        )

    def test_name_within_limit(self) -> None:
        # 255 bytes exactly (date + separator + title)
        title = "A" * (255 - len("2024-06-15 - "))
        name = f"2024-06-15 - {title}"
        assert len(name.encode("utf-8")) == 255
        issues = check_album_naming(name)
        codes = [i.code for i in issues]
        assert NamingIssueCode.NAME_TOO_LONG not in codes

    def test_part_with_day_date_is_valid(self) -> None:
        assert check_album_naming("2024-06-15 - 01 - Morning Walk") == ()

    def test_part_with_year_date_is_invalid(self) -> None:
        issues = check_album_naming("2024 - 01 - Year Album")
        codes = [i.code for i in issues]
        assert NamingIssueCode.PART_REQUIRES_DAY_DATE in codes

    def test_part_with_month_date_is_invalid(self) -> None:
        issues = check_album_naming("2024-06 - 01 - Summer")
        codes = [i.code for i in issues]
        assert NamingIssueCode.PART_REQUIRES_DAY_DATE in codes

    def test_part_with_day_range_is_invalid(self) -> None:
        issues = check_album_naming("2024-06-15--2024-06-20 - 01 - Road Trip")
        codes = [i.code for i in issues]
        assert NamingIssueCode.PART_REQUIRES_DAY_DATE in codes

    def test_part_with_year_range_is_invalid(self) -> None:
        issues = check_album_naming("2023--2024 - 01 - Two Years")
        codes = [i.code for i in issues]
        assert NamingIssueCode.PART_REQUIRES_DAY_DATE in codes

    def test_part_with_mixed_range_is_invalid(self) -> None:
        issues = check_album_naming("2024-06--2024-08-15 - 01 - Summer Trip")
        codes = [i.code for i in issues]
        assert NamingIssueCode.PART_REQUIRES_DAY_DATE in codes


class TestCheckBatchDateCollisions:
    def test_no_collisions(self) -> None:
        albums = [
            (
                "2024-06-15 - Beach",
                ParsedAlbumName(
                    date="2024-06-15",
                    part="01",
                    private=False,
                    series=None,
                    title="Beach",
                    location=None,
                ),
            ),
            (
                "2024-06-15 - Walk",
                ParsedAlbumName(
                    date="2024-06-15",
                    part="02",
                    private=False,
                    series=None,
                    title="Walk",
                    location=None,
                ),
            ),
        ]
        result = check_batch_date_collisions(albums)
        assert result.success is True

    def test_collision_detected(self) -> None:
        albums = [
            (
                "2024-06-15 - Beach",
                ParsedAlbumName(
                    date="2024-06-15",
                    part=None,
                    private=False,
                    series=None,
                    title="Beach",
                    location=None,
                ),
            ),
            (
                "2024-06-15 - Walk",
                ParsedAlbumName(
                    date="2024-06-15",
                    part=None,
                    private=False,
                    series=None,
                    title="Walk",
                    location=None,
                ),
            ),
        ]
        result = check_batch_date_collisions(albums)
        assert result.success is False
        assert len(result.date_collisions) == 1
        assert result.date_collisions[0][0] == "2024-06-15"

    def test_private_albums_excluded(self) -> None:
        albums = [
            (
                "2024-06-15 - Beach",
                ParsedAlbumName(
                    date="2024-06-15",
                    part=None,
                    private=False,
                    series=None,
                    title="Beach",
                    location=None,
                ),
            ),
            (
                "2024-06-15 - Beach [private]",
                ParsedAlbumName(
                    date="2024-06-15",
                    part=None,
                    private=True,
                    series=None,
                    title="Beach",
                    location=None,
                ),
            ),
        ]
        result = check_batch_date_collisions(albums)
        assert result.success is True

    def test_mixed_parted_and_unparted(self) -> None:
        albums = [
            (
                "2024-06-15 - 01 - Beach",
                ParsedAlbumName(
                    date="2024-06-15",
                    part="01",
                    private=False,
                    series=None,
                    title="Beach",
                    location=None,
                ),
            ),
            (
                "2024-06-15 - Walk",
                ParsedAlbumName(
                    date="2024-06-15",
                    part=None,
                    private=False,
                    series=None,
                    title="Walk",
                    location=None,
                ),
            ),
        ]
        result = check_batch_date_collisions(albums)
        assert result.success is False

    def test_single_album_no_collision(self) -> None:
        albums = [
            (
                "2024-06-15 - Beach",
                ParsedAlbumName(
                    date="2024-06-15",
                    part=None,
                    private=False,
                    series=None,
                    title="Beach",
                    location=None,
                ),
            ),
        ]
        result = check_batch_date_collisions(albums)
        assert result.success is True

    def test_date_ranges_excluded_from_collisions(self) -> None:
        albums = [
            (
                "2024-06-15--2024-06-20 - Trip A",
                ParsedAlbumName(
                    date="2024-06-15--2024-06-20",
                    part=None,
                    private=False,
                    series=None,
                    title="Trip A",
                    location=None,
                ),
            ),
            (
                "2024-06-15--2024-06-20 - Trip B",
                ParsedAlbumName(
                    date="2024-06-15--2024-06-20",
                    part=None,
                    private=False,
                    series=None,
                    title="Trip B",
                    location=None,
                ),
            ),
        ]
        result = check_batch_date_collisions(albums)
        assert result.success is True

    def test_year_and_month_dates_excluded_from_collisions(self) -> None:
        albums = [
            (
                "2024 - Album A",
                ParsedAlbumName(
                    date="2024",
                    part=None,
                    private=False,
                    series=None,
                    title="Album A",
                    location=None,
                ),
            ),
            (
                "2024 - Album B",
                ParsedAlbumName(
                    date="2024",
                    part=None,
                    private=False,
                    series=None,
                    title="Album B",
                    location=None,
                ),
            ),
        ]
        result = check_batch_date_collisions(albums)
        assert result.success is True

    def test_duplicate_parts_on_same_date(self) -> None:
        albums = [
            (
                "2024-06-15 - 01 - Beach",
                ParsedAlbumName(
                    date="2024-06-15",
                    part="01",
                    private=False,
                    series=None,
                    title="Beach",
                    location=None,
                ),
            ),
            (
                "2024-06-15 - 01 - Walk",
                ParsedAlbumName(
                    date="2024-06-15",
                    part="01",
                    private=False,
                    series=None,
                    title="Walk",
                    location=None,
                ),
            ),
            (
                "2024-06-15 - 02 - Dinner",
                ParsedAlbumName(
                    date="2024-06-15",
                    part="02",
                    private=False,
                    series=None,
                    title="Dinner",
                    location=None,
                ),
            ),
        ]
        result = check_batch_date_collisions(albums)
        assert result.success is False
        assert len(result.date_collisions) == 1
        assert result.date_collisions[0][0] == "2024-06-15"
        assert set(result.date_collisions[0][1]) == {
            "2024-06-15 - 01 - Beach",
            "2024-06-15 - 01 - Walk",
            "2024-06-15 - 02 - Dinner",
        }


def _lone(*names: str) -> tuple[str, ...]:
    return find_lone_series(
        [(n, parsed) for n in names if (parsed := parse_album_name(n)) is not None],
    )


class TestLoneSeries:
    @pytest.mark.parametrize(
        "names",
        [
            pytest.param(("2024-07-14 - Lake",), id="no-series"),
            pytest.param(
                ("2024-07-14 - 01 - Peak - Ascent", "2024-07-14 - 02 - Peak - Descent"),
                id="same-day",
            ),
            pytest.param(
                ("2024-07-14 - Tour - Start", "2024-09-21 - Tour - End"),
                id="months-apart",
            ),
            pytest.param(
                (
                    "2024-07-14 - 01 - Peak - Ascent",
                    "2024-07-14--2024-07-16 - Hostel",
                    "2024-07-14 - 03 - Peak - Descent",
                ),
                id="several-days-between",
            ),
        ],
    )
    def test_series_of_several_is_fine(self, names: tuple[str, ...]) -> None:
        assert _lone(*names) == ()

    def test_series_of_one_is_found(self) -> None:
        assert _lone("2024-07-14 - Canmore - Banff", "2024-07-15 - Lake") == (
            "2024-07-14 - Canmore - Banff",
        )

    @pytest.mark.parametrize(
        "between",
        [
            "2024-07-14 - Lake",
            "2024-07-14 - Lake - Swim",
            "2024-07-14 - Lake [private]",
        ],
    )
    def test_same_series_after_another_album_is_another(self, between: str) -> None:
        names = ("2023-12-25 - Christmas - Lunch", "2024-12-25 - Christmas - Lunch")

        assert set(names) <= set(_lone(*names, between))


class TestInvalidDates:
    @pytest.mark.parametrize(
        "name",
        [
            "2024-13-45 - Title",
            "2024-02-30 - Title",
            "2024-13 - Title",
            "2024-08--2024-07 - Backwards",
        ],
    )
    def test_invalid_date_is_a_naming_issue(self, name: str) -> None:
        codes = [i.code for i in check_album_naming(name)]
        assert NamingIssueCode.INVALID_DATE in codes

    def test_valid_dates_have_no_date_issue(self) -> None:
        for name in ("2024-02-29 - Leap", "2024-07--2024-08-03 - Mixed", "2024 - Y"):
            assert check_album_naming(name) == ()


class TestReservedAtSign:
    @pytest.mark.parametrize(
        ("name", "field", "text"),
        [
            ("2024-07-14 - Title@Loc", NameField.TITLE, "Title@Loc"),
            ("2024-07-14 - @ Loc", NameField.TITLE, "@ Loc"),
            ("2024-07-14 - Title @", NameField.TITLE, "Title @"),
            ("2024-07-14 - Trip @ X - Title", NameField.SERIES, "Trip @ X"),
            ("2024-07-14 - Title @ A @ B", NameField.LOCATION, "A @ B"),
            ("2024-07-14 - Title @ A@B", NameField.LOCATION, "A@B"),
        ],
    )
    def test_at_sign_outside_the_location_separator_is_an_issue(
        self,
        name: str,
        field: NameField,
        text: str,
    ) -> None:
        issues = check_album_naming(name)

        assert [
            (i.code, i.field, i.text)
            for i in issues
            if i.code == NamingIssueCode.RESERVED_AT_SIGN
        ] == [(NamingIssueCode.RESERVED_AT_SIGN, field, text)]

    def test_single_location_separator_is_fine(self) -> None:
        assert check_album_naming("2024-07-14 - Trip - Title @ Banff, AB") == ()


class TestCheckNameFields:
    def test_each_field_holding_an_at_sign_is_reported(self) -> None:
        issues = check_name_fields(title="T@", series="S@", location="L@")

        assert [(i.field, i.text) for i in issues] == [
            (NameField.SERIES, "S@"),
            (NameField.TITLE, "T@"),
            (NameField.LOCATION, "L@"),
        ]

    def test_fields_without_an_at_sign_have_no_issue(self) -> None:
        assert check_name_fields(title="Title", series="Trip", location="Paris") == ()


class TestPortableNames:
    def test_each_field_holding_an_unportable_character_is_reported(self) -> None:
        issues = check_album_naming("2024-07-14 - Trip? - Day 1 : Hike @ Banff*, AB")

        assert [(i.code, i.field, i.text) for i in issues] == [
            (NamingIssueCode.UNPORTABLE_CHARACTER, NameField.SERIES, "Trip?"),
            (NamingIssueCode.UNPORTABLE_CHARACTER, NameField.TITLE, "Day 1 : Hike"),
            (NamingIssueCode.UNPORTABLE_CHARACTER, NameField.LOCATION, "Banff*, AB"),
        ]

    def test_dot_at_the_end_of_the_name_is_reported(self) -> None:
        issues = check_album_naming("2024-07-14 - Wait...")

        assert [i.code for i in issues] == [NamingIssueCode.UNPORTABLE_ENDING]

    def test_dot_before_a_location_is_fine(self) -> None:
        assert check_album_naming("2024-07-14 - Wait... @ Banff, AB") == ()

    def test_double_quotes_are_normalized_to_single_ones(self) -> None:
        issues = check_album_naming('2024-07-14 - The "Big" Hike')

        assert [(i.code, i.text) for i in issues] == [
            (NamingIssueCode.NOT_NORMALIZED, "2024-07-14 - The 'Big' Hike"),
        ]


class TestEmptyTitle:
    @pytest.mark.parametrize("name", ["2024-07-14 - ", "2024-07-14 -   "])
    def test_empty_or_blank_title_is_an_issue(self, name: str) -> None:
        codes = [i.code for i in check_album_naming(name)]
        assert NamingIssueCode.EMPTY_TITLE in codes

    def test_blank_title_field_is_an_issue(self) -> None:
        codes = [i.code for i in check_name_fields(title="  ", location="Paris")]
        assert codes == [NamingIssueCode.EMPTY_TITLE]


class TestTagGroups:
    @pytest.mark.parametrize(
        ("name", "text"),
        [
            ("2024-07-14 - X [private] [private]", "[private]"),
            ("2024-07-14 - X [day-2] [private]", "[day-2]"),
            ("2024-07-14 - X @ Banff [private] [private]", "[private]"),
        ],
    )
    def test_second_tag_group_is_an_issue(self, name: str, text: str) -> None:
        issues = check_album_naming(name)

        assert [(i.code, i.text) for i in issues] == [
            (NamingIssueCode.MULTIPLE_TAG_GROUPS, text),
        ]

    @pytest.mark.parametrize(
        "name",
        [
            "2024-07-14 - Trip [day 2] Hike [private]",
            "2024-07-14 - Trip [day 2] Hike",
            "2024-07-14 - X [private]",
        ],
    )
    def test_brackets_inside_a_field_and_one_tag_group_are_fine(
        self,
        name: str,
    ) -> None:
        assert check_tag_groups(name) == ()
        assert check_album_naming(name) == ()


class TestMalformedPart:
    @pytest.mark.parametrize(
        ("name", "digits"),
        [
            ("2024-07-14 - 1 - Title", "1"),
            ("2024-07-14 - 001 - Title", "001"),
            ("2024-07-14 - 1 - Title [private]", "1"),
        ],
    )
    def test_part_that_is_not_two_digits_is_an_issue(
        self,
        name: str,
        digits: str,
    ) -> None:
        issues = check_album_naming(name)

        assert [(i.code, i.text) for i in issues] == [
            (NamingIssueCode.MALFORMED_PART, digits),
        ]

    def test_two_digit_part_is_fine(self) -> None:
        assert check_album_naming("2024-07-14 - 01 - Title") == ()

    def test_digits_alone_as_a_title_are_fine(self) -> None:
        assert check_album_naming("2024-07-14 - 1") == ()

    def test_malformed_part_on_a_month_is_still_an_issue(self) -> None:
        codes = [i.code for i in check_album_naming("2024-07 - 1 - Title")]
        assert codes == [NamingIssueCode.MALFORMED_PART]


class TestSeriesEndingWithTagGroup:
    @pytest.mark.parametrize(
        "name",
        [
            "2024-07-14 - Trip [day-2] - Hike",
            "2024-07-14 - Trip [private] - Hike [private]",
        ],
    )
    def test_series_ending_with_a_bracketed_group_is_an_issue(
        self,
        name: str,
    ) -> None:
        codes = [i.code for i in check_album_naming(name)]
        assert codes == [NamingIssueCode.SERIES_ENDS_WITH_TAG_GROUP]

    def test_brackets_inside_a_series_are_fine(self) -> None:
        assert check_album_naming("2024-07-14 - Trip [day 2] East - Hike") == ()


class TestNormalizeAlbumName:
    def test_words_are_replaced_in_every_field(self) -> None:
        rules = NameRules.of({"Mt": "Mount"}, {})

        name = normalize_album_name("2024-06-15 - 01 - Mt A - Mt B @ Mt C", rules)

        assert name == "2024-06-15 - 01 - Mount A - Mount B @ Mount C"

    def test_places_are_replaced_in_the_location_only(self) -> None:
        rules = NameRules.of({}, {"Alberta": "AB"})

        name = normalize_album_name("2024-06-15 - Alberta @ Banff, Alberta", rules)

        assert name == "2024-06-15 - Alberta @ Banff, AB"

    def test_tag_is_kept(self) -> None:
        rules = NameRules.of({"private": "secret"}, {})

        name = normalize_album_name("2024-06-15 - private trip [private]", rules)

        assert name == "2024-06-15 - secret trip [private]"

    def test_name_photree_would_not_build_back_keeps_its_words(self) -> None:
        """Its " - " in the title would be lost: the user has to choose."""
        rules = NameRules.of({"Mt": "Mount"}, {})

        name = "2024-06-15 - Mt A - B - C"

        assert normalize_album_name(name, rules) == name
