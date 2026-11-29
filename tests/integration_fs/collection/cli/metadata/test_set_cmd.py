from pathlib import Path

from typer.testing import Result

from photree.collection.id import generate_collection_id
from photree.collection.refresh import refresh_collections
from photree.collection.store.collection_discovery import discover_collections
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
from tests.fakes import invoke_cli
from tests.testkit import make_gallery, make_gallery_album


def _init_collection(
    collection_dir: Path,
    members: CollectionMembers = CollectionMembers.MANUAL,
    lifecycle: CollectionLifecycle = CollectionLifecycle.EXPLICIT,
    strategy: CollectionStrategy = CollectionStrategy.IMPORT,
) -> None:
    save_collection_metadata(
        collection_dir,
        CollectionMetadata(
            id=generate_collection_id(),
            members=members,
            lifecycle=lifecycle,
            strategy=strategy,
        ),
    )


def _set(collection_dir: Path, *options: str) -> Result:
    return invoke_cli(
        ["collection", "metadata", "set", "-d", str(collection_dir), *options],
    )


def _settings(
    collection_dir: Path,
) -> tuple[CollectionMembers, CollectionLifecycle, CollectionStrategy]:
    loaded = load_collection_metadata(collection_dir)
    assert loaded is not None
    return (loaded.members, loaded.lifecycle, loaded.strategy)


class TestCollectionMetadataSet:
    def test_updates_members(self, tmp_path: Path) -> None:
        _init_collection(tmp_path, members=CollectionMembers.MANUAL)
        result = invoke_cli(
            [
                "collection",
                "metadata",
                "set",
                "-d",
                str(tmp_path),
                "--members",
                "smart",
                "--strategy",
                "date-range",
            ],
        )
        assert result.exit_code == 0
        assert "members: manual -> smart" in result.output
        loaded = load_collection_metadata(tmp_path)
        assert loaded is not None
        assert loaded.members == CollectionMembers.SMART

    def test_dry_run_leaves_the_metadata_unchanged(self, tmp_path: Path) -> None:
        _init_collection(tmp_path, members=CollectionMembers.MANUAL)
        before = load_collection_metadata(tmp_path)

        result = invoke_cli(
            [
                "collection",
                "metadata",
                "set",
                "-d",
                str(tmp_path),
                "--members",
                "smart",
                "--strategy",
                "date-range",
                "--dry-run",
            ],
        )

        assert result.exit_code == 0, result.output
        assert result.output.startswith("[dry-run] Would update")
        assert "members: manual -> smart" in result.output
        assert load_collection_metadata(tmp_path) == before

    def test_lifecycle_implicit_alone_infers_smart_album_series(
        self,
        tmp_path: Path,
    ) -> None:
        _init_collection(tmp_path)

        result = _set(tmp_path, "--lifecycle", "implicit")

        assert result.exit_code == 0, result.output
        assert "members: manual -> smart (inferred from --lifecycle)" in result.output
        assert (
            "strategy: import -> album-series (inferred from --lifecycle)"
            in result.output
        )
        assert _settings(tmp_path) == (
            CollectionMembers.SMART,
            CollectionLifecycle.IMPLICIT,
            CollectionStrategy.ALBUM_SERIES,
        )

    def test_lifecycle_explicit_alone_keeps_the_members_as_a_manual_list(
        self,
        tmp_path: Path,
    ) -> None:
        save_collection_metadata(
            tmp_path,
            CollectionMetadata(
                id=generate_collection_id(),
                members=CollectionMembers.SMART,
                lifecycle=CollectionLifecycle.IMPLICIT,
                strategy=CollectionStrategy.ALBUM_SERIES,
                albums=["album-1", "album-2"],
            ),
        )

        result = _set(tmp_path, "--lifecycle", "explicit")

        assert result.exit_code == 0, result.output
        assert _settings(tmp_path) == (
            CollectionMembers.MANUAL,
            CollectionLifecycle.EXPLICIT,
            CollectionStrategy.IMPORT,
        )
        loaded = load_collection_metadata(tmp_path)
        assert loaded is not None
        assert loaded.albums == ["album-1", "album-2"]

    def test_dry_run_shows_the_inferred_values(self, tmp_path: Path) -> None:
        _init_collection(tmp_path)

        result = _set(tmp_path, "--lifecycle", "implicit", "--dry-run")

        assert result.exit_code == 0, result.output
        assert "members: manual -> smart (inferred from --lifecycle)" in result.output
        assert _settings(tmp_path)[1] == CollectionLifecycle.EXPLICIT

    def test_given_members_override_the_inferred_ones(self, tmp_path: Path) -> None:
        _init_collection(tmp_path)

        result = _set(tmp_path, "--lifecycle", "implicit", "--members", "manual")

        assert result.exit_code == 2
        assert "invalid combination" in result.output

    def test_updates_lifecycle_to_implicit_with_smart(self, tmp_path: Path) -> None:
        _init_collection(
            tmp_path,
            members=CollectionMembers.SMART,
            lifecycle=CollectionLifecycle.EXPLICIT,
            strategy=CollectionStrategy.DATE_RANGE,
        )
        result = invoke_cli(
            [
                "collection",
                "metadata",
                "set",
                "-d",
                str(tmp_path),
                "--lifecycle",
                "implicit",
                "--strategy",
                "album-series",
            ],
        )
        assert result.exit_code == 0
        loaded = load_collection_metadata(tmp_path)
        assert loaded is not None
        assert loaded.lifecycle == CollectionLifecycle.IMPLICIT

    def test_updates_all(self, tmp_path: Path) -> None:
        _init_collection(tmp_path)
        result = invoke_cli(
            [
                "collection",
                "metadata",
                "set",
                "-d",
                str(tmp_path),
                "--members",
                "smart",
                "--lifecycle",
                "implicit",
                "--strategy",
                "album-series",
            ],
        )
        assert result.exit_code == 0
        loaded = load_collection_metadata(tmp_path)
        assert loaded is not None
        assert loaded.members == CollectionMembers.SMART
        assert loaded.lifecycle == CollectionLifecycle.IMPLICIT
        assert loaded.strategy == CollectionStrategy.ALBUM_SERIES

    def test_no_change_when_same_values(self, tmp_path: Path) -> None:
        _init_collection(tmp_path)
        result = invoke_cli(
            [
                "collection",
                "metadata",
                "set",
                "-d",
                str(tmp_path),
                "--members",
                "manual",
            ],
        )
        assert result.exit_code == 0
        assert "already up to date" in result.output

    def test_fails_without_init(self, tmp_path: Path) -> None:
        result = invoke_cli(
            [
                "collection",
                "metadata",
                "set",
                "-d",
                str(tmp_path),
                "--members",
                "smart",
            ],
        )
        assert result.exit_code == 1

    def test_fails_when_no_fields_specified(self, tmp_path: Path) -> None:
        _init_collection(tmp_path)
        result = invoke_cli(["collection", "metadata", "set", "-d", str(tmp_path)])
        assert result.exit_code == 2
        assert "No fields specified" in result.output

    def test_preserves_members(self, tmp_path: Path) -> None:
        """Updating members/lifecycle should not wipe existing members."""
        album_id = "0192d4e1-7c3f-7b4a-8c5e-f6a7b8c9d0e1"
        save_collection_metadata(
            tmp_path,
            CollectionMetadata(
                id=generate_collection_id(),
                members=CollectionMembers.MANUAL,
                lifecycle=CollectionLifecycle.EXPLICIT,
                albums=[album_id],
            ),
        )
        invoke_cli(
            [
                "collection",
                "metadata",
                "set",
                "-d",
                str(tmp_path),
                "--members",
                "smart",
                "--strategy",
                "date-range",
            ],
        )
        loaded = load_collection_metadata(tmp_path)
        assert loaded is not None
        assert loaded.albums == [album_id]


class TestSwitchToSmartWithMedia:
    def _setup(self, collection_dir: Path) -> None:
        save_collection_metadata(
            collection_dir,
            CollectionMetadata(
                id=generate_collection_id(),
                members=CollectionMembers.MANUAL,
                lifecycle=CollectionLifecycle.EXPLICIT,
                images=["img-1", "img-2"],
                videos=["vid-1"],
            ),
        )

    def _switch(self, collection_dir: Path, *extra: str) -> Result:
        return invoke_cli(
            [
                *("collection", "metadata", "set", "-d", str(collection_dir)),
                *("--members", "smart", "--strategy", "date-range", *extra),
            ],
        )

    def test_refused_without_force(self, tmp_path: Path) -> None:
        self._setup(tmp_path)

        result = self._switch(tmp_path)

        assert result.exit_code == 1
        assert "has 2 image(s) and 1 video(s)" in result.output
        assert "--force" in result.output
        loaded = load_collection_metadata(tmp_path)
        assert loaded is not None
        assert loaded.members == CollectionMembers.MANUAL

    def test_switches_with_force_and_warns(self, tmp_path: Path) -> None:
        self._setup(tmp_path)

        result = self._switch(tmp_path, "--force")

        assert result.exit_code == 0, result.output
        assert "warning:" in result.output
        loaded = load_collection_metadata(tmp_path)
        assert loaded is not None
        assert loaded.members == CollectionMembers.SMART

    def test_lifecycle_implicit_alone_still_needs_force_to_drop_media(
        self,
        tmp_path: Path,
    ) -> None:
        self._setup(tmp_path)

        result = _set(tmp_path, "--lifecycle", "implicit")

        assert result.exit_code == 1
        assert "--force" in result.output
        assert _settings(tmp_path)[1] == CollectionLifecycle.EXPLICIT


class TestLifecycleConversionRoundTrip:
    def test_lifecycle_alone_strips_then_restores_the_series(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        album1, _ = make_gallery_album(gallery, "2024-07-14 - 01 - Trip - Hiking")
        album2, _ = make_gallery_album(gallery, "2024-07-15 - 02 - Trip - Kayaking")
        refresh_collections(gallery)
        [col_dir] = discover_collections(gallery)

        assert _set(col_dir, "--lifecycle", "explicit").exit_code == 0
        stripped = refresh_collections(gallery)
        assert stripped.album_renames == (
            (album1.name, "2024-07-14 - 01 - Hiking"),
            (album2.name, "2024-07-15 - 02 - Kayaking"),
        )

        assert _set(col_dir, "--lifecycle", "implicit").exit_code == 0
        restored = refresh_collections(gallery)
        assert restored.success
        assert restored.album_renames == (
            ("2024-07-14 - 01 - Hiking", album1.name),
            ("2024-07-15 - 02 - Kayaking", album2.name),
        )
        assert discover_collections(gallery) == [col_dir]
