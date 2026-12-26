import pytest

from photree.collection.settings import (
    GivenSettings,
    ListEdit,
    SettingsError,
    SettingsErrorKind,
    parse_period,
    with_settings,
)
from photree.collection.store.protocol import (
    CollectionKind,
    CollectionMetadata,
    EraPeriod,
    ThemeFilter,
    ThemeSuggestions,
    Thread,
)


def _era(thread: Thread | None, periods: list[str]) -> CollectionMetadata:
    return with_settings(
        CollectionMetadata(id="era"),
        CollectionKind.ERA,
        GivenSettings(thread=thread, periods=periods),
    )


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
        with pytest.raises(SettingsError) as raised:
            parse_period(text)
        assert raised.value.kind is SettingsErrorKind.INVALID_PERIOD
        assert raised.value.value == text


class TestEraSettings:
    @pytest.mark.parametrize(
        ("thread", "periods", "kind"),
        [
            (None, ["2024"], SettingsErrorKind.INCOMPLETE_ERA),
            (Thread.PLACE, [], SettingsErrorKind.INCOMPLETE_ERA),
            (
                Thread.PLACE,
                ["2024", "2024-12--"],
                SettingsErrorKind.OVERLAPPING_PERIODS,
            ),
        ],
    )
    def test_refuses_what_makes_no_era(
        self,
        thread: Thread | None,
        periods: list[str],
        kind: SettingsErrorKind,
    ) -> None:
        with pytest.raises(SettingsError) as raised:
            _era(thread, periods)
        assert raised.value.kind is kind

    def test_periods_on_adjacent_days_do_not_overlap(self) -> None:
        era = _era(Thread.PLACE, ["2024-01--2024-06", "2024-07--"])

        assert [p.dates for p in era.periods or []] == ["2024-01--2024-06", "2024-07--"]


class TestThemeSettings:
    @pytest.mark.parametrize(
        ("given", "activities"),
        [((), ["hiking"]), (("skiing", "snowshoeing"), ["skiing", "snowshoeing"])],
        ids=["kept", "replaced"],
    )
    def test_activities_given_replace_those_there(
        self,
        given: tuple[str, ...],
        activities: list[str],
    ) -> None:
        theme = CollectionMetadata(
            id="theme",
            filter=ThemeFilter(activities=["hiking"]),
        )

        updated = with_settings(
            theme,
            CollectionKind.THEME,
            GivenSettings(activities=given),
        )

        assert updated.filter == ThemeFilter(activities=activities)

    def test_one_value_is_added_or_removed_and_the_others_kept(self) -> None:
        theme = CollectionMetadata(
            id="theme",
            filter=ThemeFilter(activities=["hiking", "walk"]),
            suggestions=ThemeSuggestions(words=["Lake"], declined_albums=["x"]),
        )

        updated = with_settings(
            theme,
            CollectionKind.THEME,
            GivenSettings(
                activity_edit=ListEdit(added=["climbing"], removed=["walk"]),
                suggestion_word_edit=ListEdit(added=["Lake", "River"]),
            ),
        )

        assert updated.filter == ThemeFilter(activities=["hiking", "climbing"])
        assert updated.suggestions == ThemeSuggestions(
            words=["Lake", "River"],
            declined_albums=["x"],
        )

    def test_theme_needs_no_filter(self) -> None:
        theme = CollectionMetadata(id="theme")

        assert with_settings(theme, CollectionKind.THEME, GivenSettings()) == theme

    @pytest.mark.parametrize(
        ("kind", "given", "refused"),
        [
            (
                CollectionKind.THEME,
                GivenSettings(activities=(" ",)),
                SettingsErrorKind.EMPTY_FILTER_VALUE,
            ),
            (
                CollectionKind.THEME,
                GivenSettings(activity_edit=ListEdit(removed=["hikking"])),
                SettingsErrorKind.NOT_LISTED,
            ),
            (
                CollectionKind.THEME,
                GivenSettings(thread=Thread.PLACE),
                SettingsErrorKind.WRONG_KIND,
            ),
            (
                CollectionKind.SELECTION,
                GivenSettings(activities=("hiking",)),
                SettingsErrorKind.WRONG_KIND,
            ),
        ],
    )
    def test_refuses_settings_that_do_not_fit(
        self,
        kind: CollectionKind,
        given: GivenSettings,
        refused: SettingsErrorKind,
    ) -> None:
        with pytest.raises(SettingsError) as raised:
            with_settings(CollectionMetadata(id="x"), kind, given)
        assert raised.value.kind is refused
