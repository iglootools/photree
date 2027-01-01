import pytest

from photree.album.naming import check_album_naming
from photree.foundation.naming import NameField, NamingIssue, NamingIssueCode
from photree.foundation.output import format_naming_issue


class TestFormatNamingIssue:
    @pytest.mark.parametrize(
        ("name", "message"),
        [
            (
                "2024-06-15 - Beach [My Tag]",
                'tag "My Tag" is not a valid kebab-case slug',
            ),
            (
                "2024-06-15 - Beach [public]",
                'tag "public" is not allowed (allowed: private)',
            ),
            (
                "2024-02-30 - Beach",
                (
                    'date "2024-02-30" is not a valid calendar date '
                    "or its range ends before it starts"
                ),
            ),
            (
                "2024-06 - 01 - Beach",
                (
                    "part number is only allowed for single-day dates "
                    '(YYYY-MM-DD), got date "2024-06"'
                ),
            ),
            (
                "2024-06-15 - Trip - Sub - Title",
                (
                    "name is not in canonical form "
                    '(expected "2024-06-15 - Trip - Sub Title")'
                ),
            ),
            (
                "2024-06-15 - 01- Hike",
                (
                    '"01- Hike" looks like a " - " separator missing a space '
                    "(part number or series would be read as title text)"
                ),
            ),
            ("Beach", "name does not match expected format"),
            (
                "2024-06-15-16 - Beach",
                (
                    "legacy date format; use YYYY, YYYY-MM, YYYY-MM-DD, "
                    "or ranges with -- (e.g. YYYY-MM-DD--YYYY-MM-DD)"
                ),
            ),
        ],
    )
    def test_issue_of_a_name_renders_its_fields(self, name: str, message: str) -> None:
        assert format_naming_issue(check_album_naming(name)[0]) == message

    def test_name_too_long_renders_its_byte_count(self) -> None:
        issue = NamingIssue(NamingIssueCode.NAME_TOO_LONG, name_bytes=300)

        assert format_naming_issue(issue) == "name is 300 bytes (max 255)"

    def test_reserved_at_sign_names_the_field_and_its_value(self) -> None:
        issue = check_album_naming("2024-07-14 - Title@Loc")[0]

        assert format_naming_issue(issue) == (
            'title "Title@Loc" contains "@", which is reserved for the location: '
            'write " @ " once, between the title and the location'
        )

    @pytest.mark.parametrize(
        ("name", "message"),
        [
            (
                "2024-07-14 - Lunch : why?",
                (
                    'title "Lunch : why?" contains : ?, which Windows drives and '
                    "some cloud storage refuse: write it another way"
                ),
            ),
            (
                "2024-07-14 - Wait...",
                (
                    '"2024-07-14 - Wait..." ends with a dot or a space, which '
                    "Windows drops: remove it"
                ),
            ),
        ],
    )
    def test_unportable_name_says_what_to_change(self, name: str, message: str) -> None:
        assert format_naming_issue(check_album_naming(name)[0]) == message

    def test_empty_title_says_the_title_is_required(self) -> None:
        issue = NamingIssue(NamingIssueCode.EMPTY_TITLE)

        assert format_naming_issue(issue) == "title is required but empty"

    def test_multiple_tag_groups_quotes_the_extra_group(self) -> None:
        issue = check_album_naming("2024-07-14 - X [private] [private]")[0]

        assert format_naming_issue(issue) == (
            '"[private]" reads as a second tag group: put every tag in one group '
            'at the end of the name, e.g. "[private]"'
        )

    def test_short_part_suggests_its_zero_padded_form(self) -> None:
        issue = check_album_naming("2024-07-14 - 1 - Title")[0]

        assert format_naming_issue(issue) == (
            'part number "1" must be exactly two digits (01, 02, ...); write "01"'
        )

    def test_long_part_says_it_must_be_two_digits(self) -> None:
        issue = check_album_naming("2024-07-14 - 001 - Title")[0]

        assert format_naming_issue(issue) == (
            'part number "001" must be exactly two digits (01, 02, ...)'
        )

    def test_series_ending_with_a_tag_group_quotes_the_series(self) -> None:
        issue = check_album_naming("2024-07-14 - Trip [x] - Hike")[0]

        assert format_naming_issue(issue) == (
            'series "Trip [x]" ends with a "[...]" group, which an event '
            "of that name would read as tags: move or remove the brackets"
        )

    def test_separator_in_field_names_the_field(self) -> None:
        issue = NamingIssue(
            NamingIssueCode.SEPARATOR_IN_FIELD,
            "Trip - Day 1",
            field=NameField.TITLE,
        )

        assert format_naming_issue(issue) == (
            'title "Trip - Day 1" contains " - ", the separator after the date: '
            "a collection name has no part or series"
        )
