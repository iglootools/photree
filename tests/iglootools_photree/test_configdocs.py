"""Tests for the field tables of docs/config-reference.md."""

from dataclasses import dataclass, field
from enum import StrEnum, auto
from pathlib import Path

import pytest
from iglootools_photree.configdocs import UnnamedTypeError, generate_table


class _Layout(StrEnum):
    FLAT = auto()
    BY_MONTH = auto()


@dataclass(frozen=True)
class _Documented:
    share_dir: Path = field(metadata={"description": "Where to export."})
    layout: _Layout = field(
        default=_Layout.BY_MONTH,
        metadata={"description": "How to arrange."},
    )
    label: str | None = field(default=None, metadata={"description": "A name."})
    source: Path = field(
        default=Path("/home/me/Pictures"),
        metadata={"description": "Where from.", "shown_default": "~/Pictures"},
    )


@dataclass(frozen=True)
class _Unnamed:
    count: int = field(default=1, metadata={"description": "How many."})


class TestGenerateTable:
    def test_documents_each_field_under_its_toml_key(self) -> None:
        assert generate_table(_Documented).splitlines() == [
            "| Key | Type | Default | Description |",
            "|---|---|---|---|",
            "| `share-dir` | string (path), **required** | — | Where to export. |",
            (
                "| `layout` | string | `by-month` | How to arrange."
                " Allowed values: `flat`, `by-month`. |"
            ),
            "| `label` | string | — | A name. |",
            "| `source` | string (path) | `~/Pictures` | Where from. |",
        ]

    def test_refuses_a_type_without_a_name(self) -> None:
        with pytest.raises(UnnamedTypeError) as raised:
            generate_table(_Unnamed)
        assert raised.value.annotation is int
