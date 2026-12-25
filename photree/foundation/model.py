"""The base model for photree's YAML metadata files."""

from enum import StrEnum

from pydantic import (
    BaseModel,
    ConfigDict,
    GetCoreSchemaHandler,
)
from pydantic_core import PydanticCustomError, core_schema

from photree.common.kebab import UnknownKebabError, from_kebab, kebab


def _to_kebab(name: str) -> str:
    return name.replace("_", "-")


class KebabValue:
    """
    Annotates an enum field that is saved in kebab-case.

    Only the kebab-case form is read: a member's own value would otherwise be a
    second spelling of it.
    """

    def __get_pydantic_core_schema__(
        self,
        source: type[StrEnum],
        handler: GetCoreSchemaHandler,
    ) -> core_schema.CoreSchema:
        """Validate and serialize *source*, the annotated enum."""

        def parse(value: object) -> StrEnum:
            if isinstance(value, source):
                return value
            try:
                return from_kebab(source, str(value))
            except UnknownKebabError as error:
                *others, last = map(repr, error.choices)
                expected = f"{', '.join(others)} or {last}"
                template = "Input should be {expected}"
                kind = "enum"
                raise PydanticCustomError(
                    kind,
                    template,
                    {"expected": expected},
                ) from error

        return core_schema.no_info_plain_validator_function(
            parse,
            serialization=core_schema.plain_serializer_function_ser_schema(
                kebab,
                when_used="json",
            ),
        )


class PhotreeModel(BaseModel):
    """Base for photree's YAML metadata models: frozen, kebab-case keys."""

    model_config = ConfigDict(
        alias_generator=_to_kebab,
        populate_by_name=True,
        frozen=True,
    )
