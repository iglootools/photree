"""The `iglootools-photree` command."""

from pathlib import Path

import typer
from iglootools.api import CHECK_OPTION, load_settings, regenerate_sections, warn

from iglootools_photree import configdocs, testmatrix

app = typer.Typer(
    help="Development commands specific to photree.",
    no_args_is_help=True,
)
docs_app = typer.Typer(help="Generate documentation.", no_args_is_help=True)
app.add_typer(docs_app, name="docs")

_ROOT = Path(__file__).resolve().parents[3]


@docs_app.command("config-reference")
def generate_config_reference(
    *,
    check: CHECK_OPTION = False,
) -> None:
    """Regenerate the field tables of docs/config-reference.md."""
    try:
        sections = configdocs.render_sections()
    except configdocs.UnnamedTypeError as error:
        warn(
            f"No reference type name for the config annotation {error.annotation!r}:"
            " add one to _TYPE_NAMES in iglootools_photree/configdocs.py.",
        )
        raise typer.Exit(1) from error
    regenerate_sections(
        _ROOT / "docs/config-reference.md",
        sections,
        name="config reference",
        command="iglootools-photree docs config-reference",
        check=check,
    )


@docs_app.command("test-matrix")
def generate_test_matrix(
    *,
    check: CHECK_OPTION = False,
) -> None:
    """Regenerate the matrix of tests and test runtimes in docs/test-runtimes.md."""
    try:
        matrix = testmatrix.format_matrix(
            testmatrix.collect_tests(_ROOT),
            load_settings(_ROOT).suites or (),
        )
    except testmatrix.CollectionError as error:
        warn(f"Could not collect the tests: {error}")
        raise typer.Exit(1) from None
    regenerate_sections(
        _ROOT / "docs/test-runtimes.md",
        {"TEST MATRIX": matrix},
        name="test matrix",
        command="iglootools-photree docs test-matrix",
        check=check,
    )
