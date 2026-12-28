"""Parallel task execution on a :class:`~concurrent.futures.ThreadPoolExecutor`."""

import os
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass

from photree.common.progress import FileEnd


@dataclass(frozen=True)
class ParallelResult[K: str, T]:
    """Outcome of a single task within a parallel batch."""

    key: K
    success: bool
    value: T | None = None
    # The exception itself, not its message: callers can inspect its type and
    # attributes (e.g. a SipsError's path/stderr) instead of parsing prose.
    exception: Exception | None = None


def run_parallel[K: str, T](
    tasks: Sequence[tuple[K, Callable[[], T]]],
    *,
    max_workers: int | None = None,
    on_start: Callable[[str], None] | None = None,
    on_end: FileEnd | None = None,
    cpu_count: Callable[[], int | None] = os.cpu_count,
) -> list[ParallelResult[K, T]]:
    """
    Run *tasks* in parallel via :class:`ThreadPoolExecutor`.

    Each task is a ``(key, callable)`` pair. The callable's return value
    is captured in :attr:`ParallelResult.value` on success.

    *max_workers* defaults to *cpu_count* (the machine's): commands pass their
    runtime's instead. Callbacks
    *on_start*/*on_end* are called from worker threads — callers must
    ensure thread-safety (Rich progress bars are thread-safe).
    """
    if not tasks:
        return []

    workers = max_workers or cpu_count() or 4
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [
            pool.submit(_run_task, key, fn, on_start, on_end) for key, fn in tasks
        ]
        return [future.result() for future in as_completed(futures)]


def _run_task[K: str, T](
    key: K,
    fn: Callable[[], T],
    on_start: Callable[[str], None] | None,
    on_end: FileEnd | None,
) -> ParallelResult[K, T]:
    if on_start:
        on_start(key)
    try:
        value = fn()
        if on_end:
            on_end(key, success=True)
        return ParallelResult(key=key, success=True, value=value)
    except Exception as exc:
        if on_end:
            on_end(key, success=False)
        return ParallelResult(key=key, success=False, exception=exc)
