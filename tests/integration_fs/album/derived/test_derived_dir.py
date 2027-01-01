"""Rebuilding a derived directory out of sight."""

from pathlib import Path

import pytest

from photree.album.derived.derived_dir import drop_leftover_builds, rebuilt_dir
from photree.album.derived.jpeg import noop_convert_single
from photree.album.refresh import refresh_album_derived_data
from photree.foundation.linking import LinkMode
from photree.foundation.staging import StagingKind, staging_dir
from tests.testkit import write_files


def _names(directory: Path) -> set[str]:
    return {f.name for f in directory.iterdir()}


def _rebuild(album: Path, *names: str) -> None:
    with rebuilt_dir(album, "main-jpg") as directory:
        directory.mkdir()
        for name in names:
            (directory / name).touch()


@pytest.fixture
def live(tmp_path: Path) -> Path:
    directory = tmp_path / "main-jpg"
    directory.mkdir()
    (directory / "old.jpg").touch()
    return directory


class TestRebuiltDir:
    def test_live_directory_is_whole_until_the_swap(
        self,
        tmp_path: Path,
        live: Path,
    ) -> None:
        with rebuilt_dir(tmp_path, "main-jpg") as directory:
            directory.mkdir()
            (directory / "new.jpg").touch()
            assert _names(live) == {"old.jpg"}

        assert _names(live) == {"new.jpg"}
        assert _names(tmp_path) == {"main-jpg"}

    def test_failed_rebuild_leaves_the_live_directory(
        self,
        tmp_path: Path,
        live: Path,
    ) -> None:
        def fail() -> None:
            with rebuilt_dir(tmp_path, "main-jpg") as directory:
                directory.mkdir()
                raise PermissionError

        with pytest.raises(PermissionError):
            fail()

        assert _names(live) == {"old.jpg"}
        assert _names(tmp_path) == {"main-jpg"}

    def test_nothing_built_empties_an_existing_directory(
        self,
        tmp_path: Path,
        live: Path,
    ) -> None:
        with rebuilt_dir(tmp_path, "main-jpg"):
            pass

        assert _names(live) == set()

    def test_nothing_built_creates_no_directory(self, tmp_path: Path) -> None:
        with rebuilt_dir(tmp_path, "main-jpg"):
            pass

        assert _names(tmp_path) == set()

    def test_directory_of_the_user_survives(self, tmp_path: Path, live: Path) -> None:
        (live / "mine").mkdir()
        (live / "mine" / "notes.txt").write_text("keep")

        _rebuild(tmp_path, "new.jpg")

        assert _names(live) == {"mine", "new.jpg"}
        assert (live / "mine" / "notes.txt").read_text() == "keep"

    def test_linked_directory_is_filled_not_replaced(self, tmp_path: Path) -> None:
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "old.jpg").touch()
        album = tmp_path / "album"
        album.mkdir()
        (album / "main-jpg").symlink_to(elsewhere)

        _rebuild(album, "new.jpg")

        assert (album / "main-jpg").is_symlink()
        assert _names(elsewhere) == {"new.jpg"}

    def test_leftover_of_a_killed_rebuild_is_not_carried_over(
        self,
        tmp_path: Path,
        live: Path,
    ) -> None:
        leftover = staging_dir(tmp_path, StagingKind.DERIVED) / "main-jpg"
        leftover.mkdir(parents=True)
        (leftover / "half.jpg").touch()

        _rebuild(tmp_path, "new.jpg")

        assert _names(live) == {"new.jpg"}


def test_drop_leftover_builds_deletes_them(tmp_path: Path) -> None:
    leftover = staging_dir(tmp_path, StagingKind.DERIVED) / "main-jpg"
    leftover.mkdir(parents=True)

    drop_leftover_builds(tmp_path)

    assert _names(tmp_path) == set()


def test_refresh_with_symlinks_leaves_links_that_resolve(tmp_path: Path) -> None:
    """The directory is built deeper than it ends up: its links must not be."""
    write_files(tmp_path / "ios-main/orig-img", ["IMG_0001.HEIC", "IMG_0001.MOV"])

    refresh_album_derived_data(
        tmp_path,
        link_mode=LinkMode.SYMLINK,
        convert_file=noop_convert_single,
    )

    links = list((tmp_path / "main-img").iterdir())
    assert len(links) == 2
    assert all(link.is_symlink() and link.exists() for link in links)
