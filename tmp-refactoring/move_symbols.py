"""
Move top-level definitions from one module to another, and every import of them.

Run from the repository root:
``move_symbols.py <old module> <new module> <name>...``. The new module is created
when missing. Each gets the imports of the old one: ruff then removes the unused.
"""

import ast
import re
import subprocess
import sys
from pathlib import Path


def _path_of(module: str) -> Path:
    path = Path(module.replace(".", "/"))
    return path / "__init__.py" if path.is_dir() else path.with_suffix(".py")


def _names_of(node: ast.stmt) -> set[str]:
    match node:
        case ast.FunctionDef(name=name) | ast.ClassDef(name=name):
            return {name}
        case ast.Assign(targets=targets):
            return {t.id for t in targets if isinstance(t, ast.Name)}
        case ast.AnnAssign(target=ast.Name(id=name)):
            return {name}
        case ast.TypeAlias(name=ast.Name(id=name)):
            return {name}
        case _:
            return set()


def _is_text(node: ast.stmt) -> bool:
    return isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)


def _span(body: list[ast.stmt], index: int, lines: list[str]) -> tuple[int, int]:
    """Return the lines of a definition, with its comments and its doc string."""
    node = body[index]
    decorators = getattr(node, "decorator_list", [])
    start = min([node.lineno, *(d.lineno for d in decorators)]) - 1
    while lines[start - 1].startswith("#"):
        start -= 1
    documented = (
        not isinstance(node, ast.FunctionDef | ast.ClassDef)
        and index + 1 < len(body)
        and _is_text(body[index + 1])
    )
    end = (body[index + 1] if documented else node).end_lineno
    return start, end or start


def _import_of(module: str, aliases: list[ast.alias]) -> str:
    names = ", ".join(
        f"{a.name} as {a.asname}" if a.asname else a.name for a in aliases
    )
    return f"from {module} import ({names})\n"


def _rewrite_imports(text: str, old: str, new: str | None, names: set[str]) -> str:
    """Return *text* importing *names* from *new*, or nowhere, rather than *old*."""
    lines = text.splitlines(keepends=True)
    found = [
        node
        for node in ast.walk(ast.parse(text))
        if isinstance(node, ast.ImportFrom)
        and node.module == old
        and any(a.name in names for a in node.names)
    ]
    for node in sorted(found, key=lambda n: n.lineno, reverse=True):
        indent = " " * node.col_offset
        kept = [a for a in node.names if a.name not in names]
        moved = [a for a in node.names if a.name in names]
        lines[node.lineno - 1 : node.end_lineno] = [
            *([indent + _import_of(old, kept)] if kept else []),
            *([indent + _import_of(new, moved)] if new else []),
        ]
    if new is None:
        return "".join(lines)
    return re.sub(
        rf"{re.escape(old)}\.({'|'.join(sorted(names))})\b",
        rf"{new}.\1",
        "".join(lines),
    )


def _move(old: str, new: str, names: set[str]) -> None:
    source, target = _path_of(old), _path_of(new)
    text = source.read_text(encoding="utf-8")
    lines, body = text.splitlines(keepends=True), ast.parse(text).body
    spans = [
        _span(body, i, lines) for i, node in enumerate(body) if _names_of(node) & names
    ]
    defined = set().union(*(_names_of(node) for node in body))
    if missing := names - defined:
        msg = f"{old} does not define {sorted(missing)}"
        raise SystemExit(msg)
    moved = ["\n\n" + "".join(lines[start:end]) for start, end in spans]
    imports = [
        "".join(lines[n.lineno - 1 : n.end_lineno])
        for n in body
        if isinstance(n, ast.Import | ast.ImportFrom)
        and getattr(n, "module", None) != new
    ]
    for start, end in reversed(spans):
        del lines[start:end]
    at = next(n.lineno for n in body if isinstance(n, ast.Import | ast.ImportFrom)) - 1
    lines.insert(at, f"from {new} import {', '.join(sorted(names))}\n")
    source.write_text("".join(lines), encoding="utf-8")
    existing = target.read_text(encoding="utf-8") if target.exists() else '"""New."""\n'
    existing = _rewrite_imports(existing, old, None, names)
    there = existing.splitlines(keepends=True)
    parsed = ast.parse(existing).body
    first = parsed[0].end_lineno
    last = max(
        n.end_lineno or 0
        for n in parsed
        if n is parsed[0] or isinstance(n, ast.Import | ast.ImportFrom)
    )
    target.write_text(
        "".join(
            [*there[:first], "\n", *imports, *there[first:last], *moved, *there[last:]],
        ),
        encoding="utf-8",
    )


def main() -> None:
    """Move the definitions named on the command line."""
    old, new, *names = sys.argv[1:]
    _move(old, new, set(names))
    files = subprocess.run(
        ["git", "ls-files", "photree/*.py", "tests/*.py", "tools/*.py"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    for name in files:
        path = Path(name)
        if path == _path_of(new):
            continue
        before = path.read_text(encoding="utf-8")
        after = _rewrite_imports(before, old, new, set(names))
        if after != before:
            path.write_text(after, encoding="utf-8")


if __name__ == "__main__":
    main()
