"""The `iglootools-photree` command."""

from pathlib import Path
from typing import Annotated

import typer
from iglootools.api import regenerate_sections, warn

from iglootools_photree import configdocs

app = typer.Typer(
    help="Development commands specific to photree.",
    no_args_is_help=True,
)
docs_app = typer.Typer(help="Generate documentation.", no_args_is_help=True)
app.add_typer(docs_app, name="docs")

_ROOT = Path(__file__).resolve().parents[3]


@docs_app.callback()
def _docs() -> None:
    """Keep `config-reference` a subcommand, while it is the only one."""


@docs_app.command("config-reference")
def generate_config_reference(
    *,
    check: Annotated[
        bool,
        typer.Option("--check", help="Fail if the document is out of date."),
    ] = False,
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
        task="configdocs",
        check=check,
    )
