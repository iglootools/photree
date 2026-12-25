"""Tests for photree.common.kebab, and for each place that reads or writes with it."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from photree.clihelpers.choices import kebab_choice
from photree.collection.store.protocol import (
    CollectionLifecycle,
    CollectionMembers,
    CollectionMetadata,
    CollectionStrategy,
)
from photree.common.kebab import UnknownKebabError, from_kebab, kebab
from photree.foundation.share_layout import AlbumShareLayout
from tests.fakes import invoke_cli

_METADATA = CollectionMetadata(
    id="x",
    members=CollectionMembers.SMART,
    lifecycle=CollectionLifecycle.EXPLICIT,
    strategy=CollectionStrategy.DATE_RANGE,
)


def test_every_member_reads_back_from_its_kebab_form() -> None:
    assert kebab(CollectionStrategy.ALBUM_SERIES) == "album-series"
    assert all(
        from_kebab(CollectionStrategy, kebab(member)) is member
        for member in CollectionStrategy
    )


def test_the_snake_case_form_is_not_a_second_spelling() -> None:
    with pytest.raises(UnknownKebabError) as raised:
        from_kebab(AlbumShareLayout, "browsable_jpg")
    assert raised.value.choices == ("browsable-jpg", "browsable", "all", "archive")


class TestSavedMetadata:
    def test_strategy_is_saved_in_kebab_case_and_read_back(self) -> None:
        saved = _METADATA.model_dump(by_alias=True, mode="json")
        assert saved["strategy"] == "date-range"
        assert CollectionMetadata.model_validate(saved) == _METADATA

    @pytest.mark.parametrize("strategy", ["date_range", "nope", 3])
    def test_another_strategy_is_refused(self, strategy: object) -> None:
        saved = _METADATA.model_dump(by_alias=True, mode="json")
        with pytest.raises(ValidationError) as raised:
            CollectionMetadata.model_validate({**saved, "strategy": strategy})
        [error] = raised.value.errors()
        assert error["type"] == "enum"
        assert "'date-range'" in error["msg"]


class TestOption:
    def test_help_and_completion_offer_kebab_case(self) -> None:
        choice = kebab_choice(AlbumShareLayout)
        assert choice["metavar"] == "<browsable-jpg|browsable|all|archive>"
        assert choice["autocompletion"]("browsable-") == ["browsable-jpg"]

    def test_the_snake_case_form_is_a_usage_error(self, tmp_path: Path) -> None:
        given = ["collection", "init", "-c", str(tmp_path), "--strategy", "date_range"]
        result = invoke_cli(given)
        assert result.exit_code == 2
        assert "'date_range'" in result.output
