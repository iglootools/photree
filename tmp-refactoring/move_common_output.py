"""
Move common's presentation modules into ``photree/common/output/``.

Run from the repository root: ``python tmp-refactoring/move_common_output.py``,
then ``git add -A``. Moves the modules and their tests, then rewrites every
reference to them in the code, the tests and the docs.
"""

# ruff: noqa: INP001 -- a one-off script, not part of a package

from functools import reduce
from pathlib import Path

MOVES = {
    "photree/common/formatting.py": "photree/common/output/formatting.py",
    "photree/common/fs_output.py": "photree/common/output/fs.py",
    "photree/common/sysdeps_output.py": "photree/common/output/sysdeps.py",
    "tests/unit/common/test_formatting.py": (
        "tests/unit/common/output/test_formatting.py"
    ),
}

RENAMES = {
    "photree.common.formatting": "photree.common.output.formatting",
    "photree.common.fs_output": "photree.common.output.fs",
    "photree.common.sysdeps_output": "photree.common.output.sysdeps",
    "common.formatting": "common.output.formatting",
    "common.fs_output": "common.output.fs",
    "common.sysdeps_output": "common.output.sysdeps",
    "common/formatting.py": "common/output/formatting.py",
    "common/fs_output.py": "common/output/fs.py",
    "common/sysdeps_output.py": "common/output/sysdeps.py",
}

PACKAGES = {
    "photree/common/output/__init__.py": (
        '"""Presentation every package shares: symbols, indentation, escaping."""\n'
    ),
    "tests/unit/common/output/__init__.py": "",
}


def _rewrite(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    # No old name occurs in a new one, so the order of the rewrites is free.
    new = reduce(lambda acc, old: acc.replace(old, RENAMES[old]), RENAMES, text)
    if new != text:
        path.write_text(new, encoding="utf-8")


def main() -> None:
    """Move the modules and their tests, then rewrite every reference."""
    for path, content in PACKAGES.items():
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(content, encoding="utf-8")
    for src, dst in MOVES.items():
        Path(src).rename(dst)
    for root in ("photree", "tests", "docs"):
        for path in Path(root).rglob("*"):
            if path.suffix in {".py", ".md"} and path.is_file():
                _rewrite(path)
    for path in Path().glob("*.md"):
        _rewrite(path)


if __name__ == "__main__":
    main()
