"""
Move modules, packages and test directories, and every reference to them.

Run from the repository root, with one ``old=new`` per move: dotted modules, such
as ``photree.albums=photree.album.batch``, or paths, such as
``tests/unit/albums=tests/unit/album/batch``. The references it rewrites are the
dotted names and the paths from the root, in every tracked text file.
"""

import re
import subprocess
import sys
from pathlib import Path

SUFFIXES = {".py", ".md", ".toml", ".yml"}


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args],
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def _path_of(name: str) -> Path:
    """Return the file or directory of *name*, a path or a dotted module."""
    path = Path(name if "/" in name else name.replace(".", "/"))
    return path if path.is_dir() or "/" in name else path.with_suffix(".py")


def _move(old: str, new: str) -> None:
    source = _path_of(old)
    target = Path(new if "/" in new else new.replace(".", "/"))
    if source.suffix == ".py":
        target = target.with_suffix(".py")
    for name in _git("ls-files", str(source)).splitlines():
        file = Path(name)
        moved = target / file.relative_to(source) if file != source else target
        moved.parent.mkdir(parents=True, exist_ok=True)
        if moved.exists() and not file.read_text(encoding="utf-8").strip():
            _git("rm", "-q", name)
        elif moved.exists():
            msg = f"{moved} is there already"
            raise SystemExit(msg)
        else:
            _git("mv", name, str(moved))


def _rewrite(text: str, moves: dict[str, str]) -> str:
    """Return *text* with each reference to a moved module or path updated."""
    targets = dict(moves)
    for old, new in moves.items():
        if "/" not in old:
            targets[old.replace(".", "/")] = new.replace(".", "/")
            old_parent, _, old_leaf = old.rpartition(".")
            new_parent, _, new_leaf = new.rpartition(".")
            # "from package import module as name", alone on its line.
            text = re.sub(
                rf"^(\s*)from {re.escape(old_parent)} import {old_leaf}( as \w+)?$",
                rf"\1from {new_parent} import {new_leaf}\2",
                text,
                flags=re.MULTILINE,
            )
    names = "|".join(re.escape(o) for o in sorted(targets, key=len, reverse=True))
    return re.sub(rf"(?<![\w/.-])({names})(?!\w)", lambda m: targets[m[1]], text)


def main() -> None:
    """Make the moves given on the command line."""
    moves = dict(arg.split("=") for arg in sys.argv[1:])
    for old in sorted(moves, key=len, reverse=True):
        _move(old, moves[old])
    for name in _git("ls-files").splitlines():
        path = Path(name)
        if path.suffix not in SUFFIXES or path.parts[0] == "tmp-refactoring":
            continue
        before = path.read_text(encoding="utf-8")
        after = _rewrite(before, moves)
        if after != before:
            path.write_text(after, encoding="utf-8")


if __name__ == "__main__":
    main()
