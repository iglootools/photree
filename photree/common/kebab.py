"""
How an enum member is written outside the code: in kebab-case.

A member's value is its name in lower case, as ``auto()`` gives it. What a user types
or reads, and what photree saves, is kebab-case.
"""

from enum import StrEnum


class UnknownKebabError(ValueError):
    """A text is the kebab-case form of no member of an enum."""

    def __init__(self, value: str, choices: tuple[str, ...]) -> None:
        """Build the error from the text and the forms expected."""
        self.value = value
        self.choices = choices
        super().__init__(f"{value!r} is not one of {', '.join(map(repr, choices))}.")


def kebab(member: StrEnum) -> str:
    """Return *member*'s value in kebab-case."""
    return member.value.replace("_", "-")


def from_kebab[E: StrEnum](enum_cls: type[E], text: str) -> E:
    """Return the member of *enum_cls* that *text* names, or raise UnknownKebabError."""
    members = {kebab(member): member for member in enum_cls}
    if text not in members:
        raise UnknownKebabError(text, tuple(members))
    return members[text]
