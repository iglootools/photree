from pathlib import Path

from photree.album.id import format_album_external_id, generate_album_id
from photree.album.store.hidden_names import StrandedAlbum, StrandedAlbumKind
from photree.albums.output import format_duplicate_ids_report, format_stranded_album

_CWD = Path("/gallery")


class TestFormatDuplicateIdsReport:
    def test_suggests_new_ids_only_for_the_copies(self) -> None:
        # Regression: the report suggested an unscoped 'fix --new-id', which
        # re-IDs every album it scans, orphaning collection and face references.
        shared_a = generate_album_id()
        shared_b = generate_album_id()
        report = format_duplicate_ids_report(
            {
                shared_a: (_CWD / "2024 - A", _CWD / "2024 - A copy"),
                shared_b: (_CWD / "2025 - B", _CWD / "B1", _CWD / "B2"),
            },
            _CWD,
        )

        assert format_album_external_id(shared_a) in report
        assert (
            '\'photree albums fix --new-id --album-dir "2024 - A copy" '
            '--album-dir "B1" --album-dir "B2"\''
        ) in report


class TestFormatStrandedAlbum:
    def test_stale_reimport_copy_is_to_be_deleted(self) -> None:
        stranded = StrandedAlbum(
            StrandedAlbumKind.STALE_REIMPORT_COPY,
            _CWD / ".photree" / "staging" / "replaced" / "2024 - A",
            _CWD / "2024" / "2024 - B",
        )

        assert format_stranded_album(stranded, _CWD) == (
            ".photree/staging/replaced/2024 - A: a stale copy an interrupted "
            "reimport left of 2024/2024 - B\nDelete it."
        )

    def test_album_in_the_rename_staging_area_is_to_be_renamed_back(self) -> None:
        stranded = StrandedAlbum(
            StrandedAlbumKind.INTERRUPTED_RENAME,
            _CWD / ".photree" / "staging" / "renaming" / "0" / "2024 - A",
            _CWD / "albums" / "2024" / "2024 - A",
        )

        problem, fix = format_stranded_album(stranded, _CWD).split("\n")
        assert problem.startswith(
            ".photree/staging/renaming/0/2024 - A: an interrupted",
        )
        assert fix == "Rename it back to albums/2024/2024 - A."
