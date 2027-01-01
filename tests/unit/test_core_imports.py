"""
Importing core code loads neither Rich nor Typer.

The CLI layer is ``photree.cli``, ``photree.clihelpers``, each package's
``cli`` sub-app and ``photree.album.batch.batchcli``; presentation lives in the
``output`` modules, which only that layer imports. The import-linter contracts
exempt the CLI layer as a whole, so they cannot see a core module reaching it
through an edge they ignore; this asserts the outcome instead.

Every core module of a package is imported, in a fresh interpreter per
package, since the test process itself has long since imported everything.
"""

import importlib
import json
import pkgutil
import subprocess
import sys
from typing import cast

import pytest

import photree

PRESENTATION_MODULES = ["rich", "typer"]

# Everything else directly under photree is core.
NON_CORE_PACKAGES = {"cli", "clihelpers"}

# Subpackages and modules of a core package that are not core code.
NON_CORE_PARTS = {"cli", "batchcli", "output"}

CORE_PACKAGES = sorted(
    m.name
    for m in pkgutil.iter_modules(photree.__path__)
    if m.name not in NON_CORE_PACKAGES and not m.name.startswith("_")
)


def _core_modules(package: str) -> list[str]:
    root = importlib.import_module(f"photree.{package}")
    submodules = (
        m.name
        for m in pkgutil.walk_packages(
            getattr(root, "__path__", []),
            f"{root.__name__}.",
        )
    )
    return [
        root.__name__,
        *sorted(
            name for name in submodules if NON_CORE_PARTS.isdisjoint(name.split("."))
        ),
    ]


def _loaded_after_import(modules: list[str]) -> list[str]:
    code = (
        "import importlib, json, sys\n"
        f"for m in {modules!r}: importlib.import_module(m)\n"
        f"print(json.dumps([m for m in {PRESENTATION_MODULES!r}"
        " if m in sys.modules]))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=True,
    )
    return cast("list[str]", json.loads(result.stdout))


@pytest.mark.parametrize("package", CORE_PACKAGES)
def test_core_package_does_not_load_presentation(package: str) -> None:
    assert _loaded_after_import(_core_modules(package)) == []


def test_core_modules_are_discovered() -> None:
    assert {"album", "common", "gallery"} <= set(CORE_PACKAGES)
    assert "photree.album.batch.cmd_handler.check" in _core_modules("album")
    assert "photree.album.check.output.album" not in _core_modules("album")
    assert "photree.album.batch.batchcli.check" not in _core_modules("album")
    assert "photree.gallery.cli.app" not in _core_modules("gallery")
