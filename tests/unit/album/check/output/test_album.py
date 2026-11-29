from photree.album.check import AlbumCheckFailureKind, AlbumCheckWarningKind
from photree.album.check.leftovers import AlbumLeftoversCheck
from photree.album.check.output.album import (
    format_check_label,
    format_check_labels,
    format_leftovers_check,
)


class TestFormatCheckLabel:
    def test_every_kind_has_its_own_label(self) -> None:
        kinds = [*AlbumCheckFailureKind, *AlbumCheckWarningKind]

        labels = format_check_labels(kinds)

        assert len(set(labels)) == len(kinds)
        assert all(labels)

    def test_label_is_prose_not_the_token(self) -> None:
        assert format_check_label(AlbumCheckFailureKind.MISSING_DIRS) == "missing dirs"
        assert (
            format_check_label(AlbumCheckWarningKind.EXIF_DATE_MISMATCH)
            == "exif date mismatch"
        )


class TestFormatLeftoversCheck:
    def test_no_leftovers_is_one_line(self) -> None:
        assert (
            format_leftovers_check(AlbumLeftoversCheck(), album_dir="a")
            == "[green]✓[/green] no leftovers of interrupted runs"
        )

    def test_incomplete_dirs_name_the_refresh_that_rebuilds_them(self) -> None:
        check = AlbumLeftoversCheck(incomplete_dirs=("main-img", "main-jpg"))

        assert format_leftovers_check(check, album_dir="2024/Trip").splitlines() == [
            "[red]✗[/red] incomplete directories: main-img, main-jpg",
            (
                "    an interrupted refresh left them partly rebuilt, and "
                "'album fix --rm-upstream' refuses them until rebuilt"
            ),
            (
                "    Run 'photree album refresh --album-dir \"2024/Trip\"' "
                "to rebuild them."
            ),
        ]
