"""Import of new edits over photos the archive already holds (``--replace``)."""

from pathlib import Path

import pytest

from photree.album.importer.album_import import plan_album_import, run_import
from photree.album.importer.collision import (
    ArchiveCollisionErrorKind,
    ImportCollisionError,
)
from photree.album.staging import ios_import_dir, std_import_dir
from photree.album.store.media_metadata import load_media_metadata
from photree.album.store.media_source import DEFAULT_MEDIA_SOURCE, MediaSourceName
from photree.foundation.linking import LinkMode
from tests.fakes import copy_convert_single
from tests.testkit import file_names, write_file


def _import(album: Path, ic: Path, *, replace: bool = False) -> None:
    run_import(
        album_dir=album,
        image_capture_dir=ic,
        replace_archived=replace,
        # Copies: a hardlink of the replaced file would show by itself.
        link_mode=LinkMode.COPY,
        convert_file=copy_convert_single,
    )


def _stage_ios(album: Path, *names: str) -> None:
    for name in names:
        write_file(album / ios_import_dir(DEFAULT_MEDIA_SOURCE) / name)


def _ids(album: Path) -> dict[str, str]:
    metadata = load_media_metadata(album)
    assert metadata is not None
    return {
        key: uuid
        for source in metadata.media_sources.values()
        for uuid, key in source.images.items()
    }


@pytest.fixture
def ic(tmp_path: Path) -> Path:
    """Build an Image Capture dir: photo 1 edited once, photo 2 never."""
    directory = tmp_path / "ic"
    for name in ("IMG_0001.HEIC", "IMG_0001.AAE", "IMG_0002.HEIC", "IMG_0002.AAE"):
        write_file(directory / name, name)
    write_file(directory / "IMG_E0001.HEIC", "first edit")
    write_file(directory / "IMG_O0001.AAE", "first adjustments")
    return directory


@pytest.fixture
def album(tmp_path: Path, ic: Path) -> Path:
    directory = tmp_path / "2024-07-14 - Trip"
    _stage_ios(directory, "IMG_0001.HEIC", "IMG_0002.HEIC")
    _import(directory, ic)
    return directory


class TestReplaceIosEdits:
    def test_new_edit_of_the_same_name_reaches_every_directory(
        self,
        album: Path,
        ic: Path,
    ) -> None:
        ids = _ids(album)
        write_file(ic / "IMG_E0001.HEIC", "second edit")
        _stage_ios(album, "IMG_0001.HEIC")

        _import(album, ic, replace=True)

        for copy in (
            "ios-main/edit-img/IMG_E0001.HEIC",
            "main-img/IMG_E0001.HEIC",
            "main-jpg/IMG_E0001.jpg",
        ):
            assert (album / copy).read_text() == "second edit"
        assert _ids(album) == ids
        assert not (album / ios_import_dir(DEFAULT_MEDIA_SOURCE)).exists()

    def test_first_edit_takes_the_place_of_the_original(
        self,
        album: Path,
        ic: Path,
    ) -> None:
        ids = _ids(album)
        write_file(ic / "IMG_E0002.HEIC", "edit")
        _stage_ios(album, "IMG_0002.HEIC")

        _import(album, ic, replace=True)

        assert file_names(album / "main-img") == {"IMG_E0001.HEIC", "IMG_E0002.HEIC"}
        assert _ids(album) == ids

    def test_reverted_edit_is_removed(self, album: Path, ic: Path) -> None:
        (ic / "IMG_E0001.HEIC").unlink()
        (ic / "IMG_O0001.AAE").unlink()
        _stage_ios(album, "IMG_0001.HEIC")

        plan = plan_album_import(
            album_dir=album,
            image_capture_dir=ic,
            replace_archived=True,
        )
        assert {f.name for f in plan.replaced} == {"IMG_E0001.HEIC", "IMG_O0001.AAE"}
        _import(album, ic, replace=True)

        assert file_names(album / "ios-main/edit-img") == set()
        assert file_names(album / "main-img") == {"IMG_0001.HEIC", "IMG_0002.HEIC"}

    def test_original_sidecar_is_kept_when_image_capture_has_none(
        self,
        album: Path,
        ic: Path,
    ) -> None:
        (ic / "IMG_0001.AAE").unlink()
        _stage_ios(album, "IMG_0001.HEIC")

        _import(album, ic, replace=True)

        assert (album / "ios-main/orig-img/IMG_0001.AAE").is_file()

    def test_another_photo_with_the_same_number_is_refused(
        self,
        album: Path,
        ic: Path,
    ) -> None:
        write_file(ic / "IMG_0001.HEIC", "another photo")
        write_file(ic / "IMG_E0001.HEIC", "second edit")
        _stage_ios(album, "IMG_0001.HEIC", "IMG_0002.HEIC")

        with pytest.raises(ImportCollisionError) as raised:
            _import(album, ic, replace=True)

        assert raised.value.collision.kind is ArchiveCollisionErrorKind.OTHER_ORIGINAL
        assert raised.value.keys == ("0001",)
        archive = album / "ios-main"
        assert (archive / "orig-img/IMG_0001.HEIC").read_text() == "IMG_0001.HEIC"
        assert (archive / "edit-img/IMG_E0001.HEIC").read_text() == "first edit"

    def test_photos_staged_again_unchanged_are_only_unstaged(
        self,
        album: Path,
        ic: Path,
    ) -> None:
        archived = album / "ios-main/orig-img/IMG_0001.HEIC"
        inode = archived.stat().st_ino
        _stage_ios(album, "IMG_0001.HEIC")

        _import(album, ic, replace=True)

        assert archived.stat().st_ino == inode
        assert not (album / ios_import_dir(DEFAULT_MEDIA_SOURCE)).exists()


class TestReplaceStdEdits:
    def _import_std(self, album: Path, stem: str, orig: str, edit: str) -> None:
        staging = album / std_import_dir(MediaSourceName("nelu"))
        write_file(staging / f"orig/{stem}.jpg", orig)
        write_file(staging / f"edit/{stem}.jpg", edit)
        _import(album, album.parent / "ic", replace=True)

    def test_edit_is_replaced(self, tmp_path: Path) -> None:
        album = tmp_path / "2024-07-14 - Trip"
        self._import_std(album, "a", "original", "first edit")
        ids = _ids(album)

        self._import_std(album, "a", "original", "second edit")

        assert (album / "nelu-img/a.jpg").read_text() == "second edit"
        assert _ids(album) == ids
        assert not (album / std_import_dir(MediaSourceName("nelu"))).exists()

    def test_first_edit_named_as_the_original_reaches_the_browsable_dir(
        self,
        tmp_path: Path,
    ) -> None:
        album = tmp_path / "2024-07-14 - Trip"
        write_file(
            album / std_import_dir(MediaSourceName("nelu")) / "orig/a.jpg",
            "original",
        )
        _import(album, tmp_path / "ic")

        self._import_std(album, "a", "original", "edit")

        assert (album / "nelu-img/a.jpg").read_text() == "edit"
        assert (album / "nelu-jpg/a.jpg").read_text() == "edit"

    @pytest.mark.parametrize(
        ("stem", "original"),
        [("a", "another photo"), ("A", "original")],
        ids=["other content", "other case, so another media ID"],
    )
    def test_another_original_is_refused(
        self,
        tmp_path: Path,
        stem: str,
        original: str,
    ) -> None:
        album = tmp_path / "2024-07-14 - Trip"
        self._import_std(album, "a", "original", "first edit")

        with pytest.raises(ImportCollisionError) as raised:
            self._import_std(album, stem, original, "second edit")

        assert raised.value.collision.kind is ArchiveCollisionErrorKind.OTHER_ORIGINAL
        assert (album / "std-nelu/edit-img/a.jpg").read_text() == "first edit"
