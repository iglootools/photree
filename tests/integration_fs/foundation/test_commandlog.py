"""Holding the command log, and finding who holds it."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from photree.common.filechanges import delete_path, rename_path
from photree.common.journal import journaling
from photree.foundation.commandlog import (
    LOCK_FILE,
    POINTER_FILE,
    CommandHeldError,
    CommandRecord,
    CommandState,
    NoCommandError,
    UnreadableLogError,
    discard_unreadable,
    find_command,
    find_command_around,
    hold_log,
    hold_unfinished,
    log_path,
    new_command_id,
    require_no_command,
    resolve_scope,
)
from photree.foundation.layout import PHOTREE_DIR
from tests.testkit import make_gallery, tree_snapshot, write_file


def _record(
    home: Path,
    *others: Path,
    command: str = "album fix",
) -> CommandRecord:
    return CommandRecord(
        id=new_command_id(),
        command=command,
        params={"force": True},
        cwd=home,
        home=home,
        roots=(home, *others),
        started_at=datetime(2024, 7, 14, tzinfo=UTC),
        photree_version="1.0",
    )


def _album(tmp_path: Path, name: str = "album") -> Path:
    album = tmp_path / name
    write_file(album / "a.txt")
    write_file(album / "b.txt")
    return album


def _leave_unfinished(record: CommandRecord, change: Path) -> None:
    """Hold the log and delete *change*, without ever settling the log."""
    with hold_log(record) as held, journaling(held.journal):
        delete_path(change)


class TestHoldLog:
    def test_second_command_is_refused_while_the_first_runs(
        self,
        tmp_path: Path,
    ) -> None:
        album = _album(tmp_path)
        first = _record(album)

        with (
            hold_log(first),
            pytest.raises(CommandHeldError) as exc_info,
            hold_log(_record(album)),
        ):
            pass

        assert exc_info.value.held.state is CommandState.RUNNING
        assert exc_info.value.held.record == first

    def test_command_that_changes_nothing_leaves_nothing(self, tmp_path: Path) -> None:
        album = _album(tmp_path)
        before = tree_snapshot(tmp_path)

        with hold_log(_record(album, _album(tmp_path, "other"))) as held:
            held.complete()

        assert not (album / PHOTREE_DIR).exists()
        assert before.items() <= tree_snapshot(tmp_path).items()

    def test_completed_command_leaves_nothing(self, tmp_path: Path) -> None:
        album = _album(tmp_path)

        with hold_log(_record(album)) as held, journaling(held.journal):
            delete_path(album / "a.txt")
            held.complete()

        assert [p.name for p in album.iterdir()] == ["b.txt"]
        assert find_command(album) is None

    def test_other_command_is_refused_after_an_unfinished_one(
        self,
        tmp_path: Path,
    ) -> None:
        album = _album(tmp_path)
        _leave_unfinished(_record(album), album / "a.txt")

        with (
            pytest.raises(CommandHeldError) as exc_info,
            hold_log(_record(album, command="album refresh")),
        ):
            pass

        assert exc_info.value.held.state is CommandState.UNFINISHED

    def test_same_request_continues_the_unfinished_one(self, tmp_path: Path) -> None:
        album = _album(tmp_path)
        _leave_unfinished(_record(album), album / "a.txt")

        with hold_log(_record(album)) as held:
            assert held.resuming
            held.journal.undo_to(0)
            held.complete()

        assert (album / "a.txt").is_file()

    def test_lock_file_a_killed_command_left_is_written_over(
        self,
        tmp_path: Path,
    ) -> None:
        """Regression: the end of its longer content made the holder unreadable."""
        album = _album(tmp_path)
        write_file(album / PHOTREE_DIR / LOCK_FILE, "x" * 10_000)
        record = _record(album)

        with hold_log(record):
            found = find_command(album)

        assert found is not None
        assert found.record == record

    def test_lock_is_let_go_when_its_file_cannot_be_deleted(
        self,
        tmp_path: Path,
    ) -> None:
        """Regression: the lock then outlived the command, as long as its error."""
        album = _album(tmp_path)
        log_dir = album / PHOTREE_DIR

        with pytest.raises(PermissionError) as error, hold_log(_record(album)):
            log_dir.chmod(0o500)
        log_dir.chmod(0o700)
        found = find_command(album)

        assert error.tb is not None
        assert found is None or found.state is not CommandState.RUNNING

    def test_unreadable_log_refuses(self, tmp_path: Path) -> None:
        album = _album(tmp_path)
        write_file(log_path(album), "not a log\n")

        with pytest.raises(UnreadableLogError), hold_log(_record(album)):
            pass


class TestOtherRoots:
    def test_command_holds_every_album_it_changes(self, tmp_path: Path) -> None:
        source, dest = _album(tmp_path, "source"), _album(tmp_path, "dest")

        with hold_log(_record(source, dest)):
            running = find_command(dest)
        _leave_unfinished(_record(source, dest), source / "a.txt")
        unfinished = find_command(dest)

        assert running is not None
        assert running.state is CommandState.RUNNING
        assert unfinished is not None
        assert unfinished.state is CommandState.UNFINISHED
        with pytest.raises(CommandHeldError):
            require_no_command([dest])

    def test_command_on_an_album_held_from_elsewhere_is_refused(
        self,
        tmp_path: Path,
    ) -> None:
        source, dest = _album(tmp_path, "source"), _album(tmp_path, "dest")
        other = _album(tmp_path, "other")
        _leave_unfinished(_record(source, dest), source / "a.txt")

        with pytest.raises(CommandHeldError), hold_log(_record(other, dest)):
            pass

        assert find_command(dest) is not None
        assert find_command(other) is None

    def test_settling_it_frees_them_all(self, tmp_path: Path) -> None:
        source, dest = _album(tmp_path, "source"), _album(tmp_path, "dest")
        _leave_unfinished(_record(source, dest), source / "a.txt")

        with hold_unfinished(dest) as held:
            held.complete()

        assert find_command(source) is None
        assert not (dest / PHOTREE_DIR).exists()

    def test_pointer_follows_an_album_the_command_renames(self, tmp_path: Path) -> None:
        album = _album(tmp_path)
        renamed = tmp_path / "renamed"

        with hold_log(_record(tmp_path, album)) as held, journaling(held.journal):
            rename_path(album, renamed)
            held.complete()

        assert not (renamed / PHOTREE_DIR / POINTER_FILE).exists()
        assert not album.exists()

    def test_pointer_to_a_command_that_is_gone_is_ignored(self, tmp_path: Path) -> None:
        source, dest = _album(tmp_path, "source"), _album(tmp_path, "dest")
        _leave_unfinished(_record(source, dest), source / "a.txt")
        log_path(source).unlink()

        assert find_command(dest) is None
        with hold_log(_record(dest)) as held:
            held.complete()


class TestDiscard:
    def test_keeps_the_log_and_what_was_deleted(self, tmp_path: Path) -> None:
        album = _album(tmp_path)
        record = _record(album)
        _leave_unfinished(record, album / "a.txt")

        with hold_unfinished(album) as held:
            (kept,) = held.discard()

        assert find_command(album) is None
        assert not (album / "a.txt").exists()
        assert [p.read_text() for p in kept.rglob("a.txt")] == ["data"]
        assert (kept / "command.jsonl").is_file()


class TestDiscardUnreadable:
    def test_keeps_the_log_and_what_was_deleted(self, tmp_path: Path) -> None:
        album = _album(tmp_path)
        _leave_unfinished(_record(album), album / "a.txt")
        log_path(album).write_text("damaged\n", encoding="utf-8")
        with pytest.raises(UnreadableLogError) as excinfo:
            find_command(album)

        kept = discard_unreadable(excinfo.value)

        assert find_command(album) is None
        assert (kept / "command.jsonl").read_text() == "damaged\n"
        assert [p.read_text() for p in kept.rglob("a.txt")] == ["data"]


class TestFind:
    def test_finds_the_command_from_a_directory_inside(self, tmp_path: Path) -> None:
        album = _album(tmp_path)
        inside = album / "sub/dir"
        inside.mkdir(parents=True)
        _leave_unfinished(_record(album), album / "a.txt")

        assert find_command(inside) is None
        assert find_command_around(inside) is not None

    def test_no_unfinished_command_is_an_error(self, tmp_path: Path) -> None:
        with pytest.raises(NoCommandError), hold_unfinished(tmp_path):
            pass


class TestResolveScope:
    def test_album_in_a_gallery_stands_for_the_gallery(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path).resolve()
        album = gallery / "albums/2024/x"
        album.mkdir(parents=True)

        scope = resolve_scope([album, gallery])

        assert scope is not None
        assert (scope.home, scope.roots) == (gallery, (gallery,))

    def test_batch_outside_a_gallery_logs_in_its_base_directory(
        self,
        tmp_path: Path,
    ) -> None:
        base = tmp_path.resolve()
        albums = [_album(base, "a"), _album(base, "b")]

        scope = resolve_scope(albums, base_dir=base)

        assert scope is not None
        assert (scope.home, scope.roots) == (base, tuple(albums))

    def test_nothing_that_exists_is_no_scope(self, tmp_path: Path) -> None:
        assert resolve_scope([tmp_path / "missing"]) is None
