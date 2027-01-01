"""``album metadata set`` and ``edit``, and what the listings say after them."""

import csv
import io
from collections.abc import Sequence
from pathlib import Path

import pytest
from typer.testing import Result

from photree.album.curating import CuratedState, load_curated_state
from photree.album.store.curated import (
    AlbumKind,
    activities_path,
    curated_metadata_path,
)
from photree.foundation.activity import Activity
from photree.gps_track.id import format_gps_track_external_id
from tests.fakes import invoke_cli
from tests.testkit import (
    make_gallery,
    make_gallery_album,
    make_gps_track,
    write_file,
)


@pytest.fixture
def gallery(tmp_path: Path) -> Path:
    return make_gallery(tmp_path, faces_enabled=False)


@pytest.fixture
def album(gallery: Path) -> Path:
    make_gallery_album(gallery, "2024-07-13 - Picnic", activities=["meal"])
    path, _ = make_gallery_album(gallery, "2024-07-14 - Trail", activities=["walk"])
    return path


def _metadata(
    verb: str,
    album: Path,
    *args: str,
    answers: Sequence[str] = (),
) -> Result:
    return invoke_cli(
        ["album", "metadata", verb, "-a", str(album), "--no-gallery-refresh", *args],
        answers="".join(f"{a}\n" for a in answers),
    )


class TestSet:
    def test_sets_the_kind_and_the_activities(self, album: Path) -> None:
        result = _metadata(
            "set",
            album,
            *("--kind", "miscellaneous"),
            *("--add-activity", "hiking", "--remove-activity", "walk"),
        )

        assert result.exit_code == 0, result.output
        assert "kind: event (default) -> miscellaneous" in result.output
        assert "activities: walk -> hiking" in result.output
        assert load_curated_state(album) == CuratedState(
            AlbumKind.MISCELLANEOUS,
            (Activity("hiking"),),
        )

    def test_a_dry_run_writes_nothing(self, album: Path) -> None:
        result = _metadata("set", album, "--kind", "miscellaneous", "--dry-run")

        assert result.exit_code == 0, result.output
        assert "Would update" in result.output
        assert not curated_metadata_path(album).exists()

    @pytest.mark.parametrize(
        "args",
        [
            (),
            ("--add-activity", " "),
            ("--remove-activity", "hikking"),
            ("--kind", "random"),
        ],
        ids=["nothing", "empty", "not-there", "unknown-kind"],
    )
    def test_refuses(self, album: Path, args: tuple[str, ...]) -> None:
        assert _metadata("set", album, *args).exit_code == 2
        assert load_curated_state(album) == CuratedState(None, (Activity("walk"),))

    def test_refuses_a_directory_that_is_no_album(self, tmp_path: Path) -> None:
        (tmp_path / "other").mkdir()

        result = _metadata("set", tmp_path / "other", "--kind", "event")

        assert result.exit_code == 1
        assert "is not an album" in result.output

    def test_a_layout_photree_cannot_change_is_left_alone(self, album: Path) -> None:
        text = "activities: [{type: walk}]\n"
        write_file(activities_path(album), text)

        result = _metadata("set", album, "--kind", "event", "--add-activity", "x")

        assert result.exit_code == 1
        assert "Edit it by hand" in result.output
        assert activities_path(album).read_text(encoding="utf-8") == text
        assert not curated_metadata_path(album).exists()


class TestEdit:
    def test_writes_the_answers(self, album: Path) -> None:
        result = _metadata("edit", album, answers=["misc", "walk, meal"])

        assert result.exit_code == 0, result.output
        assert "Activities used in the gallery" in result.output
        assert load_curated_state(album) == CuratedState(
            AlbumKind.MISCELLANEOUS,
            (Activity("meal"), Activity("walk")),
        )

    def test_enter_keeps_what_is_there(self, album: Path) -> None:
        assert _metadata("edit", album, answers=["", ""]).exit_code == 0
        assert load_curated_state(album) == CuratedState(
            AlbumKind.EVENT,
            (Activity("walk"),),
        )

    def test_asks_again_about_an_activity_no_album_has(self, album: Path) -> None:
        result = _metadata(
            "edit",
            album,
            answers=["?", "event", "mael", "n", "meal"],
        )

        assert result.exit_code == 0, result.output
        assert load_curated_state(album).activities == ("meal",)

    def test_none_removes_the_activities(self, album: Path) -> None:
        assert _metadata("edit", album, answers=["", "none"]).exit_code == 0
        assert load_curated_state(album).activities == ()


def test_the_listing_has_the_kind_and_the_activities(
    gallery: Path,
    album: Path,
) -> None:
    _metadata("set", album, "--kind", "miscellaneous")

    result = invoke_cli(["gallery", "list-albums", "-g", str(gallery), "-o", "csv"])

    rows = list(csv.DictReader(io.StringIO(result.stdout)))
    assert [(r["kind"], r["activities"]) for r in rows] == [
        ("", "meal"),
        ("miscellaneous", "walk"),
    ]


def test_show_has_the_kind_and_the_activities(album: Path) -> None:
    result = invoke_cli(["album", "show", "-a", str(album)])

    assert "event (default)" in result.output
    assert "walk" in result.output


class TestSuggestions:
    def _suggestions(self, gallery: Path) -> list[tuple[str, str]]:
        result = invoke_cli(
            ["gallery", "list-metadata-suggestions", "-g", str(gallery), "-o", "csv"],
        )
        assert result.exit_code == 0, result.output
        rows = csv.DictReader(io.StringIO(result.stdout))
        return [(Path(r["path"]).name, r["suggestion"]) for r in rows]

    def test_lists_what_is_unsaid(self, gallery: Path) -> None:
        make_gallery_album(gallery, "2024-07-01 - Walk", activities=["walk"])
        make_gallery_album(gallery, "2024-07-02 - Dinner")
        make_gallery_album(gallery, "2024-08-01--2024-08-07 - Bits", activities=["x"])
        make_gallery_album(gallery, "2024-08-10--2024-08-15 - Trip", activities=["x"])
        make_gallery_album(gallery, "2024-09 - Some day", activities=["x"])

        assert self._suggestions(gallery) == [
            ("2024-07-02 - Dinner", "no-activities"),
            ("2024-08-01--2024-08-07 - Bits", "long-without-kind"),
        ]

    def test_a_hike_that_a_gps_track_tells_of_is_said(self, gallery: Path) -> None:
        _, track = make_gps_track(gallery)
        album, _ = make_gallery_album(gallery, "2024-07-14 - Lake")
        write_file(
            activities_path(album),
            f"recorded: [{{gps-track: {format_gps_track_external_id(track.id)}}}]\n",
        )

        assert self._suggestions(gallery) == []

    def test_saying_the_kind_ends_it(self, gallery: Path) -> None:
        album, _ = make_gallery_album(
            gallery,
            "2024-08-01--2024-08-07 - Bits",
            activities=["x"],
        )
        _metadata("set", album, "--kind", "event")

        assert self._suggestions(gallery) == []


def test_the_check_reports_a_kind_it_cannot_read(gallery: Path, album: Path) -> None:
    write_file(curated_metadata_path(album), "kind: random\n")

    result = invoke_cli(["gallery", "check", "-g", str(gallery)])

    assert result.exit_code == 1
    assert "Curated metadata:" in result.output
