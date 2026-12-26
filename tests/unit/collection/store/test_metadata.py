from pathlib import Path

import pytest

from photree.collection.id import generate_collection_id
from photree.collection.store.metadata import (
    load_collection_metadata,
    save_collection_metadata,
)
from photree.collection.store.protocol import (
    COLLECTION_YAML,
    CollectionMetadata,
    EraPeriod,
)
from photree.foundation.layout import PHOTREE_DIR
from photree.foundation.metadata_io import InvalidMetadataError


class TestCollectionMetadata:
    def test_save_and_load_roundtrip(self, tmp_path: Path) -> None:
        collection_dir = tmp_path / "my-collection"
        collection_dir.mkdir()
        metadata = CollectionMetadata(
            id=generate_collection_id(),
        )
        save_collection_metadata(collection_dir, metadata)
        loaded = load_collection_metadata(collection_dir)
        assert loaded == metadata

    def test_load_returns_none_when_missing(self, tmp_path: Path) -> None:
        assert load_collection_metadata(tmp_path) is None

    def test_members_default_to_empty(self, tmp_path: Path) -> None:
        collection_dir = tmp_path / "col"
        collection_dir.mkdir()
        metadata = CollectionMetadata(
            id=generate_collection_id(),
        )
        save_collection_metadata(collection_dir, metadata)
        loaded = load_collection_metadata(collection_dir)
        assert loaded is not None
        assert loaded.albums == []
        assert loaded.collections == []
        assert loaded.images == []
        assert loaded.videos == []

    def test_members_persisted(self, tmp_path: Path) -> None:
        collection_dir = tmp_path / "col"
        collection_dir.mkdir()
        album_id = "0192d4e1-7c3f-7b4a-8c5e-f6a7b8c9d0e1"
        image_id = "0192d4e1-7c3f-7b4a-8c5e-f6a7b8c9d0e2"
        metadata = CollectionMetadata(
            id=generate_collection_id(),
            albums=[album_id],
            images=[image_id],
        )
        save_collection_metadata(collection_dir, metadata)
        loaded = load_collection_metadata(collection_dir)
        assert loaded is not None
        assert loaded.albums == [album_id]
        assert loaded.images == [image_id]
        assert loaded.collections == []
        assert loaded.videos == []

    def test_creates_photree_dir(self, tmp_path: Path) -> None:
        collection_dir = tmp_path / "col"
        collection_dir.mkdir()
        metadata = CollectionMetadata(
            id=generate_collection_id(),
        )
        save_collection_metadata(collection_dir, metadata)
        assert (collection_dir / PHOTREE_DIR / COLLECTION_YAML).is_file()

    def test_settings_of_an_older_version_are_ignored(self, tmp_path: Path) -> None:
        metadata = CollectionMetadata(
            id=generate_collection_id(),
        )
        save_collection_metadata(tmp_path, metadata)
        path = tmp_path / PHOTREE_DIR / COLLECTION_YAML
        path.write_text(path.read_text() + "members: smart\nlifecycle: implicit\n")

        assert load_collection_metadata(tmp_path) == metadata


class TestEraMetadata:
    def _write(self, collection_dir: Path, periods: str) -> None:
        path = collection_dir / PHOTREE_DIR / COLLECTION_YAML
        path.parent.mkdir()
        path.write_text(f"id: x\nthread: place\nperiods:\n{periods}", encoding="utf-8")

    def test_dates_yaml_reads_as_something_else_are_text(self, tmp_path: Path) -> None:
        self._write(
            tmp_path,
            "- dates: 2019\n- dates: 2024-07-14\n- dates: 2025--\n  title: 2025\n",
        )

        loaded = load_collection_metadata(tmp_path)

        assert loaded is not None
        assert loaded.periods == [
            EraPeriod(dates="2019"),
            EraPeriod(dates="2024-07-14"),
            EraPeriod(dates="2025--", title="2025"),
        ]
        save_collection_metadata(tmp_path, loaded)
        assert load_collection_metadata(tmp_path) == loaded

    @pytest.mark.parametrize(
        "periods",
        [
            "- dates: 2024-13\n",
            "- dates: true\n",
            "- dates: 2024\n- dates: 2024-07--\n",
            "- dates: 2024\n  title: a/b\n",
        ],
    )
    def test_periods_that_make_no_era_raise(
        self,
        tmp_path: Path,
        periods: str,
    ) -> None:
        self._write(tmp_path, periods)

        with pytest.raises(InvalidMetadataError):
            load_collection_metadata(tmp_path)

    def test_other_collections_have_no_era_settings(self, tmp_path: Path) -> None:
        save_collection_metadata(tmp_path, CollectionMetadata(id="x"))

        content = (tmp_path / PHOTREE_DIR / COLLECTION_YAML).read_text()
        assert "thread" not in content
        assert "periods" not in content


class TestCorruptCollectionMetadata:
    def test_non_mapping_raises(self, tmp_path: Path) -> None:
        path = tmp_path / PHOTREE_DIR / COLLECTION_YAML
        path.parent.mkdir()
        path.write_text("- a list\n", encoding="utf-8")

        with pytest.raises(InvalidMetadataError) as exc_info:
            load_collection_metadata(tmp_path)

        assert exc_info.value.path == path

    def test_empty_file_raises(self, tmp_path: Path) -> None:
        path = tmp_path / PHOTREE_DIR / COLLECTION_YAML
        path.parent.mkdir()
        path.write_text("", encoding="utf-8")

        with pytest.raises(InvalidMetadataError):
            load_collection_metadata(tmp_path)

    def test_invalid_field_raises(self, tmp_path: Path) -> None:
        path = tmp_path / PHOTREE_DIR / COLLECTION_YAML
        path.parent.mkdir()
        path.write_text(
            "id: x\nalbums: not-a-list\n",
            encoding="utf-8",
        )

        with pytest.raises(InvalidMetadataError):
            load_collection_metadata(tmp_path)
