"""``collection period add``, ``set`` and ``remove``."""

from pathlib import Path

import pytest

from photree.collection.store.metadata import load_collection_metadata
from photree.collection.store.protocol import CollectionMetadata, SelectionSubject
from tests.fakes import invoke_cli
from tests.testkit import (
    make_era,
    make_event,
    make_gallery,
    make_gallery_album,
    make_selection,
)

_PERIODS = ("2019--2020 - First flat", "2024-07--")


@pytest.fixture
def gallery(tmp_path: Path) -> Path:
    return make_gallery(tmp_path, faces_enabled=False)


@pytest.fixture
def era(gallery: Path) -> Path:
    return make_era(gallery, "Living in Lisbon", periods=_PERIODS)


def _period(era: Path, verb: str, *args: str) -> tuple[int, str]:
    result = invoke_cli(["collection", "period", verb, "-c", str(era), *args])
    return result.exit_code, result.output


def _load(collection_dir: Path) -> CollectionMetadata:
    metadata = load_collection_metadata(collection_dir)
    assert metadata is not None
    return metadata


def _periods(era: Path) -> list[tuple[str, str | None]]:
    return [(p.dates, p.title) for p in _load(era).periods or []]


class TestChangeOnePeriod:
    @pytest.mark.parametrize(
        ("args", "periods"),
        [
            (
                ("add", "2022 - Visit"),
                [("2019--2020", "First flat"), ("2022", "Visit"), ("2024-07--", None)],
            ),
            (
                ("set", "2024-07--", "2024-07--2025-01"),
                [("2019--2020", "First flat"), ("2024-07--2025-01", None)],
            ),
            (
                ("set", "First flat", "2018--2020"),
                [("2018--2020", "First flat"), ("2024-07--", None)],
            ),
            (("remove", "First flat"), [("2024-07--", None)]),
        ],
        ids=["add", "set-by-dates", "dates-alone-keep-the-title", "remove"],
    )
    def test_keeps_the_others_in_order(
        self,
        era: Path,
        args: tuple[str, str],
        periods: list[tuple[str, str | None]],
    ) -> None:
        eras_dir = era.parent

        code, output = _period(era, *args)

        assert code == 0, output
        # The refresh names the era after its new periods.
        [renamed] = eras_dir.iterdir()
        assert _periods(renamed) == periods

    def test_era_lists_what_starts_in_the_new_period(
        self,
        gallery: Path,
        era: Path,
    ) -> None:
        _, album = make_gallery_album(gallery, "2022-07-14 - Lake")
        _, trip = make_event(gallery, "2022-07-14 - Trip", albums=[album])

        code, output = _period(era, "add", "2022")

        assert code == 0, output
        assert _load(era).collections == [trip]

    def test_dry_run_writes_nothing(self, era: Path) -> None:
        before = _load(era)

        code, output = _period(era, "add", "2022", "-n")

        assert code == 0, output
        assert "Would update" in output
        assert "+ 2022" in output
        assert _load(era) == before

    @pytest.mark.parametrize(
        ("args", "said"),
        [
            (("add", "2020-06--2021"), "overlap"),
            (("add", "2022 - First flat"), "has the title 'First flat'"),
            (("set", "Second flat", "2022"), "title or dates 'Second flat'"),
            (("remove", "2023"), "title or dates '2023'"),
        ],
    )
    def test_refused(self, era: Path, args: tuple[str, str], said: str) -> None:
        before = _load(era)

        code, output = _period(era, *args)

        assert code == 2
        assert said in output
        assert _load(era) == before

    def test_last_period_is_not_removed(self, gallery: Path) -> None:
        era = make_era(gallery, "Porto", periods=["2023"])

        code, output = _period(era, "remove", "2023")

        assert code == 2
        assert "this is its last" in output


class TestSelectionOfThePeriod:
    @pytest.fixture
    def best(self, gallery: Path, era: Path) -> Path:
        best, _ = make_selection(gallery, "Best of the flat")
        invoke_cli(
            [
                *("collection", "metadata", "set", "-c", str(best)),
                *("--of", str(era), "--of-period", "First flat"),
                "--no-gallery-refresh",
            ],
        )
        return best

    def test_follows_the_new_title(self, era: Path, best: Path) -> None:
        code, output = _period(era, "set", "First flat", "2019--2020 - Alfama")

        assert code == 0, output
        assert _load(best).of == SelectionSubject(
            collection=_load(era).id,
            period="Alfama",
        )

    def test_keeps_the_period_from_being_removed(self, era: Path, best: Path) -> None:
        code, output = _period(era, "remove", "First flat")

        assert code == 2
        assert best.name in output
