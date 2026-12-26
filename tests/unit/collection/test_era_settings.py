import pytest

from photree.collection.era_settings import (
    EraSettingsError,
    EraSettingsErrorKind,
    build_era_settings,
    parse_period,
)
from photree.collection.store.protocol import EraPeriod


class TestParsePeriod:
    @pytest.mark.parametrize(
        ("text", "period"),
        [
            ("2024-07--2024-09", EraPeriod(dates="2024-07--2024-09")),
            ("2024-07--", EraPeriod(dates="2024-07--")),
            ("2024 - First year", EraPeriod(dates="2024", title="First year")),
        ],
    )
    def test_reads_the_dates_and_the_title(self, text: str, period: EraPeriod) -> None:
        assert parse_period(text) == period

    @pytest.mark.parametrize("text", ["Summer", "2024-13", "2024 - ", "2024 - a/b"])
    def test_refuses_what_is_no_period(self, text: str) -> None:
        with pytest.raises(EraSettingsError) as raised:
            parse_period(text)
        assert raised.value.kind is EraSettingsErrorKind.INVALID_PERIOD
        assert raised.value.value == text


class TestBuildEraSettings:
    @pytest.mark.parametrize(
        ("thread", "periods", "kind"),
        [
            (None, ["2024"], EraSettingsErrorKind.INCOMPLETE),
            ("place", [], EraSettingsErrorKind.INCOMPLETE),
            ("a/b", ["2024"], EraSettingsErrorKind.INVALID_THREAD),
            ("", ["2024"], EraSettingsErrorKind.INVALID_THREAD),
            (
                "place",
                ["2024", "2024-12--"],
                EraSettingsErrorKind.OVERLAPPING_PERIODS,
            ),
        ],
    )
    def test_refuses_what_makes_no_era(
        self,
        thread: str | None,
        periods: list[str],
        kind: EraSettingsErrorKind,
    ) -> None:
        with pytest.raises(EraSettingsError) as raised:
            build_era_settings(thread, periods)
        assert raised.value.kind is kind

    def test_periods_on_adjacent_days_do_not_overlap(self) -> None:
        settings = build_era_settings("place", ["2024-01--2024-06", "2024-07--"])

        assert [p.dates for p in settings.periods] == ["2024-01--2024-06", "2024-07--"]
