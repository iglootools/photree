from pathlib import Path

import pytest

from photree.collection.store.metadata import (
    load_collection_metadata,
)
from photree.collection.store.protocol import (
    CollectionMetadata,
    SelectionSubject,
    ThemeMatches,
)
from tests.fakes import invoke_cli
from tests.testkit import (
    make_era,
    make_event,
    make_gallery,
    make_gallery_album,
    make_selection,
    make_theme,
)


def _load(collection_dir: Path) -> CollectionMetadata:
    metadata = load_collection_metadata(collection_dir)
    assert metadata is not None
    return metadata


def _periods(era: Path) -> list[str]:
    return [period.dates for period in _load(era).periods or []]


class TestCollectionMetadataSet:
    def test_periods_replace_the_ones_there_and_the_era_follows(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        _, album = make_gallery_album(gallery, "2024-07-14 - Hiking")
        _, trip = make_event(gallery, "2024-07-14 - Trip", albums=[album])
        era = make_era(gallery, "Lisbon", periods=["2019", "2021"])

        result = invoke_cli(
            ["collection", "metadata", "set", "-c", str(era), "--period", "2024--"],
        )

        assert result.exit_code == 0, result.output
        assert "periods: 2019, 2021 -> 2024--" in result.output
        renamed = era.with_name("2024-- - Lisbon")
        assert _periods(renamed) == ["2024--"]
        assert _load(renamed).thread == "place"
        assert _load(renamed).collections == [trip]

    def test_thread_alone_keeps_the_periods(self, tmp_path: Path) -> None:
        era = make_era(make_gallery(tmp_path), "Lisbon", periods=["2019 - Flat"])
        before = _load(era).periods

        result = invoke_cli(
            [
                *("collection", "metadata", "set", "-c", str(era)),
                *("--thread", "occupation", "--no-gallery-refresh"),
            ],
        )

        assert result.exit_code == 0, result.output
        assert "thread: place -> occupation" in result.output
        assert _load(era).periods == before

    def test_filter_of_a_theme_and_the_theme_follows(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        _, album = make_gallery_album(
            gallery,
            "2024-07-14 - Night ride",
            activities=["cycling"],
        )
        theme = make_theme(gallery, "Rides", activities=["bike"])

        result = invoke_cli(
            [
                *("collection", "metadata", "set", "-c", str(theme)),
                *("--activity", "cycling"),
            ],
        )

        assert result.exit_code == 0, result.output
        assert "activities: bike -> cycling" in result.output
        assert _load(theme).matched == ThemeMatches(albums=[album])

    def test_theme_keeps_a_filter(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        theme = make_theme(gallery, "Rides", activities=["cycling"])
        before = _load(theme)

        result = invoke_cli(
            [
                *("collection", "metadata", "set", "-c", str(theme)),
                *("--remove-activity", "cycling"),
            ],
        )

        assert result.exit_code == 2
        assert "a theme needs something to look for" in result.output
        assert _load(theme) == before

    def test_activities_of_an_event_and_the_theme_follows(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        _, album = make_gallery_album(gallery, "2024-07-14 - Lake")
        event, event_id = make_event(gallery, "2024-07-14 - Trip", albums=[album])
        trips = make_theme(gallery, "Trips", activities=["trip"])

        result = invoke_cli(
            ["collection", "metadata", "set", "-c", str(event), "--activity", "trip"],
        )

        assert result.exit_code == 0, result.output
        assert "activities: (none) -> trip" in result.output
        assert _load(event).activities == ["trip"]
        assert _load(trips).matched == ThemeMatches(collections=[event_id])

    def test_what_a_selection_is_of(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path, faces_enabled=False)
        era = make_era(gallery, "Lisbon", periods=["2024 - Summer"])
        selection, _ = make_selection(gallery, "Best")

        result = invoke_cli(
            [
                *("collection", "metadata", "set", "-c", str(selection)),
                *("--of", str(era), "--of-period", "Summer"),
            ],
        )

        assert result.exit_code == 0, result.output
        assert _load(selection).of == SelectionSubject(
            collection=_load(era).id,
            period="Summer",
        )

    @pytest.mark.parametrize(
        ("of", "period", "said"),
        [
            ("eras/2024 - Lisbon", "Winter", "no period of the era"),
            ("selections/Best", None, "cannot be of 'Best'"),
            (None, "Summer", "--of-period needs --of"),
        ],
    )
    def test_refuses_what_a_selection_cannot_be_of(
        self,
        tmp_path: Path,
        of: str | None,
        period: str | None,
        said: str,
    ) -> None:
        gallery = make_gallery(tmp_path)
        make_era(gallery, "Lisbon", periods=["2024 - Summer"])
        selection, _ = make_selection(gallery, "Best")

        result = invoke_cli(
            [
                *("collection", "metadata", "set", "-c", str(selection)),
                *(
                    ("--of", str(gallery / "collections" / of))
                    if of is not None
                    else ()
                ),
                *(("--of-period", period) if period is not None else ()),
            ],
        )

        assert result.exit_code == 2
        assert said in result.output

    def test_dry_run_writes_nothing(self, tmp_path: Path) -> None:
        era = make_era(make_gallery(tmp_path), "Lisbon", periods=["2019"])
        before = _load(era)

        result = invoke_cli(
            [
                "collection",
                "metadata",
                "set",
                "-c",
                str(era),
                "--thread",
                "lifestyle",
                "-n",
            ],
        )

        assert result.exit_code == 0, result.output
        assert "[dry-run] Would update" in result.output
        assert _load(era) == before

    @pytest.mark.parametrize(
        ("options", "said"),
        [
            ((), "No fields specified"),
            (("--thread", "lifestyle"), "are for eras"),
        ],
    )
    def test_refused_on_an_event_or_without_a_field(
        self,
        tmp_path: Path,
        options: tuple[str, ...],
        said: str,
    ) -> None:
        event, _ = make_event(make_gallery(tmp_path), "Trip")

        result = invoke_cli(
            ["collection", "metadata", "set", "-c", str(event), *options],
        )

        assert result.exit_code == 2
        assert said in result.output
