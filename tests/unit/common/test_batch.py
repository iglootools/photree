from pathlib import Path

import pytest

from photree.common.batch import run_until_failure


class TestRunUntilFailure:
    def test_runs_every_item_in_order(self, tmp_path: Path) -> None:
        # Each directory needs the one before it.
        items = [tmp_path / "a", tmp_path / "a" / "b"]
        assert run_until_failure(Path.mkdir, items) == (2, None)

    def test_no_items_is_not_a_failure(self) -> None:
        assert run_until_failure(Path.mkdir, []) == (0, None)

    def test_stops_at_the_first_failure(self, tmp_path: Path) -> None:
        items = [tmp_path / "a", tmp_path / "missing" / "b", tmp_path / "c"]
        done, exc = run_until_failure(Path.mkdir, items)
        assert items[:done] == [tmp_path / "a"]
        assert isinstance(exc, FileNotFoundError)
        assert not (tmp_path / "c").exists()

    def test_other_exceptions_propagate(self) -> None:
        def broken(_: int) -> None:
            raise ValueError

        with pytest.raises(ValueError, match=r"^$"):
            run_until_failure(broken, [1])
