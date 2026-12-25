import pytest

from photree.album.naming import NamingIssueCode
from photree.gps_track.naming import (
    ParsedGpsTrackName,
    check_gps_track_naming,
    is_source_name,
    parse_gps_track_name,
)


class TestParseGpsTrackName:
    @pytest.mark.parametrize(
        ("name", "expected"),
        [
            ("2024-07-14", ParsedGpsTrackName("2024-07-14", None, "")),
            ("2024-07-14 - Lake", ParsedGpsTrackName("2024-07-14", None, "Lake")),
            ("2024-07-14 - 02", ParsedGpsTrackName("2024-07-14", "02", "")),
            (
                "2024-07-14 - 02 - Lake 2-1",
                ParsedGpsTrackName("2024-07-14", "02", "Lake 2-1"),
            ),
        ],
    )
    def test_reads_each_form(self, name: str, expected: ParsedGpsTrackName) -> None:
        assert parse_gps_track_name(name) == expected
        assert check_gps_track_naming(name) == ()

    @pytest.mark.parametrize("name", ["2024", "2024-07", "Lake", "2024-07-14 Lake"])
    def test_needs_a_day(self, name: str) -> None:
        assert parse_gps_track_name(name) is None


class TestCheckGpsTrackNaming:
    @pytest.mark.parametrize(
        ("name", "code"),
        [
            ("2024-07-14--2024-07-15 - Lake", NamingIssueCode.UNPARSEABLE),
            ("2024-02-30 - Lake", NamingIssueCode.INVALID_DATE),
            ("2024-07-14 - 1 - Lake", NamingIssueCode.MALFORMED_PART),
            ("2024-07-14 - Big  lake", NamingIssueCode.NON_CANONICAL_SPACING),
        ],
    )
    def test_reports_a_bad_name(self, name: str, code: NamingIssueCode) -> None:
        assert [i.code for i in check_gps_track_naming(name)] == [code]


@pytest.mark.parametrize(
    ("text", "valid"),
    [("oregon-550", True), ("strava", True), ("Oregon 550", False), ("a/b", False)],
)
def test_source_name_is_a_slug(text: str, *, valid: bool) -> None:
    assert is_source_name(text) is valid
