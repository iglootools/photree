"""Changing files through a journal, then undoing the changes from it."""

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from photree.common.filechanges import (
    creating,
    delete_path,
    make_dirs,
    move_file,
    move_files,
    remove_empty_dir,
    rename_path,
    replacing,
    rewriting,
)
from photree.common.journal import (
    Journal,
    JournalFormatError,
    UndoError,
    is_item_done,
    item_done,
    journaling,
    read_journal,
    undone_on_failure,
)
from photree.common.replacement import exchange_paths
from tests.testkit import tree_snapshot, write_file

_HEADER: dict[str, object] = {"command": "test"}


@pytest.fixture
def root(tmp_path: Path) -> Path:
    root = tmp_path / "root"
    write_file(root / "a.txt", "a")
    write_file(root / "dir/b.txt", "b")
    write_file(root / "dir/sub/c.txt", "c")
    (root / "empty").mkdir()
    (root / "link").symlink_to("a.txt")
    return root


@pytest.fixture
def journal(tmp_path: Path) -> Journal:
    return _journal(tmp_path)


def _journal(tmp_path: Path) -> Journal:
    """Open the journal on disk, as the next process would."""
    path = tmp_path / "log"
    return Journal(
        path,
        _HEADER,
        backup_dir_for=lambda _path: tmp_path / "undo",
        is_scratch=lambda p: "scratch" in p.parts,
        entries=read_journal(path)[1] if path.exists() else (),
    )


def _overwrite(root: Path) -> None:
    with replacing(root / "a.txt"):
        new = root / "a.txt.new"
        new.write_text("new")
        new.replace(root / "a.txt")


def _create(root: Path) -> None:
    with creating(root / "new.txt"):
        (root / "new.txt").write_text("new")


def _create_by_replacing(root: Path) -> None:
    with replacing(root / "new.txt"):
        (root / "new.txt").write_text("new")


def _rewrite(root: Path) -> None:
    rewriting([root / "a.txt"])
    (root / "a.txt").write_text("rewritten")


def _exchange_dir(root: Path) -> None:
    new = root.parent / "new"
    write_file(new / "other.txt")
    with replacing(root / "dir"):
        if not exchange_paths(new, root / "dir"):
            pytest.skip("the filesystem cannot exchange two directories")


def _move_then_delete(root: Path) -> None:
    make_dirs(root / "x/y")
    move_file(root / "a.txt", root / "x/y/a.txt")
    delete_path(root / "x/y/a.txt")
    delete_path(root / "dir")
    make_dirs(root / "dir")
    write = root / "dir/b.txt"
    with creating(write):
        write.write_text("another b")


_CHANGES: dict[str, Callable[[Path], None]] = {
    "delete-file": lambda r: delete_path(r / "a.txt"),
    "delete-dir": lambda r: delete_path(r / "dir"),
    "delete-link": lambda r: delete_path(r / "link"),
    "rename-dir": lambda r: rename_path(r / "dir", r / "renamed"),
    "rename-case-only": lambda r: rename_path(r / "dir", r / "DIR"),
    "move-files": lambda r: move_files(r / "dir", r / "to/here", ["b.txt"]),
    "make-dirs": lambda r: make_dirs(r / "x/y/z"),
    "remove-empty-dir": lambda r: remove_empty_dir(r / "empty"),
    "overwrite": _overwrite,
    "create": _create,
    "create-by-replacing": _create_by_replacing,
    "rewrite": _rewrite,
    "exchange-dir": _exchange_dir,
    "several": _move_then_delete,
}


class TestUndo:
    @pytest.mark.parametrize("change", _CHANGES.values(), ids=_CHANGES)
    def test_next_process_restores_what_was_there(
        self,
        tmp_path: Path,
        root: Path,
        change: Callable[[Path], None],
    ) -> None:
        before = tree_snapshot(root)
        with journaling(_journal(tmp_path)):
            change(root)
        assert tree_snapshot(root) != before

        _journal(tmp_path).undo_to(0)

        assert tree_snapshot(root) == before

    @pytest.mark.parametrize("change", _CHANGES.values(), ids=_CHANGES)
    def test_undo_killed_partway_can_run_again(
        self,
        tmp_path: Path,
        root: Path,
        change: Callable[[Path], None],
    ) -> None:
        before = tree_snapshot(root)
        with journaling(_journal(tmp_path)):
            change(root)
        made = len(_journal(tmp_path).changes)

        for left in reversed(range(made)):
            _journal(tmp_path).undo_to(left)
            # Killed once the change was undone, before saying so.
            lines = (tmp_path / "log").read_text().splitlines(keepends=True)
            (tmp_path / "log").write_text("".join(lines[:-1]))
        _journal(tmp_path).undo_to(0)

        assert tree_snapshot(root) == before

    def test_change_announced_but_never_made_is_harmless(
        self,
        tmp_path: Path,
        root: Path,
        journal: Journal,
    ) -> None:
        before = tree_snapshot(root)

        def killed() -> None:
            with journaling(journal), replacing(root / "a.txt"):
                raise KeyboardInterrupt

        with pytest.raises(KeyboardInterrupt):
            killed()
        _journal(tmp_path).undo_to(0)

        assert tree_snapshot(root) == before

    def test_change_that_cannot_be_undone_stays_in_the_journal(
        self,
        tmp_path: Path,
        root: Path,
        journal: Journal,
    ) -> None:
        with journaling(journal):
            delete_path(root / "a.txt")
            rename_path(root / "dir", root / "renamed")
        # Something took the name back since.
        write_file(root / "dir/in-the-way")

        with pytest.raises(UndoError):
            journal.undo_to(0)

        assert len(_journal(tmp_path).changes) == 2


class TestItems:
    def test_failed_item_is_undone_and_the_others_kept(
        self,
        root: Path,
        journal: Journal,
    ) -> None:
        def failing_item() -> None:
            with undone_on_failure():
                delete_path(root / "dir")
                raise ValueError

        with journaling(journal):
            delete_path(root / "a.txt")
            item_done("first")
            with pytest.raises(ValueError):  # noqa: PT011 -- raised bare, just above
                failing_item()

        assert not (root / "a.txt").exists()
        assert (root / "dir/sub/c.txt").is_file()

    def test_next_process_knows_the_items_that_were_done(
        self,
        tmp_path: Path,
        root: Path,
    ) -> None:
        with journaling(_journal(tmp_path)):
            delete_path(root / "a.txt")
            item_done("first")
            assert not is_item_done("first"), "only an earlier run's items are skipped"

        with journaling(_journal(tmp_path)):
            assert is_item_done("first")
            assert not is_item_done("second")


class TestJournalFile:
    def test_nothing_is_written_until_something_changes(
        self,
        root: Path,
        journal: Journal,
    ) -> None:
        with journaling(journal):
            make_dirs(root / "dir")
            delete_path(root / "missing", missing_ok=True)
            item_done("nothing to do")

        assert not journal.started

    def test_scratch_files_are_not_recorded(self, root: Path, journal: Journal) -> None:
        with journaling(journal):
            make_dirs(root / "scratch")
            _create(root / "scratch")

        assert not journal.started

    def test_file_moved_aside_to_scratch_then_deleted_comes_back(
        self,
        root: Path,
        journal: Journal,
    ) -> None:
        before = tree_snapshot(root)
        (root / "scratch").mkdir()
        with journaling(journal):
            rename_path(root / "a.txt", root / "scratch/a.txt")
            delete_path(root / "scratch/a.txt")

        journal.undo_to(0)
        (root / "scratch").rmdir()

        assert tree_snapshot(root) == before

    def test_line_a_kill_cut_short_is_ignored(
        self,
        tmp_path: Path,
        root: Path,
        journal: Journal,
    ) -> None:
        with journaling(journal):
            delete_path(root / "a.txt")
        with (tmp_path / "log").open("a") as f:
            f.write('{"type": "mov')

        header, entries = read_journal(tmp_path / "log")

        assert (header, len(entries)) == (_HEADER, 1)

    @pytest.mark.parametrize("line", ["not json", '{"type": "unknown"}', "{}"])
    def test_any_other_unreadable_line_is_an_error(
        self,
        tmp_path: Path,
        line: str,
    ) -> None:
        log = tmp_path / "log"
        log.write_text(f"{json.dumps(_HEADER)}\n{line}\n")

        with pytest.raises(JournalFormatError) as exc_info:
            read_journal(log)

        assert exc_info.value.line_number == 2

    def test_without_a_journal_the_change_is_only_made(self, root: Path) -> None:
        delete_path(root / "dir")
        move_file(root / "a.txt", root / "b.txt")

        assert {p.name for p in root.iterdir()} == {"b.txt", "empty", "link"}
