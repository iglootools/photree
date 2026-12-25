"""
The commands that change files, run through the command log.

A command is killed for real: it runs in a process of its own, which exits
without cleaning up at a chosen point, as ``kill -9`` or a power cut would.
"""

import json
import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path

import pytest
import typer
from typer.testing import Result

from photree.album.id import format_album_external_id
from photree.album.store.metadata import load_album_metadata
from photree.cli import app
from photree.cli.command_log import find_spec
from photree.clihelpers.commands import CommandSpec
from photree.common.sysdeps import SystemDependency
from photree.foundation.commandlog import find_command, log_path
from tests.fakes import (
    WRITTEN_TIMESTAMPS_RUNTIME,
    RecordingAlbumsRefresh,
    fake_runtime,
    invoke_cli,
)
from tests.testkit import (
    add_consistent_ios_album,
    make_album,
    make_gallery,
    make_gallery_album,
    make_gallery_collection,
    make_timed_album,
    tree_snapshot,
    write_file,
)

_MOVED = "ios-main/orig-img/IMG_0001.HEIC"

# Runs a command and exits the process, with nothing cleaned up, as it ends the
# step named: a move, or the first album of a batch.
_KILLED = """
import os, sys
from photree.common import journal
from tests.fakes import WRITTEN_TIMESTAMPS_RUNTIME, invoke_cli

step, count, *args = sys.argv[1:]
real_announce = journal.Journal.announce
seen = []
def announce(self, *entries):
    real_announce(self, *entries)
    seen.extend(e for e in entries if type(e).__name__ == step)
    if len(seen) >= int(count):
        os._exit(9)
journal.Journal.announce = announce
result = invoke_cli(args, runtime=WRITTEN_TIMESTAMPS_RUNTIME)
print(result.output)
os._exit(0)
"""


def _kill(args: list[str], *, step: str, count: int = 1) -> None:
    """Run *args*, killed as it writes its *count*-th *step* to the journal."""
    completed = subprocess.run(
        [sys.executable, "-c", _KILLED, step, str(count), *args],
        cwd=Path(__file__).parents[3],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 9, completed.stdout + completed.stderr


def _output(result: Result) -> str:
    return " ".join(result.output.split())


@pytest.fixture
def albums(tmp_path: Path) -> tuple[Path, Path]:
    """Two albums outside any gallery."""
    source, _ = make_album(tmp_path, "2024-07-14 - Source")
    dest, _ = make_album(tmp_path, "2024-07-15 - Dest")
    write_file(source / "ios-main/orig-img/IMG_0001.AAE")
    (dest / _MOVED).unlink()
    return source, dest


def _mv_args(albums: tuple[Path, Path]) -> list[str]:
    source, dest = albums
    return ["album", "mv-media", "-s", str(source), "-d", str(dest), _MOVED]


@pytest.fixture
def killed_move(albums: tuple[Path, Path]) -> tuple[Path, Path]:
    """Kill a move between *albums* with one of its two files moved."""
    _kill(_mv_args(albums), step="Moved", count=2)
    return albums


class TestInterruptedCommand:
    @pytest.mark.parametrize("held", [0, 1], ids=["source", "dest"])
    def test_every_album_it_changes_refuses_another_change(
        self,
        killed_move: tuple[Path, Path],
        held: int,
    ) -> None:
        album = killed_move[held]

        for dry_run in ([], ["-n"]):
            result = invoke_cli(["album", "refresh", "-a", str(album), *dry_run])

            assert result.exit_code == 1
            assert "did not finish: 'photree album mv-media'" in _output(result)
            assert "'photree command-log resume --dir" in _output(result)

    def test_reading_goes_on(self, killed_move: tuple[Path, Path]) -> None:
        for command in ("show", "stats", "list-media"):
            result = invoke_cli(["album", command, "-a", str(killed_move[0])])

            assert result.exit_code == 0, result.output

    def test_check_fails_and_names_it(self, killed_move: tuple[Path, Path]) -> None:
        result = invoke_cli(["album", "check", "-a", str(killed_move[1])])

        assert result.exit_code == 1
        assert "did not finish: 'photree album mv-media'" in _output(result)

    def test_export_is_refused(
        self,
        tmp_path: Path,
        killed_move: tuple[Path, Path],
    ) -> None:
        write_file(tmp_path / "share/.photree-share")
        share = ["--share-dir", str(tmp_path / "share")]

        for group in ("album", "albums"):
            result = invoke_cli([group, "export", "-a", str(killed_move[0]), *share])

            assert result.exit_code == 1
            assert "did not finish" in _output(result)

    def test_gallery_import_of_it_is_refused(
        self,
        tmp_path: Path,
        killed_move: tuple[Path, Path],
    ) -> None:
        gallery = make_gallery(tmp_path / "g")

        result = invoke_cli(
            ["gallery", "import", "-a", str(killed_move[0]), "-g", str(gallery)],
        )

        assert result.exit_code == 1
        assert "did not finish" in _output(result)
        assert not (gallery / "albums").exists()

    def test_show_describes_it(self, killed_move: tuple[Path, Path]) -> None:
        result = invoke_cli(["command-log", "show", "-d", str(killed_move[1])])

        assert "Command: photree album mv-media" in result.output
        assert "State: unfinished" in result.output
        assert f"files: {_MOVED}" in result.output

    def test_stuck_command_names_the_process_to_stop(self, tmp_path: Path) -> None:
        blocked: list[Result] = []

        def _run_another(*_: object) -> bool:
            blocked.append(invoke_cli(["album", "refresh", "-a", str(album)]))
            return True

        gallery = make_gallery(tmp_path / "g", faces_enabled=False)
        album, _ = make_gallery_album(gallery, "2024-07-14 - Trip")
        invoke_cli(
            ["album", "rm-media", "-a", str(album), _MOVED],
            runtime=replace(
                fake_runtime(*SystemDependency),
                refresh_gallery=_run_another,
            ),
        )

        [result] = blocked
        assert result.exit_code == 1
        assert f"'kill {os.getpid()}'" in _output(result)


class TestRollback:
    def test_puts_everything_back(self, albums: tuple[Path, Path]) -> None:
        before = [tree_snapshot(a) for a in albums]
        _kill(_mv_args(albums), step="Moved", count=2)

        planned = invoke_cli(["command-log", "rollback", "-n", "-d", str(albums[0])])
        assert "Would undo" in planned.output
        assert find_command(albums[0]) is not None
        result = invoke_cli(["command-log", "rollback", "-d", str(albums[0])])

        assert result.exit_code == 0, result.output
        assert [tree_snapshot(a) for a in albums] == before
        assert find_command(albums[1]) is None

    def test_rename_leaves_no_staging_directory(self, tmp_path: Path) -> None:
        _, album_id = make_album(tmp_path / "albums", "2024-07-14 - Trip")
        csv_file = tmp_path / "rename.csv"
        row = f"{format_album_external_id(album_id)},,Hike,"
        write_file(csv_file, f"id,series,title,location\n{row}\n")
        before = tree_snapshot(tmp_path / "albums")
        directory = ["-d", str(tmp_path / "albums")]
        _kill(
            ["albums", "rename-from-csv", str(csv_file), *directory],
            step="Moved",
            count=2,
        )

        result = invoke_cli(["command-log", "rollback", *directory])

        assert result.exit_code == 0, result.output
        assert tree_snapshot(tmp_path / "albums") == before

    def test_nothing_to_roll_back_is_an_error(self, tmp_path: Path) -> None:
        result = invoke_cli(["command-log", "rollback", "-d", str(tmp_path)])

        assert result.exit_code == 1
        assert "No unfinished command" in result.output


class TestResume:
    @pytest.mark.parametrize(
        "again",
        [
            lambda albums: ["command-log", "resume", "-d", str(albums[1])],
            _mv_args,
        ],
        ids=["resume", "same-command-typed-again"],
    )
    def test_finishes_the_command(
        self,
        killed_move: tuple[Path, Path],
        again: Callable[[tuple[Path, Path]], list[str]],
        chdir: Callable[[Path], None],
    ) -> None:
        source, dest = killed_move
        # The killed command ran from there, which "the same request" includes.
        chdir(Path(__file__).parents[3])

        result = invoke_cli(again(killed_move))

        assert result.exit_code == 0, result.output
        assert "Resuming 'photree album mv-media'" in result.output
        assert (dest / _MOVED).is_file()
        assert (dest / "ios-main/orig-img/IMG_0001.AAE").is_file()
        assert not (source / _MOVED).exists()
        assert find_command(source) is None
        assert find_command(dest) is None

    def test_batch_keeps_the_albums_already_done(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        first, _ = make_gallery_album(gallery, "2024-07-14 - First")
        second, _ = make_gallery_album(gallery, "2024-07-15 - Second")
        flags = ["-a", str(first), "-a", str(second), "--no-gallery-refresh"]
        _kill(["albums", "fix", "--new-id", *flags], step="ItemDone")
        new_id = load_album_metadata(first)
        old_id = load_album_metadata(second)

        result = invoke_cli(["command-log", "resume", "-d", str(gallery)])

        assert result.exit_code == 0, result.output
        assert load_album_metadata(first) == new_id
        assert load_album_metadata(second) != old_id


class TestRegroupedAlbums:
    """A split, merge or rename moves or deletes the albums it is given."""

    @pytest.fixture(params=[False, True], ids=["outside-gallery", "in-gallery"])
    def parent(self, request: pytest.FixtureRequest, tmp_path: Path) -> Path:
        """Where the albums are."""
        if not request.param:
            return tmp_path / "albums"
        return make_gallery(tmp_path, faces_enabled=False) / "albums/2024"

    def _kill_split(self, parent: Path, step: str, count: int) -> dict[str, str]:
        """Kill a split, and return what *parent* held before."""
        photos = {k: f"2024-07-14T1{n}:00:00" for n, k in enumerate("abcd")}
        album = make_timed_album(parent / "2024-07-14 - Lake", {"std-main": photos})
        before = tree_snapshot(parent)
        args = ["album", "split", "-a", str(album), "--max-media", "2"]
        _kill(args, step=step, count=count)
        return before

    def _kill_merge(self, parent: Path, step: str, count: int) -> dict[str, str]:
        """Kill a merge, and return what *parent* held before."""
        albums = [
            make_timed_album(parent / name, {"std-main": {stem: "unknown"}})
            for name, stem in (("2024-07-14 - A", "a"), ("2024-07-15 - B", "b"))
        ]
        before = tree_snapshot(parent)
        dirs = [arg for a in albums for arg in ("-a", str(a))]
        _kill(["albums", "merge", *dirs], step=step, count=count)
        return before

    def _command_log(self, action: str, parent: Path) -> None:
        result = invoke_cli(
            ["command-log", action, "-d", str(parent)],
            runtime=replace(
                WRITTEN_TIMESTAMPS_RUNTIME,
                refresh_albums=RecordingAlbumsRefresh(),
            ),
        )
        assert result.exit_code == 0, result.output

    # The album renamed, the new one moved in, then its photos one by one.
    @pytest.mark.parametrize("count", [1, 2, 3, 4])
    def test_split_is_undone(self, parent: Path, count: int) -> None:
        before = self._kill_split(parent, "Moved", count)

        self._command_log("rollback", parent)

        assert tree_snapshot(parent) == before

    @pytest.mark.parametrize("count", [1, 2, 3, 4])
    def test_split_is_resumed(self, parent: Path, count: int) -> None:
        self._kill_split(parent, "Moved", count)

        self._command_log("resume", parent)

        assert {
            p.name: {f.name for f in (p / "std-main/orig-img").iterdir()}
            for p in parent.iterdir()
        } == {
            "2024-07-14 - 01 - Lake": {"a.jpg", "b.jpg"},
            "2024-07-14 - 02 - Lake": {"c.jpg", "d.jpg"},
        }

    @pytest.mark.parametrize(
        ("step", "count"),
        [("Moved", 1), ("Replaced", 1), ("Moved", 2)],
        ids=["photo-moved", "album-deleted", "album-renamed"],
    )
    def test_merge_is_undone_or_resumed(
        self,
        parent: Path,
        step: str,
        count: int,
    ) -> None:
        before = self._kill_merge(parent, step, count)

        self._command_log("rollback", parent)
        assert tree_snapshot(parent) == before

        dirs = [arg for a in sorted(parent.iterdir()) for arg in ("-a", str(a))]
        _kill(["albums", "merge", *dirs], step=step, count=count)
        self._command_log("resume", parent)
        [merged] = parent.iterdir()
        assert merged.name == "2024-07-14--2024-07-15 - A"
        photos = {p.name for p in (merged / "std-main/orig-img").iterdir()}
        assert photos == {"a.jpg", "b.jpg"}

    def _rename_args(self, parent: Path) -> list[str]:
        """Return a rename of two new albums of *parent*, listed one by one."""
        albums = [
            make_album(parent, name) for name in ("2024-07-14 - A", "2024-07-15 - B")
        ]
        csv_file = parent.parent / "rename.csv"
        write_file(
            csv_file,
            "id,series,title,location\n"
            + "".join(
                f"{format_album_external_id(album_id)},,New {album.name[-1]},\n"
                for album, album_id in albums
            ),
        )
        dirs = [arg for album, _ in albums for arg in ("-a", str(album))]
        # Its refresh would convert the photos, which are not real ones.
        flags = ["--no-gallery-refresh"]
        return ["albums", "rename-from-csv", str(csv_file), *dirs, *flags]

    def test_renamed_albums_are_free_for_the_next_command(self, parent: Path) -> None:
        renamed = invoke_cli(self._rename_args(parent))

        assert renamed.exit_code == 0, renamed.output
        albums = [parent / "2024-07-14 - New A", parent / "2024-07-15 - New B"]
        assert sorted(parent.iterdir()) == albums
        for album in albums:
            assert find_command(album) is None
            assert [p.name for p in (album / ".photree").iterdir()] == ["album.yaml"]

    # Each album moves to the staging area, then each to its new name.
    @pytest.mark.parametrize("count", [1, 2, 3, 4])
    def test_rename_is_undone_or_resumed(self, parent: Path, count: int) -> None:
        args = self._rename_args(parent)
        before = tree_snapshot(parent)
        _kill(args, step="Moved", count=count)

        self._command_log("rollback", parent)
        assert tree_snapshot(parent) == before

        _kill(args, step="Moved", count=count)
        self._command_log("resume", parent)
        names = {p.name for p in parent.iterdir()}
        assert names == {"2024-07-14 - New A", "2024-07-15 - New B"}

    def test_undo_restores_the_collections(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        parent = gallery / "albums/2024"
        photos = {"a": "2024-07-14T10:00:00", "b": "2024-07-14T11:00:00"}
        album = make_timed_album(parent / "2024-07-14 - Lake", {"std-main": photos})
        metadata = load_album_metadata(album)
        assert metadata is not None
        make_gallery_collection(gallery, "2024 - Best", albums=[metadata.id])
        before = tree_snapshot(gallery)
        args = ["album", "split", "-a", str(album), "--max-media", "1"]
        _kill(args, step="Replaced", count=1)

        self._command_log("rollback", gallery)

        assert tree_snapshot(gallery) == before


class TestLogOfAnotherVersion:
    """What killed the command was, say, an upgrade."""

    @staticmethod
    def _rewrite(album: Path, change: Callable[[dict[str, object]], object]) -> None:
        """Rewrite the header of *album*'s log as version 0.1 would have."""
        log = log_path(album)
        header, *entries = log.read_text(encoding="utf-8").splitlines(keepends=True)
        record = json.loads(header)
        record["photree_version"] = "0.1"
        change(record)
        log.write_text(
            "".join([json.dumps(record) + "\n", *entries]),
            encoding="utf-8",
        )

    @pytest.mark.parametrize(
        "change",
        [
            lambda record: record.update(command="album gone"),
            lambda record: record["params"].update(gone=True),
            lambda record: record["params"].update(files=3),
            lambda record: record["params"].pop("files"),
        ],
        ids=["command-gone", "param-gone", "param-changed", "param-now-required"],
    )
    def test_command_that_changed_is_undone_or_resumed_with_its_version(
        self,
        killed_move: tuple[Path, Path],
        change: Callable[[dict[str, object]], object],
    ) -> None:
        source, dest = killed_move
        self._rewrite(source, change)

        resumed = invoke_cli(["command-log", "resume", "-d", str(source)])
        undone = invoke_cli(["command-log", "rollback", "-d", str(source)])

        assert resumed.exit_code == 1
        assert "'uvx photree@0.1 command-log resume --dir" in _output(resumed)
        assert undone.exit_code == 0, undone.output
        assert (source / "ios-main/orig-img/IMG_0001.AAE").is_file()
        assert find_command(dest) is None

    def test_log_that_cannot_be_read_names_its_version(
        self,
        killed_move: tuple[Path, Path],
    ) -> None:
        source = killed_move[0]
        self._rewrite(source, lambda record: record.pop("roots"))

        result = invoke_cli(["album", "refresh", "-a", str(source)])

        assert result.exit_code == 1
        assert "'uvx photree@0.1 command-log rollback --dir" in _output(result)


class TestDiscard:
    def test_needs_unsafe(self, killed_move: tuple[Path, Path]) -> None:
        source = str(killed_move[0])

        refused = invoke_cli(["command-log", "discard", "-d", source])
        accepted = invoke_cli(["command-log", "discard", "--unsafe", "-d", source])

        assert refused.exit_code == 2
        assert accepted.exit_code == 0, accepted.output
        assert find_command(killed_move[0]) is None
        assert ".photree/discarded-commands/" in accepted.output

    def test_undo_that_fails_suggests_it(
        self,
        killed_move: tuple[Path, Path],
    ) -> None:
        source = killed_move[0]
        # Something else took the place of the file that was moved.
        moved = source / "ios-main/orig-img/IMG_0001.AAE"
        assert not moved.exists()
        write_file(moved, "another")

        result = invoke_cli(["command-log", "rollback", "-d", str(source)])

        assert result.exit_code == 1
        assert "'photree command-log discard --unsafe --dir" in _output(result)
        assert moved.read_text() == "another"

    def test_works_on_a_log_that_cannot_be_read(
        self,
        killed_move: tuple[Path, Path],
    ) -> None:
        source, dest = killed_move
        log_path(source).write_text("damaged\n", encoding="utf-8")

        refused = invoke_cli(["album", "refresh", "-a", str(source)])
        discarded = invoke_cli(["command-log", "discard", "--unsafe", "-d", str(dest)])

        assert "photree command-log discard --unsafe --dir" in _output(refused)
        assert discarded.exit_code == 0, discarded.output
        assert find_command(source) is None


class TestSetAside:
    """What a discarded command left in the staging area, hidden from discovery."""

    @pytest.fixture
    def gallery(self, tmp_path: Path) -> Path:
        return make_gallery(tmp_path / "g", faces_enabled=False)

    @pytest.mark.parametrize("kind", ["replaced", "renaming/0", "moving/some-id"])
    @pytest.mark.parametrize(
        "command",
        [
            ["gallery", "refresh"],
            ["gallery", "refresh", "--dry-run"],
            ["gallery", "check"],
        ],
    )
    def test_stops_the_commands_that_would_miss_it(
        self,
        gallery: Path,
        kind: str,
        command: list[str],
    ) -> None:
        """Regression: a refresh deleted the collection the album alone backed."""
        album, _ = make_gallery_album(gallery, "2024-07-14 - Trip")
        hidden = gallery / ".photree/staging" / kind / album.name
        hidden.parent.mkdir(parents=True)
        album.rename(hidden)
        before = tree_snapshot(gallery)

        result = invoke_cli([*command, "-g", str(gallery)])

        assert result.exit_code == 1
        assert str(hidden) in result.output
        place = "collections" if kind.startswith("moving") else "albums"
        assert f"Move it to {gallery / place / '2024' / album.name}" in result.output
        assert tree_snapshot(gallery) == before

    def test_album_outside_a_gallery_is_looked_for_beside_it(
        self,
        tmp_path: Path,
    ) -> None:
        album, _ = make_album(tmp_path, "2024-07-14 - Trip")
        hidden = tmp_path / ".photree/staging/renaming/0/2024-07-15 - Hike"
        hidden.mkdir(parents=True)

        result = invoke_cli(["album", "refresh", "-a", str(album)])

        assert result.exit_code == 1
        assert str(hidden) in result.output

    def test_a_copy_of_an_album_that_is_there_is_not_to_be_moved(
        self,
        gallery: Path,
    ) -> None:
        album, _ = make_gallery_album(gallery, "2024-07-14 - Trip")
        (gallery / ".photree/staging/replaced" / album.name).mkdir(parents=True)

        result = invoke_cli(["gallery", "refresh", "-g", str(gallery)])

        assert result.exit_code == 1
        assert f"{album} exists too" in result.output

    def test_discard_names_it(self, tmp_path: Path) -> None:
        album, album_id = make_album(tmp_path, "2024-07-14 - Trip")
        csv_file = tmp_path / "rename.csv"
        csv_file.write_text(
            f"id,series,title,location\n{format_album_external_id(album_id)},,Hike,\n",
            encoding="utf-8",
        )
        rename = ["albums", "rename-from-csv", str(csv_file), "-d", str(tmp_path)]
        # The second move, out of the staging area, is recorded but not made.
        _kill(rename, step="Moved", count=2)

        result = invoke_cli(["command-log", "discard", "--unsafe", "-d", str(tmp_path)])

        assert result.exit_code == 0, result.output
        assert str(tmp_path / ".photree/staging/renaming/0" / album.name) in (
            result.output
        )


class TestFailedCommand:
    def test_failed_album_of_a_batch_is_put_back(self, tmp_path: Path) -> None:
        good, _ = make_album(tmp_path, "2024-07-14 - Good")
        bad, _ = make_album(tmp_path, "2024-07-15 - Bad")
        for album in (good, bad):
            add_consistent_ios_album(album)
            write_file(album / "ios-main/edit-img/IMG_E0009.HEIC")
            write_file(album / "ios-main/orig-img/IMG_0008.AAE")
        before = tree_snapshot(bad)
        # Its second deletion fails: the directory holding it is read-only.
        (bad / "ios-main/orig-img").chmod(0o500)

        result = invoke_cli(
            ["albums", "fix-ios", "--rm-orphan-sidecar", "-d", str(tmp_path)],
        )

        (bad / "ios-main/orig-img").chmod(0o700)
        assert result.exit_code == 1
        assert not (good / "ios-main/orig-img/IMG_0008.AAE").exists()
        assert tree_snapshot(bad) == before
        assert not log_path(tmp_path).exists()

    def test_interruption_puts_back_what_was_changing(
        self,
        tmp_path: Path,
    ) -> None:
        def _interrupt(*_: object) -> bool:
            raise KeyboardInterrupt

        gallery = make_gallery(tmp_path / "g", faces_enabled=False)
        album, _ = make_gallery_album(gallery, "2024-07-14 - Trip")
        before = (album / _MOVED).read_bytes()
        runtime = replace(
            fake_runtime(*SystemDependency),
            refresh_gallery=_interrupt,
        )

        result = invoke_cli(
            ["album", "rm-media", "-a", str(album), _MOVED],
            runtime=runtime,
        )

        assert result.exit_code != 0
        assert "What it was changing was put back." in result.output
        assert (album / _MOVED).read_bytes() == before
        assert find_command(album) is None


def _commands() -> Iterator[tuple[str, typer.main.TyperCommand]]:
    def walk(group: object, path: str) -> Iterator[tuple[str, typer.main.TyperCommand]]:
        for name, command in getattr(group, "commands", {}).items():
            if isinstance(command, typer.main.TyperCommand):
                yield f"{path}{name}", command
            yield from walk(command, f"{path}{name} ")

    return walk(typer.main.get_command(app), "")


def _specs() -> Iterator[tuple[str, CommandSpec]]:
    root = typer.main.get_command(app)
    return (
        (path, spec)
        for path, _ in _commands()
        if (spec := find_spec(root, path)) is not None
    )


class TestSpecs:
    def test_each_is_named_after_its_command(self) -> None:
        """The log finds the command to resume by that name."""
        specs = dict(_specs())

        assert len(specs) > 30
        assert {path: spec.name for path, spec in specs.items()} == {
            path: path for path in specs
        }

    def test_every_command_with_a_dry_run_is_logged(self) -> None:
        """A command that can be tried without changing anything changes files."""
        logged = dict(_specs())

        assert [
            path
            for path, command in _commands()
            if any(p.name == "dry_run" for p in command.params) and path not in logged
        ] == ["command-log rollback"]

    def test_parameters_survive_the_log(self, tmp_path: Path) -> None:
        spec = dict(_specs())["gallery import-all"]
        params = {
            "base_dir": None,
            "album_dirs": [tmp_path / "a", tmp_path / "b"],
            "dry_run": False,
        }

        assert spec.load_params(spec.dump_params(params)) == params
