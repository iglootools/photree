"""``list-theme-suggestions``, and ``decline-suggestions`` that shortens it."""

import csv
from io import StringIO
from pathlib import Path

import pytest

from photree.album.id import format_album_external_id
from photree.collection.id import format_collection_external_id
from photree.collection.store.metadata import load_collection_metadata
from photree.collection.store.protocol import ThemeCategory
from tests.fakes import invoke_cli
from tests.testkit import make_event, make_gallery, make_gallery_album, make_theme


@pytest.fixture
def gallery(tmp_path: Path) -> Path:
    return make_gallery(tmp_path, faces_enabled=False)


def _list(gallery: Path, *flags: str) -> str:
    result = invoke_cli(
        ["gallery", "list-theme-suggestions", "-g", str(gallery), *flags],
    )
    assert result.exit_code == 0, result.output
    return result.output


def _decline(gallery: Path, theme: Path, *args: str) -> tuple[int, str]:
    result = invoke_cli(
        [
            *("collection", "decline-suggestions", "-c", str(theme)),
            *("-g", str(gallery), *args),
        ],
    )
    return result.exit_code, result.output


class TestListThemeSuggestions:
    def test_lists_albums_and_events_under_the_theme(self, gallery: Path) -> None:
        theme = make_theme(
            gallery,
            "Christmas",
            category=ThemeCategory.CELEBRATIONS,
            suggestion_words=["christmas", "xmas"],
        )
        metadata = load_collection_metadata(theme)
        assert metadata is not None
        _, dinner = make_gallery_album(gallery, "2024-12-24 - Christmas dinner")
        _, walk = make_gallery_album(gallery, "2023-12-26 - Walk")
        _, event = make_event(gallery, "2023-12-26 - Xmas", albums=[walk])

        assert (
            f"{format_collection_external_id(metadata.id)}  "
            "collections/themes/Celebrations/Christmas\n"
            f"  {format_collection_external_id(event)}  2023-12-26 - Xmas\n"
            f"  {format_album_external_id(dinner)}  2024-12-24 - Christmas dinner\n"
        ) in _list(gallery)

    def test_theme_without_words_has_none(self, gallery: Path) -> None:
        make_theme(gallery, "Hiking", activities=["hiking"])
        make_gallery_album(gallery, "2024-07-14 - Hiking")

        assert _list(gallery) == "No theme suggestions.\n"

    def test_csv_names_the_member_and_the_theme(self, gallery: Path) -> None:
        make_theme(
            gallery,
            "Christmas",
            category=ThemeCategory.CELEBRATIONS,
            suggestion_words=["christmas"],
        )
        _, album_id = make_gallery_album(gallery, "2024-12-24 - Christmas dinner")

        [row] = csv.DictReader(StringIO(_list(gallery, "--output", "csv")))

        assert row["id"] == format_album_external_id(album_id)
        assert row["path"] == "albums/2024/2024-12-24 - Christmas dinner"
        assert row["theme_path"] == "collections/themes/Celebrations/Christmas"
        assert row["theme_id"].startswith("collection_")


class TestDeclineSuggestions:
    def test_declined_by_name_or_id_are_not_suggested_again(
        self,
        gallery: Path,
    ) -> None:
        theme = make_theme(gallery, "Christmas", suggestion_words=["christmas"])
        _, farm = make_gallery_album(gallery, "2024-12-02 - Christmas tree farm")
        _, walk = make_gallery_album(gallery, "2023-07-02 - Walk")
        make_event(gallery, "2023-07-02 - Christmas in July", albums=[walk])
        make_gallery_album(gallery, "2024-12-24 - Christmas dinner")

        code, output = _decline(
            gallery,
            theme,
            format_album_external_id(farm),
            "2023-07-02 - Christmas in July",
        )

        assert code == 0, output
        assert "Declined 2 suggestion(s)" in output
        left = _list(gallery)
        assert "dinner" in left
        assert "farm" not in left
        assert "July" not in left

    def test_dry_run_writes_nothing(self, gallery: Path) -> None:
        theme = make_theme(gallery, "Christmas", suggestion_words=["christmas"])
        make_gallery_album(gallery, "2024-12-02 - Christmas tree farm")
        before = load_collection_metadata(theme)

        code, output = _decline(
            gallery,
            theme,
            "2024-12-02 - Christmas tree farm",
            "-n",
        )

        assert code == 0, output
        assert "Would decline 1 suggestion(s)" in output
        assert load_collection_metadata(theme) == before

    def test_unknown_name_declines_nothing(self, gallery: Path) -> None:
        theme = make_theme(gallery, "Christmas", suggestion_words=["christmas"])
        make_gallery_album(gallery, "2024-12-02 - Christmas tree farm")
        before = load_collection_metadata(theme)

        code, output = _decline(
            gallery,
            theme,
            "2024-12-02 - Christmas tree farm",
            "2024-12-03 - Nowhere",
        )

        assert code == 1
        assert "[2024-12-03 - Nowhere] not found in gallery" in output
        assert load_collection_metadata(theme) == before

    def test_refused_for_an_event(self, gallery: Path) -> None:
        event, _ = make_event(gallery, "2024-12 - Christmas")

        code, output = _decline(gallery, event, "2024-12-02 - Christmas tree farm")

        assert code == 1
        assert "is not a theme" in output
