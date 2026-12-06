from pathlib import Path

import pytest

from photree.collection.settings import (
    CollectionSettingsError,
    CollectionSettingsErrorKind,
    plan_collection_settings_update,
    update_collection_settings,
)
from photree.collection.store.metadata import load_collection_metadata
from photree.collection.store.protocol import (
    CollectionLifecycle,
    CollectionMembers,
    CollectionStrategy,
)
from tests.testkit import make_collection

_NAME = "2024-07 - Summer"


def _smart_collection(parent: Path) -> tuple[Path, str]:
    return make_collection(
        parent,
        _NAME,
        members=CollectionMembers.SMART,
        strategy=CollectionStrategy.DATE_RANGE,
    )


class TestUpdateCollectionSettings:
    def test_writes_the_settings_given(self, tmp_path: Path) -> None:
        collection_dir, _ = _smart_collection(tmp_path)

        update = update_collection_settings(
            collection_dir,
            members=None,
            lifecycle=None,
            strategy=CollectionStrategy.CHAPTER,
        )

        assert update.changed
        assert load_collection_metadata(collection_dir) == update.updated
        assert update.updated.strategy is CollectionStrategy.CHAPTER

    def test_dry_run_writes_nothing(self, tmp_path: Path) -> None:
        collection_dir, _ = _smart_collection(tmp_path)
        before = load_collection_metadata(collection_dir)

        update = plan_collection_settings_update(
            collection_dir,
            members=None,
            lifecycle=None,
            strategy=CollectionStrategy.CHAPTER,
        )

        assert update.changed
        assert load_collection_metadata(collection_dir) == before
        assert (
            update_collection_settings(
                collection_dir,
                members=None,
                lifecycle=None,
                strategy=CollectionStrategy.CHAPTER,
            )
            == update
        )

    def test_missing_metadata_is_refused(self, tmp_path: Path) -> None:
        with pytest.raises(CollectionSettingsError) as raised:
            update_collection_settings(
                tmp_path,
                members=None,
                lifecycle=None,
                strategy=CollectionStrategy.CHAPTER,
            )

        assert raised.value.kind is CollectionSettingsErrorKind.NO_METADATA

    def test_invalid_combination_is_refused_with_its_plan(
        self,
        tmp_path: Path,
    ) -> None:
        collection_dir, _ = make_collection(tmp_path, _NAME)

        with pytest.raises(CollectionSettingsError) as raised:
            update_collection_settings(
                collection_dir,
                members=CollectionMembers.MANUAL,
                lifecycle=CollectionLifecycle.IMPLICIT,
                strategy=None,
            )

        assert raised.value.kind is CollectionSettingsErrorKind.INVALID_CONFIG
        assert raised.value.plan is not None

    def test_switch_to_smart_dropping_media_needs_force(self, tmp_path: Path) -> None:
        collection_dir, _ = make_collection(tmp_path, _NAME, images=("img-1",))

        with pytest.raises(CollectionSettingsError) as raised:
            update_collection_settings(
                collection_dir,
                members=CollectionMembers.SMART,
                lifecycle=None,
                strategy=CollectionStrategy.DATE_RANGE,
            )
        forced = update_collection_settings(
            collection_dir,
            members=CollectionMembers.SMART,
            lifecycle=None,
            strategy=CollectionStrategy.DATE_RANGE,
            force=True,
        )

        assert raised.value.kind is CollectionSettingsErrorKind.DROPS_MEDIA
        assert (raised.value.dropped_images, raised.value.dropped_videos) == (1, 0)
        assert (forced.dropped_images, forced.dropped_videos) == (1, 0)
        assert forced.updated.members is CollectionMembers.SMART
