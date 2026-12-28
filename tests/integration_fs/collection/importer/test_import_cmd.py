from collections.abc import Callable
from pathlib import Path

import pytest

from photree.album.id import (
    format_album_external_id,
    generate_media_id,
)
from photree.album.store.media_metadata import (
    MediaMetadata,
    MediaSourceMediaMetadata,
    save_media_metadata,
)
from photree.album.store.media_source import DEFAULT_MEDIA_SOURCE
from photree.collection.id import generate_collection_id
from photree.collection.importer.import_members import (
    CollectionImportError,
    CollectionImportErrorKind,
    import_collection_members,
    plan_collection_import,
)
from photree.collection.importer.resolve import scan_gallery
from photree.collection.importer.selection import (
    SELECTION_CSV,
    SELECTION_DIR,
    SelectionError,
    SelectionErrorKind,
    read_selection,
)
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
from tests.testkit import (
    make_collection,
    make_gallery,
    make_gallery_album,
    make_gallery_collection,
    write_file,
)


def _load(collection_dir: Path) -> CollectionMetadata:
    metadata = load_collection_metadata(collection_dir)
    assert metadata is not None
    return metadata


def _write_csv(path: Path, entries: list[str]) -> None:
    lines = ["entry,date", *[f"{e}," for e in entries]]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


class TestCollectionImportCmd:
    def test_import_from_csv(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, album_id = make_gallery_album(gallery, "2024-07-14 - Trip")
        col_dir, _ = make_collection(tmp_path, "my-collection")

        ext_id = format_album_external_id(album_id)
        _write_csv(col_dir / SELECTION_CSV, [ext_id])

        result = invoke_cli(
            [
                "collection",
                "import",
                "-c",
                str(col_dir),
                "-g",
                str(gallery),
            ],
        )
        assert result.exit_code == 0, result.output
        assert "Import complete" in result.output

        loaded = load_collection_metadata(col_dir)
        assert loaded is not None
        assert album_id in loaded.albums

        assert not (col_dir / SELECTION_CSV).exists()

    def test_import_from_dir(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, album_id = make_gallery_album(gallery, "2024-07-14 - Trip")
        col_dir, _ = make_collection(tmp_path, "my-collection")

        sel_dir = col_dir / SELECTION_DIR
        sel_dir.mkdir()
        (sel_dir / "2024-07-14 - Trip").write_text("")

        result = invoke_cli(
            [
                "collection",
                "import",
                "-c",
                str(col_dir),
                "-g",
                str(gallery),
            ],
        )
        assert result.exit_code == 0, result.output
        loaded = load_collection_metadata(col_dir)
        assert loaded is not None
        assert album_id in loaded.albums
        assert not sel_dir.exists()

    def test_import_fails_on_unresolved(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        col_dir, _ = make_collection(tmp_path, "my-collection")

        _write_csv(col_dir / SELECTION_CSV, ["nonexistent-album"])

        result = invoke_cli(
            [
                "collection",
                "import",
                "-c",
                str(col_dir),
                "-g",
                str(gallery),
            ],
        )
        assert result.exit_code == 1
        assert "not found" in result.output

    def test_dry_run_no_changes(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, album_id = make_gallery_album(gallery, "2024-07-14 - Trip")
        col_dir, _ = make_collection(tmp_path, "my-collection")

        ext_id = format_album_external_id(album_id)
        _write_csv(col_dir / SELECTION_CSV, [ext_id])

        result = invoke_cli(
            [
                "collection",
                "import",
                "-c",
                str(col_dir),
                "-g",
                str(gallery),
                "--dry-run",
            ],
        )
        assert result.exit_code == 0
        assert "[dry-run] No changes made." in result.output

        loaded = load_collection_metadata(col_dir)
        assert loaded is not None
        assert loaded.albums == []
        assert (col_dir / SELECTION_CSV).exists()

    def test_import_merges_with_existing(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, album_id1 = make_gallery_album(gallery, "2024-07-14 - Trip A")
        _, album_id2 = make_gallery_album(gallery, "2024-07-15 - Trip B")
        col_dir = tmp_path / "my-collection"
        col_dir.mkdir()
        save_collection_metadata(
            col_dir,
            CollectionMetadata(
                id=generate_collection_id(),
                members=CollectionMembers.MANUAL,
                lifecycle=CollectionLifecycle.EXPLICIT,
                albums=[album_id1],
            ),
        )

        ext_id2 = format_album_external_id(album_id2)
        _write_csv(col_dir / SELECTION_CSV, [ext_id2])

        result = invoke_cli(
            [
                "collection",
                "import",
                "-c",
                str(col_dir),
                "-g",
                str(gallery),
            ],
        )
        assert result.exit_code == 0
        loaded = load_collection_metadata(col_dir)
        assert loaded is not None
        assert album_id1 in loaded.albums
        assert album_id2 in loaded.albums

    def test_fails_without_init(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        col_dir = tmp_path / "uninit"
        col_dir.mkdir()
        _write_csv(col_dir / SELECTION_CSV, ["something"])

        result = invoke_cli(
            [
                "collection",
                "import",
                "-c",
                str(col_dir),
                "-g",
                str(gallery),
            ],
        )
        assert result.exit_code == 1
        assert "No collection metadata" in result.output

    def test_fails_without_selection(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        col_dir, _ = make_collection(tmp_path, "my-collection")

        result = invoke_cli(
            [
                "collection",
                "import",
                "-c",
                str(col_dir),
                "-g",
                str(gallery),
            ],
        )
        assert result.exit_code == 1
        assert "No selection entries" in result.output


class TestImportRefusesForbiddenMembers:
    def test_private_album_is_refused_in_a_non_private_collection(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        make_gallery_album(gallery, "2024-07-14 - Trip")
        make_gallery_album(gallery, "2024-07-15 - Secret [private]")
        col_dir, _ = make_gallery_collection(gallery, "2024 - Picks")
        _write_csv(
            col_dir / SELECTION_CSV,
            ["2024-07-14 - Trip", "2024-07-15 - Secret [private]"],
        )

        result = invoke_cli(
            ["collection", "import", "-c", str(col_dir), "-g", str(gallery)],
        )

        assert result.exit_code == 1
        assert "[2024-07-15 - Secret [private]] private album" in result.output
        assert _load(col_dir).albums == []
        assert (col_dir / SELECTION_CSV).exists()

    def test_private_collection_takes_a_private_album(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, album_id = make_gallery_album(gallery, "2024-07-15 - Secret [private]")
        col_dir, _ = make_gallery_collection(gallery, "2024 - Picks [private]")
        _write_csv(col_dir / SELECTION_CSV, ["2024-07-15 - Secret [private]"])

        result = invoke_cli(
            ["collection", "import", "-c", str(col_dir), "-g", str(gallery)],
        )

        assert result.exit_code == 0, result.output
        assert _load(col_dir).albums == [album_id]

    def test_collection_containing_the_target_is_refused(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        col_dir, col_id = make_gallery_collection(gallery, "2024 - Year")
        make_gallery_collection(gallery, "2024 - Faves", collections=[col_id])
        _write_csv(col_dir / SELECTION_CSV, ["2024 - Faves"])

        result = invoke_cli(
            ["collection", "import", "-c", str(col_dir), "-g", str(gallery)],
        )

        assert result.exit_code == 1
        assert "[2024 - Faves] membership cycle" in result.output
        assert _load(col_dir).collections == []


class TestSelectionDateErrors:
    def test_invalid_date_is_reported_with_row_and_value(self, tmp_path: Path) -> None:
        col_dir, _ = make_collection(tmp_path, "my-collection")
        (col_dir / SELECTION_CSV).write_text(
            "entry,date\nIMG_0001.HEIC,2024-07-14\nIMG_0002.HEIC,14/07/2024\n",
            encoding="utf-8",
        )

        sources = read_selection(col_dir)

        assert sources.errors == (
            SelectionError(
                SelectionErrorKind.INVALID_DATE,
                col_dir / SELECTION_CSV,
                3,
                "IMG_0002.HEIC",
                "14/07/2024",
            ),
        )

    def test_import_fails_on_invalid_date_without_writing(self, tmp_path: Path) -> None:
        # Regression: an unparseable date used to be dropped silently, so the
        # entry was resolved without the disambiguation the user asked for.
        gallery = make_gallery(tmp_path)
        make_gallery_album(gallery, "2024-07-14 - Trip")
        col_dir, _ = make_collection(tmp_path, "my-collection")
        (col_dir / SELECTION_CSV).write_text(
            "entry,date\n2024-07-14 - Trip,yesterday\n",
            encoding="utf-8",
        )

        result = invoke_cli(
            ["collection", "import", "-c", str(col_dir), "-g", str(gallery)],
        )

        assert result.exit_code == 1
        assert "invalid date 'yesterday'" in result.output
        assert f"{SELECTION_CSV}:2" in result.output
        loaded = load_collection_metadata(col_dir)
        assert loaded is not None
        assert loaded.albums == []
        assert (col_dir / SELECTION_CSV).exists()


class TestSelectionCsvErrors:
    def test_headerless_csv_fails_import_and_keeps_both_sources(
        self,
        tmp_path: Path,
    ) -> None:
        # Regression: a headerless CSV read as empty, so the import succeeded
        # on to-import/ alone and then deleted the CSV with its rows.
        gallery = make_gallery(tmp_path)
        make_gallery_album(gallery, "2024-07-14 - Trip")
        col_dir, _ = make_collection(tmp_path, "my-collection")
        write_file(col_dir / SELECTION_DIR / "2024-07-14 - Trip", "")
        (col_dir / SELECTION_CSV).write_text(
            "2024-07-14 - Trip,\n",
            encoding="utf-8",
        )

        result = invoke_cli(
            ["collection", "import", "-c", str(col_dir), "-g", str(gallery)],
        )

        assert result.exit_code == 1
        assert "no 'entry' column" in result.output
        loaded = load_collection_metadata(col_dir)
        assert loaded is not None
        assert loaded.albums == []
        assert (col_dir / SELECTION_CSV).exists()
        assert (col_dir / SELECTION_DIR / "2024-07-14 - Trip").exists()

    def test_batch_import_reports_non_utf8_csv(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        col_dir, _ = make_collection(tmp_path, "my-collection")
        (col_dir / SELECTION_CSV).write_bytes("entry\nÉté\n".encode("latin-1"))

        result = invoke_cli(
            ["collections", "import", "-c", str(col_dir), "-g", str(gallery)],
        )

        assert result.exit_code == 1
        assert "0 collection(s) imported, 0 skipped, 1 failed." in result.output
        assert "not UTF-8" in result.output


class TestPlanCollectionImport:
    def test_plan_reports_what_the_import_does(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        _, album_id = make_gallery_album(gallery, "2024-07-14 - Trip")
        col_dir, _ = make_collection(tmp_path, "my-collection")
        _write_csv(col_dir / SELECTION_CSV, [format_album_external_id(album_id)])
        before = _load(col_dir)

        plan = plan_collection_import(col_dir, lambda: scan_gallery(gallery))

        assert _load(col_dir) == before
        assert (col_dir / SELECTION_CSV).exists()
        result = import_collection_members(col_dir, lambda: scan_gallery(gallery))
        assert result == plan.result
        assert _load(col_dir) == plan.merged


class TestImportMembersErrors:
    def test_smart_collection_raises_structured_error(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        col_dir = tmp_path / "smart"
        col_dir.mkdir()
        save_collection_metadata(
            col_dir,
            CollectionMetadata(
                id=generate_collection_id(),
                members=CollectionMembers.SMART,
                lifecycle=CollectionLifecycle.EXPLICIT,
                strategy=CollectionStrategy.DATE_RANGE,
            ),
        )

        with pytest.raises(CollectionImportError) as exc_info:
            import_collection_members(col_dir, lambda: scan_gallery(gallery))

        assert exc_info.value.kind == CollectionImportErrorKind.SMART_COLLECTION
        assert exc_info.value.collection_dir == col_dir

    def test_missing_metadata_raises_structured_error(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)

        with pytest.raises(CollectionImportError) as exc_info:
            import_collection_members(tmp_path, lambda: scan_gallery(gallery))

        assert exc_info.value.kind == CollectionImportErrorKind.NO_METADATA


class TestCollectionsImportCmd:
    def test_reports_each_failure_with_reason(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        col_dir, _ = make_collection(tmp_path, "my-collection")
        _write_csv(col_dir / SELECTION_CSV, ["nonexistent-album"])

        result = invoke_cli(
            ["collections", "import", "-c", str(col_dir), "-g", str(gallery)],
        )

        assert result.exit_code == 1
        assert "0 collection(s) imported, 0 skipped, 1 failed." in result.output
        assert "[nonexistent-album] not found in gallery" in result.output
        assert "photree collection import --collection-dir" in result.output

    @pytest.mark.parametrize(
        ("flags", "suggested"),
        [
            ([], ""),
            (["--dry-run"], " --dry-run"),
        ],
    )
    def test_failure_suggestion_repeats_the_run_flags(
        self,
        tmp_path: Path,
        chdir: Callable[[Path], None],
        flags: list[str],
        suggested: str,
    ) -> None:
        gallery = make_gallery(tmp_path)
        col_dir, _ = make_collection(tmp_path, "my-collection")
        _write_csv(col_dir / SELECTION_CSV, ["nonexistent-album"])
        chdir(tmp_path)

        result = invoke_cli(
            ["collections", "import", "-c", str(col_dir), "-g", str(gallery), *flags],
        )

        assert (
            'photree collection import --collection-dir "my-collection" '
            f'--gallery-dir "gallery"{suggested}\n'
        ) in result.output

    def test_warnings_print_after_the_progress_lines(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        album_dir, _ = make_gallery_album(gallery, "2024-07-14 - Trip")
        save_media_metadata(
            album_dir,
            MediaMetadata(
                media_sources={
                    DEFAULT_MEDIA_SOURCE: MediaSourceMediaMetadata(
                        images={generate_media_id(): "0001"},
                    ),
                },
            ),
        )
        col_dir, _ = make_collection(tmp_path, "my-collection")
        (col_dir / SELECTION_CSV).write_text(
            "entry,date\nIMG_0001.HEIC,2023-01-01\n",
            encoding="utf-8",
        )

        result = invoke_cli(
            ["collections", "import", "-c", str(col_dir), "-g", str(gallery)],
        )

        assert result.exit_code == 0, result.output
        warning = "date hint 2023-01-01T00:00:00 does not match album date"
        assert result.output.index("✓ import") < result.output.index(
            "Warnings:",
        )
        assert result.output.index("Warnings:") < result.output.index(warning)

    def test_unreadable_album_is_warned_once(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        broken, _ = make_gallery_album(gallery, "2024-07-01 - Broken")
        (broken / ".photree" / "album.yaml").write_text("- nope\n", encoding="utf-8")
        make_gallery_album(gallery, "2024-07-14 - Trip")
        first, _ = make_collection(tmp_path, "my-collection")
        second, _ = make_collection(tmp_path, "second")
        for col_dir in (first, second):
            _write_csv(col_dir / SELECTION_CSV, ["2024-07-14 - Trip"])

        result = invoke_cli(
            [
                "collections",
                "import",
                *("-c", str(first), "-c", str(second)),
                *("-g", str(gallery)),
            ],
        )

        assert result.exit_code == 0, result.output
        assert result.output.count("cannot read the metadata of album") == 1
        assert "Run 'photree album check --album-dir" in result.output
