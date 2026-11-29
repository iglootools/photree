from pathlib import Path

import pytest

from photree.collection.store.hidden_names import StrandedCollectionMove
from photree.gallery.cli.check_output import format_gallery_leftovers
from photree.gallery.leftovers import GalleryLeftovers

_CWD = Path("/gallery")


class TestFormatGalleryLeftovers:
    def test_no_leftovers_print_nothing(self) -> None:
        assert (
            format_gallery_leftovers(
                GalleryLeftovers(),
                _CWD,
                gallery_flag="",
                fatal_warnings=False,
            )
            == ""
        )

    def test_stranded_collection_move_names_the_rename_and_the_refresh(self) -> None:
        leftovers = GalleryLeftovers(
            stranded_collection_moves=(
                StrandedCollectionMove(
                    _CWD / ".photree" / "staging" / "moving" / "x" / "2024-07 - Summer",
                    _CWD / "collections" / "2024" / "2024-07 - Summer",
                ),
            ),
        )

        assert format_gallery_leftovers(
            leftovers,
            _CWD,
            gallery_flag=' --gallery-dir "gallery"',
            fatal_warnings=False,
        ).splitlines() == [
            (
                "[red]✗[/red] .photree/staging/moving/x/2024-07 - Summer: an "
                "interrupted 'gallery refresh' left this collection in the "
                "staging area, hidden from the gallery"
            ),
            (
                "    Rename it back to collections/2024/2024-07 - Summer, then run "
                "'photree gallery refresh --gallery-dir \"gallery\"'."
            ),
        ]

    @pytest.mark.parametrize(
        ("fatal_warnings", "icon"),
        [(False, "[dark_orange]✓[/dark_orange]"), (True, "[red]✗[/red]")],
    )
    def test_interrupted_import_is_a_warning_unless_warnings_are_fatal(
        self,
        *,
        fatal_warnings: bool,
        icon: str,
    ) -> None:
        leftovers = GalleryLeftovers(
            interrupted_imports=(
                _CWD / ".photree" / "staging" / "import" / "2024-07-14 - Trip",
            ),
        )

        assert format_gallery_leftovers(
            leftovers,
            _CWD,
            gallery_flag="",
            fatal_warnings=fatal_warnings,
        ).splitlines() == [
            (
                f"{icon} .photree/staging/import/2024-07-14 - Trip: a partial "
                "album copy an interrupted 'gallery import' left"
            ),
            "    Delete it, or leave it: the next import of this album deletes it.",
        ]

    def test_temp_file_is_safe_to_delete(self) -> None:
        leftovers = GalleryLeftovers(
            temp_files=(_CWD / ".photree" / ".gallery.yaml.tmp",),
        )

        assert format_gallery_leftovers(
            leftovers,
            _CWD,
            gallery_flag="",
            fatal_warnings=False,
        ).splitlines() == [
            (
                "[dark_orange]✓[/dark_orange] .photree/.gallery.yaml.tmp: "
                "a temporary file an interrupted write left"
            ),
            "    Delete it: photree never reads it, and the next write replaces it.",
        ]
