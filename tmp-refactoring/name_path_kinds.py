"""
Name file_okay and dir_okay in each expand_user_path(s) callback.

Copies them from the typer.Option or typer.Argument declaration the callback
belongs to, so the callback no longer reads them from Typer's parameter type,
which Typer 0.29 made private.

Usage: python tmp-refactoring/name_path_kinds.py photree
"""

import ast
import sys
from pathlib import Path

CALLBACKS = frozenset({"expand_user_path", "expand_user_paths"})
DECLARATIONS = frozenset({"Option", "Argument"})
KINDS = ("file_okay", "dir_okay")


def _name(node: ast.expr) -> str | None:
    match node:
        case ast.Name(id=name) | ast.Attribute(attr=name):
            return name
        case _:
            return None


def _callback(call: ast.Call) -> ast.Call | None:
    """Return the expand_user_path(s) call a declaration passes as callback."""
    callback = next((k.value for k in call.keywords if k.arg == "callback"), None)
    return (
        callback
        if isinstance(callback, ast.Call) and _name(callback.func) in CALLBACKS
        else None
    )


def _insertion(call: ast.Call, callback: ast.Call) -> tuple[int, int, str] | None:
    """Return (line, column, text) to insert before the callback's closing paren."""
    named = {k.arg for k in callback.keywords}
    kinds = [
        f"{k.arg}={ast.unparse(k.value)}"
        for k in call.keywords
        if k.arg in KINDS and k.arg not in named
    ]
    separator = ", " if callback.args or callback.keywords else ""
    return (
        (callback.end_lineno, callback.end_col_offset - 1, separator + ", ".join(kinds))
        if kinds
        and callback.end_lineno is not None
        and callback.end_col_offset is not None
        else None
    )


def _insertions(tree: ast.AST) -> list[tuple[int, int, str]]:
    calls = [
        (call, callback)
        for call in ast.walk(tree)
        if isinstance(call, ast.Call)
        and _name(call.func) in DECLARATIONS
        and (callback := _callback(call)) is not None
    ]
    return [
        insertion
        for call, callback in calls
        if (insertion := _insertion(call, callback)) is not None
    ]


def _insert(line: str, column: int, text: str) -> str:
    """Insert *text* at a column counted in UTF-8 bytes, as ast counts it."""
    raw = line.encode("utf-8")
    return (raw[:column] + text.encode("utf-8") + raw[column:]).decode("utf-8")


def rewrite(path: Path) -> None:
    """Rewrite one file in place; a file with no callback to change is left alone."""
    source = path.read_text(encoding="utf-8")
    by_line: dict[int, list[tuple[int, str]]] = {}
    for line, column, text in _insertions(ast.parse(source)):
        by_line.setdefault(line, []).append((column, text))
    lines = source.splitlines(keepends=True)
    rewritten = [
        _apply(text, sorted(by_line.get(number, []), reverse=True))
        for number, text in enumerate(lines, start=1)
    ]
    if rewritten != lines:
        path.write_text("".join(rewritten), encoding="utf-8")


def _apply(line: str, insertions: list[tuple[int, str]]) -> str:
    """Apply a line's insertions, rightmost first so the columns stay valid."""
    return _apply(_insert(line, *insertions[0]), insertions[1:]) if insertions else line


def main(roots: list[str]) -> None:
    """Rewrite every Python file under each root."""
    for path in sorted(p for root in roots for p in Path(root).rglob("*.py")):
        rewrite(path)


if __name__ == "__main__":
    main(sys.argv[1:])
