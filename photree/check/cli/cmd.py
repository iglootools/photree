"""The ``photree check system`` command."""

import typer

from photree.check.cli.app import app
from photree.clihelpers.console import console
from photree.clihelpers.runtime import runtime_of
from photree.clihelpers.sysdeps import refresh_deps, require_system_deps
from photree.common.output.formatting import CHECK


@app.command("system")
def check_system_cmd(ctx: typer.Context) -> None:
    """Check that all system prerequisites are met."""
    # Same probe and output as the per-command gate, minus the header and the
    # "Run 'photree check system'" hint: this command is that diagnostic.
    # What is checked follows the image engine of this machine.
    runtime = runtime_of(ctx)
    engine = runtime.image_engine
    formats = ", ".join(sorted(engine.formats))
    console.print(f"{CHECK} image engine: {engine.identity} (converts {formats})")
    require_system_deps(
        refresh_deps(engine),
        header=None,
        abort_message=None,
        which=runtime.which,
    )
