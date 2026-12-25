"""Option values taken from an enum, which the user types in kebab-case."""

from collections.abc import Callable
from enum import StrEnum
from typing import TypedDict

from photree.common.kebab import from_kebab, kebab


class KebabChoice[E: StrEnum](TypedDict):
    """The ``typer.Option`` parameters that offer an enum's members in kebab-case."""

    parser: Callable[[str], E]  # noqa: DC06 -- unpacked into typer.Option
    metavar: str  # noqa: DC06 -- unpacked into typer.Option
    autocompletion: Callable[[str], list[str]]  # noqa: DC06 -- unpacked into typer.Option


def kebab_choice[E: StrEnum](enum_cls: type[E]) -> KebabChoice[E]:
    """
    Return the parameters for an option whose values are *enum_cls*'s members.

    Typer offers an enum's values as they are, so an enum with a value of several
    words would be typed in snake_case. An option whose default is such a value also
    needs ``show_default=False``, since Typer shows the default's value too.
    """
    names = [kebab(member) for member in enum_cls]

    def parse(value: str) -> E:
        # Typer also passes the default, which is a member already.
        return value if isinstance(value, enum_cls) else from_kebab(enum_cls, value)

    def complete(incomplete: str) -> list[str]:
        return [name for name in names if name.startswith(incomplete)]

    return KebabChoice(
        parser=parse,
        metavar=f"<{'|'.join(names)}>",
        autocompletion=complete,
    )
