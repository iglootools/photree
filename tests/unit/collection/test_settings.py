import pytest

from photree.collection.settings import (
    CollectionSettingsPlan,
    plan_collection_settings,
)
from photree.collection.store.protocol import (
    CollectionLifecycle,
    CollectionMembers,
    CollectionMetadata,
    CollectionStrategy,
)

_MANUAL = CollectionMetadata(
    id="c",
    members=CollectionMembers.MANUAL,
    lifecycle=CollectionLifecycle.EXPLICIT,
    strategy=CollectionStrategy.IMPORT,
)
_SMART = _MANUAL.model_copy(
    update={
        "members": CollectionMembers.SMART,
        "strategy": CollectionStrategy.DATE_RANGE,
    },
)
_IMPLICIT = CollectionMetadata(
    id="c",
    members=CollectionMembers.SMART,
    lifecycle=CollectionLifecycle.IMPLICIT,
    strategy=CollectionStrategy.ALBUM_SERIES,
)


class TestPlanCollectionSettings:
    @pytest.mark.parametrize("current", [_MANUAL, _SMART])
    def test_converting_to_implicit_infers_smart_album_series(
        self,
        current: CollectionMetadata,
    ) -> None:
        plan = plan_collection_settings(
            current,
            members=None,
            lifecycle=CollectionLifecycle.IMPLICIT,
            strategy=None,
        )

        assert plan == CollectionSettingsPlan(
            CollectionMembers.SMART,
            CollectionLifecycle.IMPLICIT,
            CollectionStrategy.ALBUM_SERIES,
            inferred=frozenset({"members", "strategy"}),
        )

    def test_converting_to_explicit_infers_manual_import(self) -> None:
        plan = plan_collection_settings(
            _IMPLICIT,
            members=None,
            lifecycle=CollectionLifecycle.EXPLICIT,
            strategy=None,
        )

        assert plan == CollectionSettingsPlan(
            CollectionMembers.MANUAL,
            CollectionLifecycle.EXPLICIT,
            CollectionStrategy.IMPORT,
            inferred=frozenset({"members", "strategy"}),
        )

    def test_given_members_win_and_the_strategy_follows_them(self) -> None:
        plan = plan_collection_settings(
            _IMPLICIT,
            members=CollectionMembers.SMART,
            lifecycle=CollectionLifecycle.EXPLICIT,
            strategy=None,
        )

        assert plan == CollectionSettingsPlan(
            CollectionMembers.SMART,
            CollectionLifecycle.EXPLICIT,
            CollectionStrategy.DATE_RANGE,
            inferred=frozenset({"strategy"}),
        )

    def test_given_strategy_wins(self) -> None:
        plan = plan_collection_settings(
            _IMPLICIT,
            members=CollectionMembers.SMART,
            lifecycle=CollectionLifecycle.EXPLICIT,
            strategy=CollectionStrategy.CHAPTER,
        )

        assert plan.strategy == CollectionStrategy.CHAPTER
        assert plan.inferred == frozenset()

    def test_same_lifecycle_keeps_the_settings_not_given(self) -> None:
        plan = plan_collection_settings(
            _SMART,
            members=None,
            lifecycle=CollectionLifecycle.EXPLICIT,
            strategy=None,
        )

        assert plan == CollectionSettingsPlan(
            CollectionMembers.SMART,
            CollectionLifecycle.EXPLICIT,
            CollectionStrategy.DATE_RANGE,
        )
