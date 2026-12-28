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
from photree.collection.store.metadata import load_collection_metadata
from photree.collection.store.protocol import (
    CollectionMetadata,
)
from tests.fakes import invoke_cli
from tests.testkit import (
    make_collection,
    make_era,
    make_event,
    make_gallery,
    make_gallery_album,
    make_selection,
    make_theme,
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
        col_dir, _ = make_event(gallery, "2024-07-14 - Event")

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
        col_dir, _ = make_event(gallery, "2024-07-14 - Event")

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
        col_dir, _ = make_event(gallery, "2024-07-14 - Event")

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
        col_dir, _ = make_event(gallery, "2024-07-14 - Event")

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
        col_dir, _ = make_event(
            gallery,
            "2024-07-14--2024-07-15 - Trips",
            albums=[album_id1],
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
        col_dir, _ = make_event(gallery, "2024-07-14 - Event")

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
    def test_album_of_another_event_is_refused(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        make_gallery_album(gallery, "2024-07-14 - Trip")
        _, taken = make_gallery_album(gallery, "2024-07-15 - Lake")
        make_event(gallery, "2024-07-15 - Weekend", albums=[taken])
        col_dir, _ = make_event(gallery, "2024 - Summer")
        _write_csv(
            col_dir / SELECTION_CSV,
            ["2024-07-14 - Trip", "2024-07-15 - Lake"],
        )

        result = invoke_cli(
            ["collection", "import", "-c", str(col_dir), "-g", str(gallery)],
        )

        assert result.exit_code == 1
        assert (
            "[2024-07-15 - Lake] already in the event '2024-07-15 - Weekend'"
            in result.output
        )
        assert _load(col_dir).albums == []
        assert (col_dir / SELECTION_CSV).exists()

    def test_selection_refuses_an_album(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        make_gallery_album(gallery, "2024-07-14 - Trip")
        col_dir, _ = make_selection(gallery, "Best")
        _write_csv(col_dir / SELECTION_CSV, ["2024-07-14 - Trip"])

        result = invoke_cli(
            ["collection", "import", "-c", str(col_dir), "-g", str(gallery)],
        )

        assert result.exit_code == 1
        assert "a selection holds only images and videos" in result.output

    def test_event_containing_the_target_is_refused(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        col_dir, col_id = make_event(gallery, "2024 - Year")
        make_event(gallery, "2024 - Faves", collections=[col_id])
        _write_csv(col_dir / SELECTION_CSV, ["2024 - Faves"])

        result = invoke_cli(
            ["collection", "import", "-c", str(col_dir), "-g", str(gallery)],
        )

        assert result.exit_code == 1
        assert "[2024 - Faves] membership cycle" in result.output
        assert _load(col_dir).collections == []


class TestSelectionDateErrors:
    def test_invalid_date_is_reported_with_row_and_value(self, tmp_path: Path) -> None:
        col_dir, _ = make_event(tmp_path, "2024-07-14 - Event")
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
        col_dir, _ = make_event(gallery, "2024-07-14 - Event")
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
        col_dir, _ = make_event(gallery, "2024-07-14 - Event")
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
        col_dir, _ = make_event(gallery, "2024-07-14 - Event")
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
        col_dir, _ = make_event(gallery, "2024-07-14 - Event")
        _write_csv(col_dir / SELECTION_CSV, [format_album_external_id(album_id)])
        before = _load(col_dir)

        plan = plan_collection_import(col_dir, lambda: scan_gallery(gallery))

        assert _load(col_dir) == before
        assert (col_dir / SELECTION_CSV).exists()
        result = import_collection_members(col_dir, lambda: scan_gallery(gallery))
        assert result == plan.result
        assert _load(col_dir) == plan.merged


class TestImportMembersErrors:
    def test_collection_without_a_kind_raises_structured_error(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        col_dir, _ = make_collection(gallery / "collections", "Best")
        _write_csv(col_dir / SELECTION_CSV, ["x"])

        with pytest.raises(CollectionImportError) as exc_info:
            import_collection_members(col_dir, lambda: scan_gallery(gallery))

        assert exc_info.value.kind == CollectionImportErrorKind.NO_KIND
        assert exc_info.value.collection_dir == col_dir

    def test_era_raises_structured_error(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        era = make_era(gallery, "Lisbon", periods=["2024"])
        _write_csv(era / SELECTION_CSV, ["x"])

        with pytest.raises(CollectionImportError) as exc_info:
            import_collection_members(era, lambda: scan_gallery(gallery))

        assert exc_info.value.kind == CollectionImportErrorKind.COMPUTED_MEMBERS

    def test_theme_with_a_filter_is_refused_and_says_what_to_add(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        _, album = make_gallery_album(gallery, "2024-07-14 - Lake")
        theme = make_theme(gallery, "Paddling", activities=["canoeing", "kayaking"])
        _write_csv(theme / SELECTION_CSV, ["2024-07-14 - Lake"])

        result = invoke_cli(
            ["collection", "import", "-c", str(theme), "-g", str(gallery)],
        )

        assert result.exit_code == 1
        assert "has the activity canoeing or kayaking" in result.output
        assert "curated/activities.yaml" in result.output
        metadata = load_collection_metadata(theme)
        assert metadata is not None
        assert album not in metadata.albums
        assert (theme / SELECTION_CSV).is_file()

    def test_missing_metadata_raises_structured_error(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)

        with pytest.raises(CollectionImportError) as exc_info:
            import_collection_members(tmp_path, lambda: scan_gallery(gallery))

        assert exc_info.value.kind == CollectionImportErrorKind.NO_METADATA


class TestCollectionsImportCmd:
    def test_reports_each_failure_with_reason(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        col_dir, _ = make_event(gallery, "my-event")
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
        col_dir, _ = make_event(gallery, "my-event")
        _write_csv(col_dir / SELECTION_CSV, ["nonexistent-album"])
        chdir(tmp_path)

        result = invoke_cli(
            ["collections", "import", "-c", str(col_dir), "-g", str(gallery), *flags],
        )

        assert (
            "photree collection import --collection-dir "
            '"gallery/collections/events/my-event" '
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
        col_dir, _ = make_selection(gallery, "Best")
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
        dirs = [
            make_event(gallery, f"2024-07-14 - {title}")[0] for title in ("One", "Two")
        ]
        for col_dir in dirs:
            make_gallery_album(gallery, f"{col_dir.name} album")
            _write_csv(col_dir / SELECTION_CSV, [f"{col_dir.name} album"])

        result = invoke_cli(
            [
                "collections",
                "import",
                *("-c", str(dirs[0]), "-c", str(dirs[1])),
                *("-g", str(gallery), "--no-gallery-refresh"),
            ],
        )

        assert result.exit_code == 0, result.output
        assert result.output.count("cannot read the metadata of album") == 1
        assert "Run 'photree album check --album-dir" in result.output
