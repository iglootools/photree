"""
The field tables of docs/config-reference.md, from the config models.

Reads the dataclasses in ``photree/config/protocol.py``: each field's TOML key,
type, default, and the description in its ``metadata``. The prose around the
tables stays hand-written, in the document.

Hand-rolled rather than a library: the config models are plain dataclasses,
and the Pydantic doc generators are MkDocs or Sphinx plugins with no ``--check``
mode to run as a lint.
"""

import dataclasses
import typing
from enum import StrEnum
from pathlib import Path
from types import NoneType, UnionType
from typing import TYPE_CHECKING

from photree.common.kebab import kebab
from photree.config.protocol import ExporterProfile, ImporterConfig, toml_key

if TYPE_CHECKING:
    # Annotations only: _typeshed exists for type checkers, not at runtime.
    from _typeshed import DataclassInstance

# Marker name -> the dataclass whose fields are that TOML table's keys.
_TABLES: dict[str, type[DataclassInstance]] = {
    "CONFIGREF:IMPORTER": ImporterConfig,
    "CONFIGREF:EXPORTER_PROFILE": ExporterProfile,
}


class UnnamedTypeError(TypeError):
    """A config field has a type that the reference has no name for."""

    def __init__(self, annotation: object) -> None:
        """Build the error from the field's annotation."""
        super().__init__(f"no reference type name for {annotation!r}")
        self.annotation = annotation


def _non_optional(annotation: object) -> object:
    """Return *annotation* without its ``| None``."""
    members = typing.get_args(annotation) if isinstance(annotation, UnionType) else ()
    match [m for m in members if m is not NoneType]:
        case [inner]:
            return inner
        case _:
            return annotation


def _is_enum(annotation: object) -> typing.TypeIs[type[StrEnum]]:
    return isinstance(annotation, type) and issubclass(annotation, StrEnum)


_TYPE_NAMES: dict[object, str] = {Path: "string (path)", str: "string"}


def _format_type(annotation: object, *, required: bool) -> str:
    base = "string" if _is_enum(annotation) else _TYPE_NAMES.get(annotation)
    if base is None:
        # The loader reads only strings today; a new value type needs a name here
        # rather than a guess.
        raise UnnamedTypeError(annotation)
    else:
        return f"{base}, **required**" if required else base


def _format_default(field: dataclasses.Field[object]) -> str:
    shown = field.metadata.get("shown_default")
    match field.default:
        case _ if shown is not None:
            return f"`{shown}`"
        case dataclasses.MISSING:
            return "—"
        case StrEnum() as value:
            return f"`{kebab(value)}`"
        case None:
            return "—"
        case value:
            return f"`{value}`"


def _format_description(field: dataclasses.Field[object], annotation: object) -> str:
    description = str(field.metadata["description"])
    allowed = (
        [" Allowed values: " + ", ".join(f"`{kebab(e)}`" for e in annotation) + "."]
        if _is_enum(annotation)
        else []
    )
    return "".join([description, *allowed])


def generate_table(config_cls: type[DataclassInstance]) -> str:
    """
    Return the Markdown table of *config_cls*'s TOML keys.

    Raises UnnamedTypeError for a field whose type has no name in _TYPE_NAMES.
    """
    hints = typing.get_type_hints(config_cls)

    def row(field: dataclasses.Field[object]) -> str:
        annotation = _non_optional(hints[field.name])
        required = field.default is dataclasses.MISSING
        return (
            f"| `{toml_key(field.name)}`"
            f" | {_format_type(annotation, required=required)}"
            f" | {_format_default(field)}"
            f" | {_format_description(field, annotation)} |"
        )

    return "\n".join(
        [
            "| Key | Type | Default | Description |",
            "|---|---|---|---|",
            *(row(f) for f in dataclasses.fields(config_cls)),
        ],
    )


def render_sections() -> dict[str, str]:
    """
    Return the Markdown of each field table, by the name in its markers.

    Raises UnnamedTypeError as generate_table does.
    """
    return {name: generate_table(config_cls) for name, config_cls in _TABLES.items()}
