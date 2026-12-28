from pathlib import Path

import pytest

from photree.collection.id import generate_collection_id
from photree.collection.init import init_collection
from photree.collection.store.metadata import (
    load_collection_metadata,
    save_collection_metadata,
)
from photree.collection.store.protocol import (
    CollectionLifecycle,
    CollectionMembers,
    CollectionMetadata,
    CollectionStrategy,
)
from photree.common.kebab import kebab
from photree.foundation.ids import CollectionId
from photree.foundation.metadata_io import InvalidMetadataError
from tests.fakes import invoke_cli


class TestCollectionInit:
    def test_refuses_a_name_breaking_the_convention(self, tmp_path: Path) -> None:
        col = tmp_path / "2024-13 - Foo [secret]"
        col.mkdir()

        result = invoke_cli(["collection", "init", "-d", str(col)])

        assert result.exit_code == 1, result.output
        assert "Collection name breaks the naming convention" in result.output
        assert 'tag "secret" is not allowed' in result.output
        assert load_collection_metadata(col) is None

    def test_creates_collection_yaml(self, tmp_path: Path) -> None:
        col = tmp_path / "my-collection"
        col.mkdir()
        result = invoke_cli(["collection", "init", "-d", str(col)])
        assert result.exit_code == 0
        assert "Created" in result.output
        assert "Collection ID:" in result.output
        assert load_collection_metadata(col) is not None

    def test_dry_run_writes_nothing(self, tmp_path: Path) -> None:
        col = tmp_path / "my-collection"
        col.mkdir()

        result = invoke_cli(["collection", "init", "-d", str(col), "--dry-run"])

        assert result.exit_code == 0, result.output
        assert result.output.startswith("[dry-run] Would create")
        assert "Collection ID:" not in result.output
        assert load_collection_metadata(col) is None

    def test_defaults_to_manual_explicit(self, tmp_path: Path) -> None:
        col = tmp_path / "my-collection"
        col.mkdir()
        invoke_cli(["collection", "init", "-d", str(col)])
        metadata = load_collection_metadata(col)
        assert metadata is not None
        assert metadata.members == CollectionMembers.MANUAL
        assert metadata.lifecycle == CollectionLifecycle.EXPLICIT

    def test_custom_members_and_lifecycle(self, tmp_path: Path) -> None:
        col = tmp_path / "my-collection"
        col.mkdir()
        result = invoke_cli(
            [
                "collection",
                "init",
                "-d",
                str(col),
                "--members",
                "smart",
                "--lifecycle",
                "implicit",
                "--strategy",
                "album-series",
            ],
        )
        assert result.exit_code == 0
        metadata = load_collection_metadata(col)
        assert metadata is not None
        assert metadata.members == CollectionMembers.SMART
        assert metadata.lifecycle == CollectionLifecycle.IMPLICIT
        assert metadata.strategy == CollectionStrategy.ALBUM_SERIES

    @pytest.mark.parametrize(
        ("options", "strategy"),
        [
            ([], CollectionStrategy.IMPORT),
            (["--members", "smart"], CollectionStrategy.DATE_RANGE),
            (
                ["--members", "smart", "--lifecycle", "implicit"],
                CollectionStrategy.ALBUM_SERIES,
            ),
        ],
    )
    def test_strategy_defaults_to_the_members_and_lifecycle_one(
        self,
        tmp_path: Path,
        options: list[str],
        strategy: CollectionStrategy,
    ) -> None:
        col = tmp_path / "my-collection"
        col.mkdir()

        result = invoke_cli(["collection", "init", "-d", str(col), *options])

        assert result.exit_code == 0, result.output
        assert f"strategy: {kebab(strategy)}" in result.output
        metadata = load_collection_metadata(col)
        assert metadata is not None
        assert metadata.strategy == strategy

    def test_explicit_strategy_wins_over_the_default(self, tmp_path: Path) -> None:
        col = tmp_path / "my-collection"
        col.mkdir()

        result = invoke_cli(
            [
                "collection",
                "init",
                "-d",
                str(col),
                "--members",
                "smart",
                "--strategy",
                "chapter",
            ],
        )

        assert result.exit_code == 0, result.output
        metadata = load_collection_metadata(col)
        assert metadata is not None
        assert metadata.strategy == CollectionStrategy.CHAPTER

    def test_rejects_implicit_manual(self, tmp_path: Path) -> None:
        col = tmp_path / "my-collection"
        col.mkdir()
        result = invoke_cli(
            [
                "collection",
                "init",
                "-d",
                str(col),
                "--members",
                "manual",
                "--lifecycle",
                "implicit",
            ],
        )
        assert result.exit_code == 2
        assert "invalid combination" in result.output

    def test_fails_if_already_initialized(self, tmp_path: Path) -> None:
        col = tmp_path / "my-collection"
        col.mkdir()
        save_collection_metadata(
            col,
            CollectionMetadata(
                id=generate_collection_id(),
                members=CollectionMembers.MANUAL,
                lifecycle=CollectionLifecycle.EXPLICIT,
            ),
        )
        result = invoke_cli(["collection", "init", "-d", str(col)])
        assert result.exit_code == 1
        assert "already initialized" in result.output

    def test_does_not_overwrite_existing_id(self, tmp_path: Path) -> None:
        col = tmp_path / "my-collection"
        col.mkdir()
        original_id = generate_collection_id()
        save_collection_metadata(
            col,
            CollectionMetadata(
                id=original_id,
                members=CollectionMembers.MANUAL,
                lifecycle=CollectionLifecycle.EXPLICIT,
            ),
        )
        invoke_cli(["collection", "init", "-d", str(col)])
        metadata = load_collection_metadata(col)
        assert metadata is not None
        assert metadata.id == original_id

    def test_accepts_collection_dir_option(self, tmp_path: Path) -> None:
        col = tmp_path / "my-collection"
        col.mkdir()
        result = invoke_cli(["collection", "init", "--collection-dir", str(col)])
        assert result.exit_code == 0, result.output
        assert load_collection_metadata(col) is not None

    def test_refuses_corrupt_metadata(self, tmp_path: Path) -> None:
        # Regression: a corrupt collection.yaml was treated as absent, so init
        # overwrote it with a fresh ID and orphaned every reference.
        col = tmp_path / "my-collection"
        yaml_path = col / ".photree" / "collection.yaml"
        yaml_path.parent.mkdir(parents=True)
        yaml_path.write_text("- truncated\n", encoding="utf-8")

        result = invoke_cli(["collection", "init", "-c", str(col)])

        # The error propagates to the entry point (photree.cli.main), which
        # renders it; invoke_cli runs the bare app, so it surfaces here.
        assert isinstance(result.exception, InvalidMetadataError)
        assert result.exception.path == yaml_path
        assert yaml_path.read_text(encoding="utf-8") == "- truncated\n"


class TestInitCollection:
    def test_uses_injected_id(self, tmp_path: Path) -> None:
        metadata = init_collection(
            tmp_path,
            members=CollectionMembers.MANUAL,
            lifecycle=CollectionLifecycle.EXPLICIT,
            strategy=CollectionStrategy.IMPORT,
            new_id=lambda: CollectionId("fixed-id"),
        )
        assert metadata.id == "fixed-id"
        loaded = load_collection_metadata(tmp_path)
        assert loaded is not None
        assert loaded.id == "fixed-id"
