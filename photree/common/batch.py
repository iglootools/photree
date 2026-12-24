"""Running one action over many items."""

from collections.abc import Callable, Sequence


def run_until_failure[T](
    action: Callable[[T], None],
    items: Sequence[T],
) -> tuple[int, OSError | None]:
    """
    Run *action* on each item in order, stopping at the first :class:`OSError`.

    Returns how many items were done and the error that stopped the run, so
    ``items[:done]`` are the items done. Any other exception is a bug, and
    propagates.
    """
    for done, item in enumerate(items):
        try:
            action(item)
        except OSError as exc:
            return done, exc
    return len(items), None
