from pathlib import Path

import pytest
from typer.testing import Result

from photree.collection.id import generate_collection_id
from photree.collection.init import init_collection
from photree.collection.store.metadata import (
    load_collection_metadata,
    save_collection_metadata,
)
from photree.collection.store.protocol import CollectionMetadata, EraPeriod
from photree.foundation.ids import CollectionId
from photree.foundation.metadata_io import InvalidMetadataError
from tests.fakes import invoke_cli

_EVENTS = "collections/events"


class TestCollectionInit:
    def test_refuses_a_name_breaking_the_convention(self, tmp_path: Path) -> None:
        col = tmp_path / "2024-13 - Foo [secret]"
        col.mkdir(parents=True)

        result = invoke_cli(["collection", "init", "-d", str(col)])

        assert result.exit_code == 1, result.output
        assert "Collection name breaks the naming convention" in result.output
        assert 'tag "secret" is not allowed' in result.output
        assert load_collection_metadata(col) is None

    @pytest.mark.parametrize("parent", [".", "collections", "collections/2024"])
    def test_refuses_a_collection_outside_the_kinds_directories(
        self,
        tmp_path: Path,
        parent: str,
    ) -> None:
        col = tmp_path / parent / "Best"
        col.mkdir(parents=True)

        result = invoke_cli(["collection", "init", "-d", str(col)])

        assert result.exit_code == 1, result.output
        assert "is in no directory of a collection kind" in result.output
        assert (
            "collections/events/, collections/eras/, collections/themes/ or "
            in result.output
        )
        assert load_collection_metadata(col) is None

    def test_refuses_a_theme_in_no_category(self, tmp_path: Path) -> None:
        theme = tmp_path / "collections" / "themes" / "Family"
        theme.mkdir(parents=True)

        result = invoke_cli(["collection", "init", "-d", str(theme)])

        assert result.exit_code == 1, result.output
        assert "is in no directory of a theme category" in result.output
        assert load_collection_metadata(theme) is None

    def test_a_theme_goes_in_a_folder_but_not_in_a_theme(self, tmp_path: Path) -> None:
        theme = tmp_path / "collections/themes/People/Work/Colleagues"
        (theme / "Oslo").mkdir(parents=True)

        init = ("collection", "init", "--activity", "colleagues", "-d")
        assert invoke_cli([*init, str(theme)]).exit_code == 0
        result = invoke_cli([*init, str(theme / "Oslo")])

        assert result.exit_code == 1, result.output
        assert "is inside the theme Colleagues" in result.output
        assert load_collection_metadata(theme / "Oslo") is None

    def test_a_theme_needs_a_filter(self, tmp_path: Path) -> None:
        theme = tmp_path / "collections/themes/People/Colleagues"
        theme.mkdir(parents=True)

        result = invoke_cli(["collection", "init", "-d", str(theme)])

        assert result.exit_code == 2, result.output
        assert "a theme needs something to look for" in result.output
        assert load_collection_metadata(theme) is None

    def test_creates_collection_yaml(self, tmp_path: Path) -> None:
        col = tmp_path / _EVENTS / "my-event"
        col.mkdir(parents=True)
        result = invoke_cli(["collection", "init", "-d", str(col)])
        assert result.exit_code == 0
        assert "Created" in result.output
        assert "Collection ID:" in result.output
        assert load_collection_metadata(col) is not None

    def test_dry_run_writes_nothing(self, tmp_path: Path) -> None:
        col = tmp_path / _EVENTS / "my-event"
        col.mkdir(parents=True)

        result = invoke_cli(["collection", "init", "-d", str(col), "--dry-run"])

        assert result.exit_code == 0, result.output
        assert result.output.startswith("[dry-run] Would create")
        assert "Collection ID:" not in result.output
        assert load_collection_metadata(col) is None

    def test_fails_if_already_initialized(self, tmp_path: Path) -> None:
        col = tmp_path / _EVENTS / "my-event"
        col.mkdir(parents=True)
        save_collection_metadata(
            col,
            CollectionMetadata(
                id=generate_collection_id(),
            ),
        )
        result = invoke_cli(["collection", "init", "-d", str(col)])
        assert result.exit_code == 1
        assert "already initialized" in result.output

    def test_does_not_overwrite_existing_id(self, tmp_path: Path) -> None:
        col = tmp_path / _EVENTS / "my-event"
        col.mkdir(parents=True)
        original_id = generate_collection_id()
        save_collection_metadata(
            col,
            CollectionMetadata(
                id=original_id,
            ),
        )
        invoke_cli(["collection", "init", "-d", str(col)])
        metadata = load_collection_metadata(col)
        assert metadata is not None
        assert metadata.id == original_id

    def test_accepts_collection_dir_option(self, tmp_path: Path) -> None:
        col = tmp_path / _EVENTS / "my-event"
        col.mkdir(parents=True)
        result = invoke_cli(["collection", "init", "--collection-dir", str(col)])
        assert result.exit_code == 0, result.output
        assert load_collection_metadata(col) is not None

    def test_refuses_corrupt_metadata(self, tmp_path: Path) -> None:
        # Regression: a corrupt collection.yaml was treated as absent, so init
        # overwrote it with a fresh ID and orphaned every reference.
        col = tmp_path / _EVENTS / "my-event"
        yaml_path = col / ".photree" / "collection.yaml"
        yaml_path.parent.mkdir(parents=True)
        yaml_path.write_text("- truncated\n", encoding="utf-8")

        result = invoke_cli(["collection", "init", "-c", str(col)])

        # The error propagates to the entry point (photree.cli.main), which
        # renders it; invoke_cli runs the bare app, so it surfaces here.
        assert isinstance(result.exception, InvalidMetadataError)
        assert result.exception.path == yaml_path
        assert yaml_path.read_text(encoding="utf-8") == "- truncated\n"


class TestInitEra:
    def _init(self, collection_dir: Path, *options: str) -> Result:
        collection_dir.mkdir(parents=True)
        return invoke_cli(["collection", "init", "-c", str(collection_dir), *options])

    def test_saves_the_thread_and_periods(self, tmp_path: Path) -> None:
        era = tmp_path / "collections" / "eras" / "Lisbon"

        result = self._init(
            era,
            *("--thread", "place"),
            *("--period", "2019--2020 - First flat", "--period", "2024-07--"),
        )

        assert result.exit_code == 0, result.output
        metadata = load_collection_metadata(era)
        assert metadata is not None
        assert metadata.thread == "place"
        assert metadata.periods == [
            EraPeriod(dates="2019--2020", title="First flat"),
            EraPeriod(dates="2024-07--"),
        ]

    @pytest.mark.parametrize(
        ("kind", "options", "said"),
        [
            ("eras", (), "an era needs --thread and at least one --period"),
            ("eras", ("--thread", "place"), "an era needs --thread"),
            (
                "eras",
                ("--thread", "place", "--period", "soon"),
                "invalid period 'soon'",
            ),
            (
                "events",
                ("--thread", "place", "--period", "2024"),
                "are for eras, which are in collections/eras/",
            ),
            (
                "eras",
                ("--thread", "ocupation", "--period", "2024"),
                "'ocupation' is not one of",
            ),
        ],
    )
    def test_settings_that_do_not_fit_are_a_usage_error(
        self,
        tmp_path: Path,
        kind: str,
        options: tuple[str, ...],
        said: str,
    ) -> None:
        collection = tmp_path / "collections" / kind / "Lisbon"

        result = self._init(collection, *options)

        assert result.exit_code == 2
        assert said in result.output
        assert load_collection_metadata(collection) is None


class TestInitCollection:
    def test_uses_injected_id(self, tmp_path: Path) -> None:
        col = tmp_path / "collections" / "selections" / "Best"
        col.mkdir(parents=True)

        metadata = init_collection(col, new_id=lambda: CollectionId("fixed-id"))

        assert metadata.id == "fixed-id"
        assert load_collection_metadata(col) == metadata
