import errno
import os
from collections.abc import Callable
from itertools import count
from pathlib import Path

import pytest

from photree.albums.renamer import (
    RenameAction,
    RenameCollisionError,
    RenameCsvColumnsError,
    RenameInterruptedError,
    RenamePhase,
    StrandedRenameError,
    check_rename_collisions,
    execute_renames,
    require_no_stranded_renames,
    validate_rename_csv_columns,
)


def _album(parent: Path, name: str) -> Path:
    path = parent / name
    path.mkdir(parents=True)
    (path / "marker.txt").write_text(name, encoding="utf-8")
    return path


def _action(path: Path, new_name: str) -> RenameAction:
    return RenameAction(album_path=path, current_name=path.name, new_name=new_name)


def _parent(album_dir: Path) -> Path:
    return album_dir.parent


def _marker(path: Path) -> str:
    return (path / "marker.txt").read_text(encoding="utf-8")


class TestExecuteRenames:
    def test_swap(self, tmp_path: Path) -> None:
        # Regression: renaming in place hit "directory not empty" on the
        # first move, after collision checks had passed.
        a = _album(tmp_path, "2024-01-01 - A")
        b = _album(tmp_path, "2024-01-01 - B")
        actions = (_action(a, b.name), _action(b, a.name))
        check_rename_collisions(actions)

        result = execute_renames(actions, staging_root_fn=_parent)

        assert result.failure is None
        assert result.renamed == 2
        assert _marker(tmp_path / "2024-01-01 - A") == "2024-01-01 - B"
        assert _marker(tmp_path / "2024-01-01 - B") == "2024-01-01 - A"

    def test_chain(self, tmp_path: Path) -> None:
        a = _album(tmp_path, "2024-01-01 - A")
        b = _album(tmp_path, "2024-01-01 - B")
        actions = (_action(a, "2024-01-01 - B"), _action(b, "2024-01-01 - C"))
        check_rename_collisions(actions)

        result = execute_renames(actions, staging_root_fn=_parent)

        assert result.failure is None
        assert sorted(p.name for p in tmp_path.iterdir()) == [
            "2024-01-01 - B",
            "2024-01-01 - C",
        ]
        assert _marker(tmp_path / "2024-01-01 - B") == "2024-01-01 - A"
        assert _marker(tmp_path / "2024-01-01 - C") == "2024-01-01 - B"

    def test_failure_rolls_back_and_reports(self, tmp_path: Path) -> None:
        a = _album(tmp_path, "2024-01-01 - A")
        b = _album(tmp_path, "2024-01-01 - B")
        # An occupied, non-empty target the collision check was not told about
        # (e.g. created concurrently): the final move of B fails.
        _album(tmp_path, "2024-01-01 - Taken")
        actions = (_action(a, "2024-01-01 - A2"), _action(b, "2024-01-01 - Taken"))

        result = execute_renames(actions, staging_root_fn=_parent)

        assert result.renamed == 0
        assert result.failure is not None
        assert result.failure.phase == RenamePhase.FINALIZE
        assert result.failure.action == actions[1]
        assert result.failure.stranded == ()
        assert sorted(p.name for p in tmp_path.iterdir()) == [
            "2024-01-01 - A",
            "2024-01-01 - B",
            "2024-01-01 - Taken",
        ]


def _interrupted_on_call(n: int) -> Callable[[Path, Path], None]:
    """Rename like :meth:`Path.rename`, but raise ``KeyboardInterrupt`` on call *n*."""
    calls = count(1)

    def rename(src: Path, dst: Path) -> None:
        if next(calls) == n:
            raise KeyboardInterrupt
        src.rename(dst)

    return rename


class TestInterruptedRenames:
    @pytest.mark.parametrize(
        ("call", "phase"),
        [(2, RenamePhase.STAGE), (4, RenamePhase.FINALIZE)],
    )
    def test_interruption_rolls_back_then_is_re_raised(
        self,
        tmp_path: Path,
        call: int,
        phase: RenamePhase,
    ) -> None:
        """Regression: Ctrl-C left albums hidden in the staging area."""
        a = _album(tmp_path, "2024-01-01 - A")
        b = _album(tmp_path, "2024-01-01 - B")
        actions = (_action(a, "2024-01-01 - A2"), _action(b, "2024-01-01 - B2"))

        with pytest.raises(RenameInterruptedError) as excinfo:
            execute_renames(
                actions,
                staging_root_fn=_parent,
                rename=_interrupted_on_call(call),
            )

        assert isinstance(excinfo.value, KeyboardInterrupt)
        assert excinfo.value.failure.phase == phase
        assert isinstance(excinfo.value.failure.cause, KeyboardInterrupt)
        assert excinfo.value.failure.stranded == ()
        assert sorted(p.name for p in tmp_path.iterdir()) == [
            "2024-01-01 - A",
            "2024-01-01 - B",
        ]

    def test_paths_the_rollback_cannot_restore_are_reported(
        self,
        tmp_path: Path,
    ) -> None:
        a = _album(tmp_path, "2024-01-01 - A")
        b = _album(tmp_path, "2024-01-01 - B")
        actions = (_action(a, "2024-01-01 - A2"), _action(b, "2024-01-01 - B2"))
        calls = count(1)

        def rename(src: Path, dst: Path) -> None:
            # Interrupt staging B, then fail to move A back.
            if next(calls) in {2, 3}:
                raise KeyboardInterrupt
            src.rename(dst)

        with pytest.raises(RenameInterruptedError) as excinfo:
            execute_renames(actions, staging_root_fn=_parent, rename=rename)

        staged = tmp_path / ".photree" / "staging" / "renaming" / "0" / a.name
        assert excinfo.value.failure.stranded == ((staged, a),)

    def test_albums_on_another_filesystem_than_the_staging_area_move_nothing(
        self,
        tmp_path: Path,
    ) -> None:
        a = _album(tmp_path, "2024-01-01 - A")
        b = _album(tmp_path, "2024-01-01 - B")
        actions = (_action(a, "2024-01-01 - A2"), _action(b, "2024-01-01 - B2"))

        def rename(src: Path, dst: Path) -> None:
            raise OSError(errno.EXDEV, os.strerror(errno.EXDEV), src, None, dst)

        result = execute_renames(actions, staging_root_fn=_parent, rename=rename)

        assert result.renamed == 0
        assert result.failure is not None
        assert result.failure.phase == RenamePhase.STAGE
        assert result.failure.action == actions[0]
        assert isinstance(result.failure.cause, OSError)
        assert result.failure.cause.errno == errno.EXDEV
        assert result.failure.stranded == ()
        assert sorted(p.name for p in tmp_path.iterdir()) == [a.name, b.name]


class TestRequireNoStrandedRenames:
    def test_albums_left_by_an_earlier_run_are_named(self, tmp_path: Path) -> None:
        staging = Path(".photree", "staging", "renaming")
        a = _album(tmp_path / "a" / staging / "0", "2024-01-01 - A")
        b = _album(tmp_path / "b" / staging / "2", "2024-01-01 - B")
        _album(tmp_path / "a", "2024-01-01 - C")

        with pytest.raises(StrandedRenameError) as excinfo:
            require_no_stranded_renames([tmp_path / "a", tmp_path / "b"])

        assert [(s.path, s.target) for s in excinfo.value.albums] == [
            (a, tmp_path / "a" / a.name),
            (b, tmp_path / "b" / b.name),
        ]

    def test_roots_without_staged_albums_pass(self, tmp_path: Path) -> None:
        _album(tmp_path, "2024-01-01 - A")

        require_no_stranded_renames([tmp_path])


class TestCheckRenameCollisions:
    def test_existing_unrelated_target_collides(self, tmp_path: Path) -> None:
        a = _album(tmp_path, "2024-01-01 - A")
        _album(tmp_path, "2024-01-01 - B")
        with pytest.raises(RenameCollisionError):
            check_rename_collisions((_action(a, "2024-01-01 - B"),))

    def test_two_renames_to_same_target_collide(self, tmp_path: Path) -> None:
        a = _album(tmp_path, "2024-01-01 - A")
        b = _album(tmp_path, "2024-01-01 - B")
        with pytest.raises(RenameCollisionError):
            check_rename_collisions(
                (_action(a, "2024-01-01 - C"), _action(b, "2024-01-01 - C")),
            )

    def test_case_only_rename_does_not_collide(self, tmp_path: Path) -> None:
        # Regression: on a case-insensitive filesystem (macOS by default) the
        # new spelling already exists, as the album itself, and was refused.
        a = _album(tmp_path, "2024-01-01 - trip")
        action = _action(a, "2024-01-01 - Trip")
        check_rename_collisions((action,))

        result = execute_renames((action,), staging_root_fn=_parent)

        assert result.failure is None
        assert [p.name for p in tmp_path.iterdir()] == ["2024-01-01 - Trip"]


class TestValidateRenameCsvColumns:
    def test_header_with_extra_columns_is_valid(self) -> None:
        validate_rename_csv_columns(["id", "path", "series", "title", "location"])

    def test_missing_column_is_named(self) -> None:
        with pytest.raises(RenameCsvColumnsError) as exc_info:
            validate_rename_csv_columns(["id", "series", "title"])
        assert exc_info.value.missing == ("location",)

    def test_file_without_header_misses_every_column(self) -> None:
        with pytest.raises(RenameCsvColumnsError) as exc_info:
            validate_rename_csv_columns(None)
        assert exc_info.value.missing == ("id", "series", "title", "location")
