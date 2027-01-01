from pathlib import Path

import pytest

from photree.album.derived.jpeg import noop_convert_single
from photree.album.id import generate_album_id
from photree.album.refresh import AlbumRefreshResult
from photree.album.store.media_metadata import load_media_metadata
from photree.album.store.media_source import DEFAULT_MEDIA_SOURCE
from photree.album.store.metadata import load_album_metadata, save_album_metadata
from photree.album.store.protocol import AlbumMetadata
from photree.foundation.layout import CURATED_DIR, PHOTREE_DIR
from photree.gallery.importing.importer import (
    ImportPipeline,
    TargetExistsError,
    compute_target_dir,
    import_album,
    plan_album_import,
    planned_import_result,
    reimport_album,
    swap_into_place,
)
from tests.testkit import make_gallery, write_file


def _album_id(album_dir: Path) -> str:
    metadata = load_album_metadata(album_dir)
    assert metadata is not None
    return metadata.id


def _setup_ios_album(album: Path) -> None:
    write_file(album / "ios-main/orig-img/IMG_0001.HEIC", "heic-data")
    write_file(album / "main-img/IMG_0001.HEIC", "heic-data")
    write_file(album / "main-jpg/IMG_0001.jpg", "jpg-data")
    (album / "ios-main/orig-vid").mkdir(parents=True, exist_ok=True)
    (album / "main-vid").mkdir(parents=True, exist_ok=True)


def _uuid_for_key(target: Path, key: str) -> str | None:
    media = load_media_metadata(target)
    assert media is not None
    images = media.media_sources[DEFAULT_MEDIA_SOURCE].images
    return next((uuid for uuid, k in images.items() if k == key), None)


def _first_import(tmp_path: Path) -> tuple[Path, Path, Path]:
    """Import a minimal album. Returns (gallery, source, target)."""
    gallery = make_gallery(tmp_path)
    source = tmp_path / "2024-07-14 - Hiking"
    _setup_ios_album(source)
    result = import_album(
        source_dir=source,
        gallery_dir=gallery,
        pipeline=ImportPipeline(
            convert_file=noop_convert_single,
        ),
    )
    return gallery, source, result.target_dir


class _RefreshFailedError(Exception):
    pass


def _failing_refresh(*_args: object, **_kwargs: object) -> AlbumRefreshResult:
    raise _RefreshFailedError


class TestReimportAlbum:
    def test_preserves_id_and_existing_uuids(self, tmp_path: Path) -> None:
        gallery, source, target = _first_import(tmp_path)
        original_id = _album_id(target)
        uuid_0001 = _uuid_for_key(target, "0001")

        write_file(source / "ios-main/orig-img/IMG_0002.HEIC", "heic2")
        write_file(source / "main-img/IMG_0002.HEIC", "heic2")

        reimport_album(
            source_dir=source,
            gallery_dir=gallery,
            existing_dir=target,
            pipeline=ImportPipeline(
                convert_file=noop_convert_single,
            ),
        )

        meta = load_album_metadata(target)
        assert meta is not None
        assert meta.id == original_id
        # Existing key keeps its UUID; new key gets one.
        assert _uuid_for_key(target, "0001") == uuid_0001
        assert _uuid_for_key(target, "0002") is not None
        assert (target / "ios-main/orig-img/IMG_0002.HEIC").is_file()

    @pytest.mark.parametrize("name", ["location.yaml", "later/notes.txt"])
    @pytest.mark.parametrize("source_has_one", [False, True])
    def test_keeps_the_curated_file_of_the_gallery_copy(
        self,
        tmp_path: Path,
        name: str,
        *,
        source_has_one: bool,
    ) -> None:
        gallery, source, target = _first_import(tmp_path)
        content = "# seen on a road sign\nareas: []\n"
        write_file(target / PHOTREE_DIR / CURATED_DIR / name, content)
        if source_has_one:
            write_file(source / PHOTREE_DIR / CURATED_DIR / name, "areas: [old]\n")

        reimport_album(
            source_dir=source,
            gallery_dir=gallery,
            existing_dir=target,
            pipeline=ImportPipeline(convert_file=noop_convert_single),
        )

        kept = target / PHOTREE_DIR / CURATED_DIR / name
        assert kept.read_text(encoding="utf-8") == content

    @pytest.mark.parametrize("name", ["location.yaml", "later/notes.txt"])
    def test_keeps_the_curated_file_only_the_source_has(
        self,
        tmp_path: Path,
        name: str,
    ) -> None:
        gallery, source, target = _first_import(tmp_path)
        write_file(source / PHOTREE_DIR / CURATED_DIR / name, "areas: []\n")

        reimport_album(
            source_dir=source,
            gallery_dir=gallery,
            existing_dir=target,
            pipeline=ImportPipeline(convert_file=noop_convert_single),
        )

        kept = target / PHOTREE_DIR / CURATED_DIR / name
        assert kept.read_text(encoding="utf-8") == "areas: []\n"

    def test_prunes_removed_files(self, tmp_path: Path) -> None:
        gallery, source, target = _first_import(tmp_path)
        write_file(source / "ios-main/orig-img/IMG_0002.HEIC", "heic2")
        write_file(source / "main-img/IMG_0002.HEIC", "heic2")
        reimport_album(
            source_dir=source,
            gallery_dir=gallery,
            existing_dir=target,
            pipeline=ImportPipeline(
                convert_file=noop_convert_single,
            ),
        )
        uuid_0001 = _uuid_for_key(target, "0001")

        (source / "ios-main/orig-img/IMG_0002.HEIC").unlink()
        (source / "main-img/IMG_0002.HEIC").unlink()
        reimport_album(
            source_dir=source,
            gallery_dir=gallery,
            existing_dir=target,
            pipeline=ImportPipeline(
                convert_file=noop_convert_single,
            ),
        )

        assert _uuid_for_key(target, "0002") is None
        assert _uuid_for_key(target, "0001") == uuid_0001
        assert not (target / "ios-main/orig-img/IMG_0002.HEIC").exists()

    def test_drops_stale_browsable_files(self, tmp_path: Path) -> None:
        gallery, source, target = _first_import(tmp_path)
        # Add a file directly to the gallery copy that is absent from source.
        write_file(target / "ios-main/orig-img/IMG_0099.HEIC", "stale")
        write_file(target / "main-img/IMG_0099.HEIC", "stale")

        reimport_album(
            source_dir=source,
            gallery_dir=gallery,
            existing_dir=target,
            pipeline=ImportPipeline(
                convert_file=noop_convert_single,
            ),
        )

        # Reimport mirrors the source, so the stale gallery-only file is gone.
        assert not (target / "ios-main/orig-img/IMG_0099.HEIC").exists()
        assert (target / "ios-main/orig-img/IMG_0001.HEIC").is_file()

    def test_atomic_on_refresh_failure(self, tmp_path: Path) -> None:
        gallery, source, target = _first_import(tmp_path)
        original_id = _album_id(target)
        write_file(source / "ios-main/orig-img/IMG_0002.HEIC", "heic2")

        with pytest.raises(_RefreshFailedError):
            reimport_album(
                source_dir=source,
                gallery_dir=gallery,
                existing_dir=target,
                pipeline=ImportPipeline(
                    convert_file=noop_convert_single,
                    refresh=_failing_refresh,
                ),
            )

        meta = load_album_metadata(target)
        assert meta is not None
        assert meta.id == original_id
        assert (target / "ios-main/orig-img/IMG_0001.HEIC").is_file()
        assert not (gallery / ".photree" / "staging").exists()

    def test_plan_mutates_nothing(self, tmp_path: Path) -> None:
        gallery, source, target = _first_import(tmp_path)
        write_file(source / "ios-main/orig-img/IMG_0002.HEIC", "heic2")

        plan_album_import(source_dir=source, gallery_dir=gallery, existing_dir=target)

        assert not (target / "ios-main/orig-img/IMG_0002.HEIC").exists()

    def test_reimport_reports_what_its_plan_does(self, tmp_path: Path) -> None:
        gallery, source, target = _first_import(tmp_path)
        write_file(source / "ios-main/orig-img/IMG_0002.HEIC", "heic2")

        steps = plan_album_import(
            source_dir=source,
            gallery_dir=gallery,
            existing_dir=target,
        )
        result = reimport_album(
            source_dir=source,
            gallery_dir=gallery,
            existing_dir=target,
            pipeline=ImportPipeline(convert_file=noop_convert_single),
        )

        assert (steps.generate_id, result) == (False, planned_import_result(steps))

    def test_rename_moves_album_and_keeps_id(self, tmp_path: Path) -> None:
        gallery, source, target = _first_import(tmp_path)
        original_id = _album_id(target)

        # The source is renamed (same date, new title) but is the same album.
        renamed = source.parent / "2024-07-14 - Hiking the Rockies"
        source.rename(renamed)
        new_target = compute_target_dir(gallery, renamed.name)

        reimport_album(
            source_dir=renamed,
            gallery_dir=gallery,
            existing_dir=target,
            pipeline=ImportPipeline(
                convert_file=noop_convert_single,
            ),
        )

        assert not target.exists()
        assert new_target.is_dir()
        meta = load_album_metadata(new_target)
        assert meta is not None
        assert meta.id == original_id

    def test_album_reached_by_another_path_is_not_an_occupant(
        self,
        tmp_path: Path,
    ) -> None:
        gallery, source, target = _first_import(tmp_path)
        (tmp_path / "link").symlink_to(gallery, target_is_directory=True)

        steps = plan_album_import(
            source_dir=source,
            gallery_dir=gallery,
            existing_dir=tmp_path / "link" / target.relative_to(gallery),
        )

        assert steps.target_dir == target

    @pytest.mark.parametrize(
        ("before", "after"),
        [
            ("2024-07-14 - Medelli\u0301n", "2024-07-14 - Medell\u00edn"),
            ("2024-07-14 - hiking", "2024-07-14 - Hiking"),
        ],
        ids=["accent-encoding", "case"],
    )
    def test_rename_to_another_spelling_of_the_same_directory(
        self,
        tmp_path: Path,
        before: str,
        after: str,
    ) -> None:
        gallery, source, target = _first_import(tmp_path)
        original_id = _album_id(target)
        existing = target.rename(target.with_name(before))
        if not existing.with_name(after).exists():
            pytest.skip("this filesystem tells the two names apart")

        result = reimport_album(
            source_dir=source.rename(source.with_name(after)),
            gallery_dir=gallery,
            existing_dir=existing,
            pipeline=ImportPipeline(convert_file=noop_convert_single),
        )

        assert [p.name for p in target.parent.iterdir()] == [after]
        assert _album_id(result.target_dir) == original_id

    def test_rename_onto_occupied_name_is_refused(self, tmp_path: Path) -> None:
        """Regression: the live album was moved aside, then the swap failed."""
        gallery, source, target = _first_import(tmp_path)
        occupied = compute_target_dir(gallery, "2024-07-14 - Hiking the Rockies")
        write_file(occupied / "ios-main/orig-img/IMG_0009.HEIC", "other album")
        renamed = source.parent / occupied.name
        source.rename(renamed)

        with pytest.raises(TargetExistsError) as exc_info:
            reimport_album(
                source_dir=renamed,
                gallery_dir=gallery,
                existing_dir=target,
                pipeline=ImportPipeline(
                    convert_file=noop_convert_single,
                ),
            )

        assert exc_info.value.target == occupied
        assert (target / "ios-main/orig-img/IMG_0001.HEIC").is_file()
        assert (occupied / "ios-main/orig-img/IMG_0009.HEIC").is_file()


class TestReimportOverNonAlbum:
    def test_keeps_the_source_id_when_the_existing_copy_has_none(
        self,
        tmp_path: Path,
    ) -> None:
        """Regression: the source's album.yaml was dropped and a new ID minted."""
        gallery = make_gallery(tmp_path)
        source = tmp_path / "2024-07-14 - Hiking"
        _setup_ios_album(source)
        save_album_metadata(source, AlbumMetadata(id=generate_album_id()))
        existing = compute_target_dir(gallery, source.name)
        write_file(existing / "notes.txt")

        reimport_album(
            source_dir=source,
            gallery_dir=gallery,
            existing_dir=existing,
            pipeline=ImportPipeline(convert_file=noop_convert_single),
        )

        assert _album_id(existing) == _album_id(source)


class TestSwapIntoPlace:
    def test_restores_live_album_when_final_rename_fails(self, tmp_path: Path) -> None:
        existing = tmp_path / "albums" / "2024" / "2024-07-14 - Hiking"
        write_file(existing / "live.txt", "live")
        staging = tmp_path / ".photree" / "staging" / "reimport" / existing.name
        write_file(staging / "new.txt", "new")
        # A non-empty directory at the target makes the final rename fail.
        target = tmp_path / "albums" / "2024" / "2024-07-14 - Renamed"
        write_file(target / "occupant.txt", "occupant")

        with pytest.raises(OSError):  # noqa: PT011 - rename's own error; errno and text vary by OS
            swap_into_place(tmp_path, existing, staging, target)

        assert (existing / "live.txt").read_text(encoding="utf-8") == "live"
        replaced = tmp_path / ".photree" / "staging" / "replaced"
        assert not (replaced / existing.name).exists()
