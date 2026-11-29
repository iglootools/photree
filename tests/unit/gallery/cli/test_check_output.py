from pathlib import Path

from photree.collection.store.hidden_names import StrandedCollectionMove
from photree.gallery.cli.check_output import format_gallery_leftovers
from photree.gallery.leftovers import GalleryLeftovers

_CWD = Path("/gallery")


class TestFormatGalleryLeftovers:
    def test_no_leftovers_print_nothing(self) -> None:
        assert format_gallery_leftovers(GalleryLeftovers(), _CWD, gallery_flag="") == ""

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
