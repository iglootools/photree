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
from photree.foundation.activity import Activity

_HIKING = Activity("hiking")
_SKIING = Activity("skiing")
_SNOWSHOEING = Activity("snowshoeing")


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

    @pytest.mark.parametrize(
        "text",
        ["Summer", "2024-13", "2024 - ", "2024 - a/b", "2024 - a: b", "2024 - a."],
    )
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
        [((), [_HIKING]), ((_SKIING, _SNOWSHOEING), [_SKIING, _SNOWSHOEING])],
        ids=["kept", "replaced"],
    )
    def test_activities_given_replace_those_there(
        self,
        given: tuple[Activity, ...],
        activities: list[Activity],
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

    def test_filter_does_not_join_a_list_made_by_hand(self) -> None:
        listed = CollectionMetadata(id="theme", albums=["lake"], collections=["trip"])

        with pytest.raises(SettingsError) as raised:
            with_settings(
                listed,
                CollectionKind.THEME,
                GivenSettings(activities=(Activity("hiking"),)),
            )

        assert raised.value.kind is SettingsErrorKind.LISTED_MEMBERS

    def test_filter_replaces_a_list_to_discard(self) -> None:
        listed = CollectionMetadata(id="theme", albums=["lake"], collections=["trip"])

        updated = with_settings(
            listed,
            CollectionKind.THEME,
            GivenSettings(activities=(Activity("hiking"),), discard_list=True),
        )

        assert updated == CollectionMetadata(
            id="theme",
            filter=ThemeFilter(activities=["hiking"]),
        )

    def test_activities_of_an_event_replace_the_ones_there(self) -> None:
        event = CollectionMetadata(id="event", activities=["trip"])

        updated = with_settings(
            event,
            CollectionKind.EVENT,
            GivenSettings(activities=(Activity("wedding"), Activity("road-trip"))),
        )

        assert updated.activities == ["wedding", "road-trip"]
        assert updated.filter is None
        assert with_settings(event, CollectionKind.EVENT, GivenSettings()) == event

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
                activity_edit=ListEdit(
                    added=[Activity("climbing")],
                    removed=[Activity("walk")],
                ),
                suggestion_word_edit=ListEdit(added=["Lake", "River"]),
            ),
        )

        assert updated.filter == ThemeFilter(activities=["hiking", "climbing"])
        assert updated.suggestions == ThemeSuggestions(
            words=["Lake", "River"],
            declined_albums=["x"],
        )

    def test_one_activity_of_an_event_is_added_or_removed(self) -> None:
        event = CollectionMetadata(id="event", activities=["trip"])

        added = with_settings(
            event,
            CollectionKind.EVENT,
            GivenSettings(activity_edit=ListEdit(added=[Activity("road-trip")])),
        )
        removed = with_settings(
            event,
            CollectionKind.EVENT,
            GivenSettings(activity_edit=ListEdit(removed=[Activity("trip")])),
        )

        assert added.activities == ["trip", "road-trip"]
        assert removed.activities is None

    def test_theme_needs_no_filter(self) -> None:
        theme = CollectionMetadata(id="theme")

        assert with_settings(theme, CollectionKind.THEME, GivenSettings()) == theme

    @pytest.mark.parametrize(
        ("kind", "given", "refused"),
        [
            (
                CollectionKind.THEME,
                GivenSettings(discard_list=True),
                SettingsErrorKind.DISCARD_WITHOUT_FILTER,
            ),
            (
                CollectionKind.EVENT,
                GivenSettings(discard_list=True),
                SettingsErrorKind.WRONG_KIND,
            ),
            (
                CollectionKind.THEME,
                GivenSettings(activities=(Activity(" "),)),
                SettingsErrorKind.EMPTY_FILTER_VALUE,
            ),
            (
                CollectionKind.EVENT,
                GivenSettings(activities=(Activity(""),)),
                SettingsErrorKind.EMPTY_FILTER_VALUE,
            ),
            (
                CollectionKind.EVENT,
                GivenSettings(activities=(Activity("trip"),), thread=Thread.PLACE),
                SettingsErrorKind.WRONG_KIND,
            ),
            (
                CollectionKind.THEME,
                GivenSettings(activity_edit=ListEdit(removed=[Activity("hikking")])),
                SettingsErrorKind.NOT_LISTED,
            ),
            (
                CollectionKind.THEME,
                GivenSettings(thread=Thread.PLACE),
                SettingsErrorKind.WRONG_KIND,
            ),
            (
                CollectionKind.SELECTION,
                GivenSettings(activities=(Activity("hiking"),)),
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
