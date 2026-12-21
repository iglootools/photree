"""
Typer callbacks for path parameters: expand ``~``, then check and resolve.

A shell expands ``~`` only at the start of a word, so ``--gallery-dir=~/g``
(zsh leaves ``~`` after ``=`` alone) or a quoted ``"~/g"`` reaches photree as
typed. Typer checks ``exists`` and applies ``resolve_path`` to the value as
typed, before any callback sees it, and would resolve that to ``<cwd>/~/g``.
A path parameter therefore passes ``exists`` and ``resolve`` to these
callbacks instead. It keeps ``file_okay``/``dir_okay`` on the Typer
declaration, which names the metavar and the shell completion from them, and
repeats them to the callback, which checks the expanded path again: Typer
keeps them on no public attribute a callback could read.
"""

from collections.abc import Callable
from pathlib import Path

import typer


def _kind(*, file_okay: bool, dir_okay: bool) -> str:
    """Name what the parameter expects, as Typer's own path checks word it."""
    match file_okay, dir_okay:
        case True, False:
            return "File"
        case False, True:
            return "Directory"
        case _:
            return "Path"


def check_user_path(
    value: Path,
    *,
    exists: bool = False,
    file_okay: bool = True,
    dir_okay: bool = True,
    resolve: bool = True,
) -> Path:
    """
    Return *value* with ``~`` expanded, checked, and resolved when *resolve*.

    Raises :class:`typer.BadParameter` (exit 2) when *exists* and the path is
    missing, or when it is a file and not *file_okay*, or a directory and not
    *dir_okay*.
    """
    path = value.expanduser()
    problem = next(
        (
            message
            for failed, message in (
                (exists and not path.exists(), "does not exist"),
                (not file_okay and path.is_file(), "is a file"),
                (not dir_okay and path.is_dir(), "is a directory"),
            )
            if failed
        ),
        None,
    )
    if problem is not None:
        kind = _kind(file_okay=file_okay, dir_okay=dir_okay)
        message = f"{kind} '{path}' {problem}."
        raise typer.BadParameter(message)
    else:
        return path.resolve() if resolve else path


def expand_user_path(
    *,
    exists: bool = False,
    file_okay: bool = True,
    dir_okay: bool = True,
    resolve: bool = True,
) -> Callable[[Path | None], Path | None]:
    """
    Return a callback that expands ``~`` in a path option, checks it and resolves it.

    *exists* requires the path to exist, and *resolve* makes it absolute, as
    Typer's ``exists`` and ``resolve_path`` would. *file_okay* and *dir_okay*
    repeat the declaration's, and are checked on the expanded path. A failed
    check raises :class:`typer.BadParameter`, which exits 2.
    """

    def callback(value: Path | None) -> Path | None:
        return (
            None
            if value is None
            else check_user_path(
                value,
                exists=exists,
                file_okay=file_okay,
                dir_okay=dir_okay,
                resolve=resolve,
            )
        )

    return callback


def expand_user_paths(
    *,
    exists: bool = False,
    file_okay: bool = True,
    dir_okay: bool = True,
    resolve: bool = True,
) -> Callable[[list[Path] | None], list[Path] | None]:
    """Return the :func:`expand_user_path` callback for a repeatable option."""

    def callback(values: list[Path] | None) -> list[Path] | None:
        return (
            None
            if values is None
            else [
                check_user_path(
                    v,
                    exists=exists,
                    file_okay=file_okay,
                    dir_okay=dir_okay,
                    resolve=resolve,
                )
                for v in values
            ]
        )

    return callback
