"""
Callbacks that report the end of one unit of work, as values.

A callback receives what happened (the item's name, whether it succeeded, the
record of how it ended), never a sentence: the CLI words it.
"""

from collections.abc import Callable
from typing import Protocol


class FileEnd(Protocol):
    """Called when the work on one file ends, saying whether it succeeded."""

    def __call__(  # noqa: DC02 -- a Protocol member, called through FileEnd
        self,
        name: str,
        /,
        *,
        success: bool,
    ) -> None:
        """Report that the work on file *name* ended, with its *success*."""
        ...


type ItemEnd[R] = Callable[[str, R], None]
"""
Called with an item's name when the work on it ends, and the record of how it ended.

*R* is that record: the item's error, its outcome or its check's findings.
"""
