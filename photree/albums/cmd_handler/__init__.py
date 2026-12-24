"""
Command handlers for batch album operations.

Each module contains a single handler function + its result dataclass.
These functions orchestrate domain operations, accept ``on_*`` callbacks
for progress notification, and return structured results.

No module in this package imports ``typer``, ``rich``, ``clihelpers`` or an
output module: the callbacks receive records, which the CLI words.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from photree.common.journal import item_done, undone_on_failure
from photree.common.progress import ItemEnd


@dataclass(frozen=True)
class BatchFailure:
    """
    One album that failed, and why.

    The reason is the point: a batch that reports only *which* albums failed
    forces the user to re-run each one individually to learn anything, which
    is the slowest possible way to deliver information the batch already had.
    *error* is the exception the album's step raised, with its kind and
    fields; the CLI words it.
    """

    album_dir: Path
    error: Exception


@dataclass(frozen=True)
class StepOutcome[T]:
    """Result of one album step: a value on success, a failure otherwise."""

    album_dir: Path
    name: str
    value: T | None
    failure: BatchFailure | None


type OnStart = Callable[[str], None] | None
type OnEnd = ItemEnd[Exception | None] | None
"""Called with an album's name once its step ends: the error it raised, or ``None``."""


def run_album_step[T](
    album_dir: Path,
    step: Callable[[], T],
    *,
    name: str,
    on_start: OnStart = None,
    on_end: OnEnd = None,
) -> StepOutcome[T]:
    """
    Run *step* for one album, reporting progress and capturing any failure.

    Every exception becomes a :class:`BatchFailure` carrying it: one bad
    album must never abort the batch nor be counted as a success. Calls
    ``on_start(name)`` before the step and ``on_end(name, error)`` after it,
    *error* being ``None`` on success. What a failed step changed is undone.
    """
    if on_start:
        on_start(name)
    try:
        with undone_on_failure():
            value = step()
    except Exception as exc:
        failure = BatchFailure(album_dir, exc)
    else:
        item_done(str(album_dir))
        if on_end:
            on_end(name, None)
        return StepOutcome(album_dir, name, value, None)
    if on_end:
        on_end(name, failure.error)
    return StepOutcome(album_dir, name, None, failure)


def failures_of[T](outcomes: Iterable[StepOutcome[T]]) -> tuple[BatchFailure, ...]:
    """Return the failures among *outcomes*, in order."""
    return tuple(o.failure for o in outcomes if o.failure is not None)
