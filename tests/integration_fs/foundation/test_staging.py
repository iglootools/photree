from pathlib import Path

from photree.foundation.staging import (
    StagingKind,
    prune_staging_dir,
    staged_dirs,
    staged_nested_dirs,
    staging_dir,
)
from tests.testkit import write_file


class TestStagingDir:
    def test_kind_lives_under_the_root_photree_staging_dir(
        self,
        tmp_path: Path,
    ) -> None:
        assert staging_dir(tmp_path, StagingKind.REPLACED) == (
            tmp_path / ".photree" / "staging" / "replaced"
        )


class TestStagedDirs:
    def test_missing_staging_dir_holds_nothing(self, tmp_path: Path) -> None:
        assert staged_dirs(tmp_path, StagingKind.IMPORT) == ()

    def test_directories_are_listed_and_files_ignored(self, tmp_path: Path) -> None:
        directory = staging_dir(tmp_path, StagingKind.IMPORT)
        (directory / "2024-07-14 - Hiking").mkdir(parents=True)
        write_file(directory / "stray.txt")

        assert staged_dirs(tmp_path, StagingKind.IMPORT) == (
            directory / "2024-07-14 - Hiking",
        )

    def test_nested_dirs_skip_an_empty_key(self, tmp_path: Path) -> None:
        directory = staging_dir(tmp_path, StagingKind.RENAMING)
        (directory / "0" / "2024-07-14 - Hiking").mkdir(parents=True)
        (directory / "1").mkdir()

        assert staged_nested_dirs(tmp_path, StagingKind.RENAMING) == (
            directory / "0" / "2024-07-14 - Hiking",
        )


class TestPruneStagingDir:
    def test_empty_staging_dirs_are_removed_up_to_photree(self, tmp_path: Path) -> None:
        (staging_dir(tmp_path, StagingKind.RENAMING) / "0").mkdir(parents=True)

        prune_staging_dir(tmp_path, StagingKind.RENAMING)

        assert list(tmp_path.iterdir()) == []

    def test_photree_dir_holding_other_files_is_kept(self, tmp_path: Path) -> None:
        write_file(tmp_path / ".photree" / "gallery.yaml")
        staging_dir(tmp_path, StagingKind.MOVING).mkdir(parents=True)

        prune_staging_dir(tmp_path, StagingKind.MOVING)

        assert list((tmp_path / ".photree").iterdir()) == [
            tmp_path / ".photree" / "gallery.yaml",
        ]

    def test_leftover_is_kept(self, tmp_path: Path) -> None:
        leftover = staging_dir(tmp_path, StagingKind.MOVING) / "id" / "2024 - Trip"
        leftover.mkdir(parents=True)

        prune_staging_dir(tmp_path, StagingKind.MOVING)

        assert leftover.is_dir()
