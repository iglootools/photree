from pathlib import Path

import pytest

from photree.album.store.album_id import (
    AlbumIdAction,
    AlbumIdResult,
    assign_album_id,
    plan_album_id,
    plan_album_id_assignment,
)
from photree.album.store.metadata import load_album_metadata, save_album_metadata
from photree.album.store.protocol import AlbumMetadata
from photree.foundation.ids import AlbumId

_OLD = AlbumId("old")
_NEW = AlbumId("new")


class TestPlanAlbumId:
    @pytest.mark.parametrize(
        ("metadata", "replace", "action"),
        [
            (None, False, AlbumIdAction.CREATE),
            (None, True, AlbumIdAction.CREATE),
            (AlbumMetadata(id=_OLD), False, AlbumIdAction.KEEP),
            (AlbumMetadata(id=_OLD), True, AlbumIdAction.REPLACE),
        ],
    )
    def test_action_follows_the_metadata_and_replace(
        self,
        metadata: AlbumMetadata | None,
        *,
        replace: bool,
        action: AlbumIdAction,
    ) -> None:
        assert plan_album_id(metadata, replace=replace) is action


class TestAssignAlbumId:
    def test_album_without_id_gets_one(self, tmp_path: Path) -> None:
        result = assign_album_id(tmp_path, new_id=lambda: _NEW)

        assert result == AlbumIdResult(AlbumIdAction.CREATE, None, _NEW)
        assert load_album_metadata(tmp_path) == AlbumMetadata(id=_NEW)

    def test_album_with_id_keeps_it(self, tmp_path: Path) -> None:
        save_album_metadata(tmp_path, AlbumMetadata(id=_OLD))

        result = assign_album_id(tmp_path, new_id=lambda: _NEW)

        assert result == AlbumIdResult(AlbumIdAction.KEEP, _OLD, _OLD)
        assert load_album_metadata(tmp_path) == AlbumMetadata(id=_OLD)

    def test_replace_writes_a_new_id(self, tmp_path: Path) -> None:
        save_album_metadata(tmp_path, AlbumMetadata(id=_OLD))

        result = assign_album_id(tmp_path, replace=True, new_id=lambda: _NEW)

        assert result == AlbumIdResult(AlbumIdAction.REPLACE, _OLD, _NEW)
        assert load_album_metadata(tmp_path) == AlbumMetadata(id=_NEW)

    def test_plan_decides_and_writes_nothing(self, tmp_path: Path) -> None:
        result = plan_album_id_assignment(tmp_path).result()

        assert result == AlbumIdResult(AlbumIdAction.CREATE, None, None)
        assert load_album_metadata(tmp_path) is None

    def test_assignment_carries_out_the_plans_action(self, tmp_path: Path) -> None:
        planned = plan_album_id_assignment(tmp_path)

        result = assign_album_id(tmp_path, new_id=lambda: _NEW)

        assert (result.action, result.previous_id) == (
            planned.action,
            planned.previous_id,
        )
