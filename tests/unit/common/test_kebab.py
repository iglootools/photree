"""Tests for photree.common.kebab, and for each place that reads or writes with it."""

from pathlib import Path

import pytest

from photree.clihelpers.choices import kebab_choice
from photree.common.kebab import UnknownKebabError, from_kebab, kebab
from photree.foundation.share_layout import AlbumShareLayout
from tests.fakes import invoke_cli


def test_every_member_reads_back_from_its_kebab_form() -> None:
    assert kebab(AlbumShareLayout.BROWSABLE_JPG) == "browsable-jpg"
    assert all(
        from_kebab(AlbumShareLayout, kebab(member)) is member
        for member in AlbumShareLayout
    )


def test_the_snake_case_form_is_not_a_second_spelling() -> None:
    with pytest.raises(UnknownKebabError) as raised:
        from_kebab(AlbumShareLayout, "browsable_jpg")
    assert raised.value.choices == ("browsable-jpg", "browsable", "all", "archive")


class TestOption:
    def test_help_and_completion_offer_kebab_case(self) -> None:
        choice = kebab_choice(AlbumShareLayout)
        assert choice["metavar"] == "<browsable-jpg|browsable|all|archive>"
        assert choice["autocompletion"]("browsable-") == ["browsable-jpg"]

    def test_the_snake_case_form_is_a_usage_error(self, tmp_path: Path) -> None:
        given = ["album", "export", "-a", str(tmp_path), "--album-layout"]
        result = invoke_cli([*given, "browsable_jpg"])
        assert result.exit_code == 2
        assert "'browsable_jpg'" in result.output
