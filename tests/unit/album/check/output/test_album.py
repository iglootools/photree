from dataclasses import replace

import pytest

from photree.album.check import AlbumCheckFailureKind, AlbumCheckWarningKind
from photree.album.check.leftovers import AlbumLeftoversCheck
from photree.album.check.output.album import (
    format_check_label,
    format_check_labels,
    format_fatal_warnings,
    format_leftovers_check,
)
from photree.album.check.testkit import PREFLIGHT_OK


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

    def test_unfinished_import_names_both_ways_out(self) -> None:
        check = AlbumLeftoversCheck(partial_import=("ios-main", "std-nelu"))

        text = format_leftovers_check(check, album_dir="2024/Trip")

        assert text.startswith("[red]✗[/red] unfinished import: ios-main, std-nelu")
        assert 'photree album import --album-dir "2024/Trip"' in text
        assert 'photree album refresh --album-dir "2024/Trip"' in text

    @pytest.mark.parametrize(
        ("fatal_leftovers", "icon"),
        [(False, "[dark_orange]⚠[/dark_orange]"), (True, "[red]✗[/red]")],
    )
    def test_interrupted_import_is_a_warning_unless_leftovers_are_fatal(
        self,
        *,
        fatal_leftovers: bool,
        icon: str,
    ) -> None:
        check = AlbumLeftoversCheck(interrupted_import=".photree/import-in-progress")

        assert format_leftovers_check(
            check,
            album_dir="a",
            fatal_leftovers=fatal_leftovers,
        ).splitlines() == [
            f"{icon} interrupted import: .photree/import-in-progress/",
            "    copies an album import killed while copying left",
            "    Delete it, or leave it: the next import of this album deletes it.",
        ]

    def test_temp_files_are_safe_to_delete(self) -> None:
        check = AlbumLeftoversCheck(
            temp_files=(
                ".photree/.album.yaml.tmp",
                ".photree/.to-import-ios-main.csv.tmp",
            ),
        )

        assert format_leftovers_check(check, album_dir="a").splitlines() == [
            (
                "[dark_orange]⚠[/dark_orange] temporary files: "
                ".photree/.album.yaml.tmp, .photree/.to-import-ios-main.csv.tmp"
            ),
            "    left by interrupted writes",
            (
                "    Delete them: photree never reads them, and the next write of "
                "each file replaces it."
            ),
        ]


class TestFormatFatalWarnings:
    def test_fatal_leftovers_are_listed(self) -> None:
        result = replace(
            PREFLIGHT_OK,
            leftovers_check=AlbumLeftoversCheck(
                interrupted_import=".photree/import-in-progress",
            ),
        )

        assert format_fatal_warnings(result).splitlines() == [
            "Failed due to fatal warning flags:",
            "  [red]✗[/red] leftovers: .photree/import-in-progress/",
        ]
