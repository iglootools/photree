"""``--normalize-names``, and the gallery's own naming rules, across the commands."""

import csv
from pathlib import Path
from unicodedata import normalize

import pytest

from photree.collection.store.protocol import (
    CollectionLifecycle,
    CollectionMembers,
    CollectionStrategy,
)
from photree.foundation.gallery_metadata import (
    GalleryMetadata,
    load_gallery_metadata,
    save_gallery_metadata,
)
from tests.fakes import invoke_cli
from tests.testkit import (
    make_album,
    make_gallery,
    make_gallery_album,
    make_gallery_collection,
    mark_album,
    tree_snapshot,
)


def _names(directory: Path) -> list[str]:
    return sorted(p.name for p in directory.iterdir())


def _gallery_with_rules(parent: Path) -> Path:
    gallery = make_gallery(parent)
    save_gallery_metadata(
        gallery,
        GalleryMetadata(
            faces_enabled=False,
            name_replacements={"National Park": "NP"},
            location_replacements={"Alberta": "AB"},
        ),
    )
    return gallery


class TestGalleryFixNormalizeNames:
    def test_albums_and_their_implicit_collection_are_renamed_together(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = _gallery_with_rules(tmp_path)
        _, first = make_gallery_album(gallery, "2024-06-15 - Banff -> Jasper - Hike")
        _, second = make_gallery_album(
            gallery,
            "2024-06-16 - Banff -> Jasper - Lake @ Jasper National Park, Alberta",
        )
        make_gallery_collection(
            gallery,
            "2024-06-15--2024-06-16 - Banff -> Jasper",
            members=CollectionMembers.SMART,
            lifecycle=CollectionLifecycle.IMPLICIT,
            strategy=CollectionStrategy.ALBUM_SERIES,
            albums=[first, second],
        )

        result = invoke_cli(["gallery", "fix", "--normalize-names", "-g", str(gallery)])

        assert result.exit_code == 0, result.output
        assert "Normalized 3 name(s)." in result.output
        assert "no changes" in result.output
        assert _names(gallery / "albums" / "2024") == [
            "2024-06-15 - Banff → Jasper - Hike",
            "2024-06-16 - Banff → Jasper - Lake @ Jasper NP, AB",
        ]
        assert _names(gallery / "collections" / "2024") == [
            "2024-06-15--2024-06-16 - Banff → Jasper",
        ]

    def test_dry_run_renames_nothing(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        make_gallery_album(gallery, "2024-06-15 - Banff -> Jasper")
        before = tree_snapshot(gallery)

        result = invoke_cli(
            ["gallery", "fix", "--normalize-names", "-n", "-g", str(gallery)],
        )

        assert result.exit_code == 0, result.output
        assert "→ 2024-06-15 - Banff → Jasper" in result.output
        assert tree_snapshot(gallery) == before

    def test_two_names_normalized_to_one_rename_nothing(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)
        make_gallery_album(gallery, "2024 - Banff -> Jasper")
        make_gallery_album(gallery, "2024 - Banff → Jasper")

        result = invoke_cli(["gallery", "fix", "--normalize-names", "-g", str(gallery)])

        assert result.exit_code == 1, result.output
        assert "Nothing was renamed." in result.output
        assert _names(gallery / "albums" / "2024") == [
            "2024 - Banff -> Jasper",
            "2024 - Banff → Jasper",
        ]

    def test_name_too_long_once_normalized_renames_nothing(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = make_gallery(tmp_path)
        name = f"2024 - A->{'b' * 245}"
        make_gallery_album(gallery, name)

        result = invoke_cli(["gallery", "fix", "--normalize-names", "-g", str(gallery)])

        assert result.exit_code == 1, result.output
        assert "Nothing was renamed." in result.output
        assert _names(gallery / "albums" / "2024") == [name]

    def test_not_combined_with_another_fix(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)

        result = invoke_cli(
            ["gallery", "fix", "--normalize-names", "--id", "-g", str(gallery)],
        )

        assert result.exit_code == 2
        assert "mutually exclusive" in result.output


class TestAlbumsFixNormalizeNames:
    def test_album_outside_a_gallery_is_renamed(self, tmp_path: Path) -> None:
        album, _ = make_album(tmp_path, "2024-06-15 - Banff -> Jasper")

        result = invoke_cli(
            ["albums", "fix", "--normalize-names", "--album-dir", str(album)],
        )

        assert result.exit_code == 0, result.output
        assert _names(tmp_path) == ["2024-06-15 - Banff → Jasper"]


class TestChecks:
    def test_refresh_refuses_a_name_the_gallery_rules_change(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = _gallery_with_rules(tmp_path)
        # An empty source: a refresh converts nothing in it.
        album = gallery / "albums" / "2024" / "2024-06-15 - Hike @ Banff National Park"
        (album / "std-main" / "orig-img").mkdir(parents=True)
        (album / "main-jpg").mkdir()
        mark_album(album)

        result = invoke_cli(["gallery", "refresh", "-g", str(gallery)])

        assert result.exit_code == 1, result.output
        assert 'expected "2024-06-15 - Hike @ Banff NP"' in result.output
        assert "gallery fix --normalize-names" in result.output

    def test_gallery_check_names_the_fix_and_the_suggestions(
        self,
        tmp_path: Path,
    ) -> None:
        gallery = _gallery_with_rules(tmp_path)
        make_gallery_album(gallery, "2024-06-15 - Banff -> Jasper")
        make_gallery_album(gallery, "2024-06-16 - Skating in Canmore @ Canmore")

        result = invoke_cli(["gallery", "check", "-g", str(gallery)])

        assert result.exit_code == 1, result.output
        assert "1 name(s) not normalized." in result.output
        assert "1 name suggestion(s)." in result.output


class TestGalleryImport:
    @pytest.mark.parametrize("command", ["import", "import-all"])
    def test_name_not_normalized_is_refused(
        self,
        tmp_path: Path,
        command: str,
    ) -> None:
        gallery = _gallery_with_rules(tmp_path)
        source, _ = make_album(tmp_path / "in", "2024-06-15 - Banff National Park")

        result = invoke_cli(
            ["gallery", command, "--album-dir", str(source), "-g", str(gallery)],
        )

        assert result.exit_code == 1, result.output
        assert 'expected "2024-06-15 - Banff NP"' in result.output
        assert "--normalize-names" in result.output
        assert not (gallery / "albums").exists()

    @pytest.mark.parametrize("command", ["import", "import-all"])
    def test_normalize_names_imports_under_the_normalized_name(
        self,
        tmp_path: Path,
        command: str,
    ) -> None:
        gallery = _gallery_with_rules(tmp_path)
        source, _ = make_album(tmp_path / "in", "2024-06-15 - Banff National Park")

        result = invoke_cli(
            [
                "gallery",
                command,
                "--normalize-names",
                "--album-dir",
                str(source),
                "-g",
                str(gallery),
            ],
        )

        assert "→ 2024-06-15 - Banff NP" in result.output
        assert _names(gallery / "albums" / "2024") == ["2024-06-15 - Banff NP"]
        assert source.is_dir()

    def test_accents_are_composed_without_asking(self, tmp_path: Path) -> None:
        gallery = _gallery_with_rules(tmp_path)
        source, _ = make_album(tmp_path / "in", normalize("NFD", "2024-06-15 - Été"))

        result = invoke_cli(
            ["gallery", "import", "--album-dir", str(source), "-g", str(gallery)],
        )

        assert "Names normalized" not in result.output
        assert _names(gallery / "albums" / "2024") == ["2024-06-15 - Été"]


class TestNameSuggestions:
    def test_csv_is_applied_by_rename_from_csv(self, tmp_path: Path) -> None:
        gallery = _gallery_with_rules(tmp_path)
        make_gallery_album(gallery, "2024-06-15 - Cold dip")
        make_gallery_album(gallery, "2024-06-16 - Cold dip")
        make_gallery_album(gallery, "2024-06-17 - Cold Dip")
        csv_file = tmp_path / "names.csv"

        listed = invoke_cli(
            [
                "gallery",
                "list-name-suggestions",
                "-g",
                str(gallery),
                "--output",
                "csv",
                "--file",
                str(csv_file),
            ],
        )
        renamed = invoke_cli(
            ["gallery", "rename-from-csv", str(csv_file), "-g", str(gallery)],
        )

        assert listed.exit_code == 0, listed.output
        with csv_file.open(encoding="utf-8", newline="") as f:
            assert [row["reasons"] for row in csv.DictReader(f)] == ["spelling"]
        assert renamed.exit_code == 0, renamed.output
        assert _names(gallery / "albums" / "2024") == [
            "2024-06-15 - Cold dip",
            "2024-06-16 - Cold dip",
            "2024-06-17 - Cold dip",
        ]

    def test_gallery_without_any_says_so(self, tmp_path: Path) -> None:
        gallery = make_gallery(tmp_path)

        result = invoke_cli(["gallery", "list-name-suggestions", "-g", str(gallery)])

        assert result.exit_code == 0, result.output
        assert "No name suggestions." in result.output


class TestMetadataSetReplacements:
    def _set(self, gallery: Path, *args: str) -> tuple[int, str]:
        result = invoke_cli(["gallery", "metadata", "set", "-g", str(gallery), *args])
        return result.exit_code, result.output

    def _load(self, gallery: Path) -> GalleryMetadata:
        return load_gallery_metadata(gallery / ".photree" / "gallery.yaml")

    def test_replacements_join_those_the_gallery_has(self, tmp_path: Path) -> None:
        gallery = _gallery_with_rules(tmp_path)

        exit_code, output = self._set(
            gallery,
            "--name-replacement",
            "Provincial Park=PP",
            "--location-replacement",
            "Ontario=ON",
        )

        assert exit_code == 0, output
        assert self._load(gallery).name_replacements == {
            "National Park": "NP",
            "Provincial Park": "PP",
        }
        assert self._load(gallery).location_replacements == {
            "Alberta": "AB",
            "Ontario": "ON",
        }

    def test_empty_replacement_removes_it(self, tmp_path: Path) -> None:
        gallery = _gallery_with_rules(tmp_path)

        exit_code, output = self._set(gallery, "--name-replacement", "National Park=")

        assert exit_code == 0, output
        assert self._load(gallery).name_replacements == {}

    @pytest.mark.parametrize("value", ["National Park", "=NP", "NP=N@P"])
    def test_unusable_replacement_changes_nothing(
        self,
        tmp_path: Path,
        value: str,
    ) -> None:
        gallery = _gallery_with_rules(tmp_path)
        before = self._load(gallery)

        exit_code, output = self._set(gallery, "--name-replacement", value)

        assert exit_code == 2, output
        assert self._load(gallery) == before
