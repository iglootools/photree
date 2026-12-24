"""Replacing a file or a directory in one step."""

import threading
from pathlib import Path

import pytest

from photree.common.replacement import (
    ExchangeFn,
    exchange_paths,
    read_whole,
    replace_dir,
    replaced_file,
)


def _dir(path: Path, *names: str) -> Path:
    path.mkdir()
    for name in names:
        (path / name).touch()
    return path


def _names(directory: Path) -> set[str]:
    return {f.name for f in directory.iterdir()}


def _no_exchange(_a: Path, _b: Path) -> bool:
    return False


class TestReplacedFile:
    def test_new_content_takes_the_name_of_the_old(self, tmp_path: Path) -> None:
        path = tmp_path / "index"
        path.write_bytes(b"old")

        with replaced_file(path) as f:
            f.write(b"new")
            f.flush()
            assert path.read_bytes() == b"old"

        assert path.read_bytes() == b"new"
        assert _names(tmp_path) == {"index"}

    def test_failed_write_leaves_the_old_file(self, tmp_path: Path) -> None:
        path = tmp_path / "index"
        path.write_bytes(b"old")

        def write_and_fail() -> None:
            with replaced_file(path) as f:
                f.write(b"half")
                raise OSError

        with pytest.raises(OSError):  # noqa: PT011 -- raised bare, just above
            write_and_fail()

        assert path.read_bytes() == b"old"
        assert _names(tmp_path) == {"index"}


class TestReplaceDir:
    @pytest.mark.parametrize("exchange", [exchange_paths, _no_exchange])
    def test_new_directory_replaces_the_live_one(
        self,
        tmp_path: Path,
        exchange: ExchangeFn,
    ) -> None:
        live = _dir(tmp_path / "live", "old")
        new = _dir(tmp_path / "new", "fresh")

        replace_dir(new, live, exchange=exchange)

        assert _names(live) == {"fresh"}
        assert _names(tmp_path) == {"live"}

    def test_missing_live_directory_is_created(self, tmp_path: Path) -> None:
        replace_dir(_dir(tmp_path / "new", "fresh"), tmp_path / "live")

        assert _names(tmp_path / "live") == {"fresh"}

    def test_live_moves_back_when_the_second_rename_fails(
        self,
        tmp_path: Path,
    ) -> None:
        live = _dir(tmp_path / "live", "old")

        with pytest.raises(FileNotFoundError):
            replace_dir(tmp_path / "missing", live, exchange=_no_exchange)

        assert _names(live) == {"old"}


class TestExchangePaths:
    def test_unknown_platform_changes_nothing(self, tmp_path: Path) -> None:
        a = _dir(tmp_path / "a", "in-a")
        b = _dir(tmp_path / "b", "in-b")

        assert not exchange_paths(a, b, platform="other")
        assert _names(a) == {"in-a"}

    def test_missing_path_raises(self, tmp_path: Path) -> None:
        with pytest.raises(FileNotFoundError):
            exchange_paths(_dir(tmp_path / "a"), tmp_path / "missing")

    def test_reader_never_finds_the_directory_missing_or_partial(
        self,
        tmp_path: Path,
    ) -> None:
        names = {str(i) for i in range(20)}
        live = _dir(tmp_path / "live", *names)
        new = _dir(tmp_path / "new", *names)
        if not exchange_paths(new, live):
            pytest.skip("this filesystem cannot exchange two paths")
        done = threading.Event()
        seen: list[set[str]] = []

        def read() -> None:
            while not done.is_set():
                try:
                    entries = _names(live)
                except FileNotFoundError:
                    entries = set()
                if entries != names:
                    seen.append(entries)

        reader = threading.Thread(target=read)
        reader.start()
        for _ in range(500):
            exchange_paths(new, live)
        done.set()
        reader.join()

        assert seen == []


class TestReadWhole:
    def test_read_across_a_replacement_starts_again(self, tmp_path: Path) -> None:
        live = tmp_path / "live"
        live.mkdir()
        (live / "a").write_text("old")
        (live / "b").write_text("old")
        new = tmp_path / "new"
        new.mkdir()
        (new / "a").write_text("new")
        (new / "b").write_text("new")

        def read() -> tuple[str, str]:
            first = (live / "a").read_text()
            if new.exists():
                replace_dir(new, live)
            return first, (live / "b").read_text()

        assert read_whole(live, read) == ("new", "new")

    def test_failure_caused_by_a_replacement_starts_again(self, tmp_path: Path) -> None:
        live = _dir(tmp_path / "live", "old")
        new = _dir(tmp_path / "new", "new")

        def read() -> set[str]:
            names = _names(live)
            if new.exists():
                replace_dir(new, live)
            for name in names:
                (live / name).read_text()
            return names

        assert read_whole(live, read) == {"new"}

    def test_other_failure_is_raised_at_once(self, tmp_path: Path) -> None:
        calls: list[None] = []

        def read() -> None:
            calls.append(None)
            raise ValueError

        with pytest.raises(ValueError):  # noqa: PT011 -- raised bare, just above
            read_whole(tmp_path, read)

        assert len(calls) == 1
