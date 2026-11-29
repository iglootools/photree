# Building and Testing

Run automated tests and checks with the mise tasks below; `mise tasks` lists
every task with its description. What each workflow runs, and the GitHub
settings the repository depends on, are in
[continuous-integration.md](continuous-integration.md).

Tasks come in families, as
[mise.md › Name tasks by family](https://github.com/iglootools/common/blob/main/guidelines/project-setup/mise.md#name-tasks-by-family)
describes: `fmt*`, `toc` and the reference generators rewrite files, `lint*`
fail without writing, and `lint` runs every one of them.

```bash
# mise tasks
mise run preflight          # every lint and every test (what CI runs)
mise run preflight-quick    # every lint and the unit tests
mise run lint               # every lint below

mise run test               # All tests (unit + integration)
mise run test-unit          # Unit tests
mise run test-integration-fs # Filesystem integration tests (full workflow)

mise run fmt                # ruff, dprint and rumdl format every file (fmt-ruff, fmt-dprint, fmt-rumdl)
mise run lint-fmt           # ruff format --check + dprint check (lint-fmt-ruff, lint-fmt-dprint)
mise run lint-ruff          # ruff check
mise run lint-shell         # shellcheck on the tracked shell scripts
mise run lint-github-actions # actionlint on the tracked GitHub Actions workflows
mise run lint-markdown      # rumdl check (also what rumdl fmt would change)
mise run lint-types         # pyright
mise run lint-boundaries    # import-linter (module boundary contracts in pyproject.toml — see architecture.md)
mise run lint-dead-code     # deadcode (unused functions, classes, constants; config in pyproject.toml)
mise run lint-renovate      # validate renovate.json with Renovate's validator, strictly
mise run lint-common-pins   # check that every pin on iglootools/common agrees
mise run lint-lock-uv       # check that uv.lock is consistent with pyproject.toml
mise run lint-lock-mise     # check that mise.lock is up to date with mise.toml
mise run renovate-dry-run   # list the updates Renovate would propose, writing nothing (needs gh auth)

mise run reference-doc      # regenerate every generated reference (clidocs + configdocs + depgraph)
mise run clidocs            # regenerate the CLI reference in docs/cli-reference.md
mise run lint-clidocs       # check that the CLI reference is up to date
mise run configdocs         # regenerate the config field tables in docs/config-reference.md
mise run lint-configdocs    # check that the config field tables are up to date
mise run depgraph           # regenerate the Module Overview in docs/architecture.md
mise run lint-depgraph      # check that the Module Overview is up to date
mise run depgraph-ascii     # print the module dependency graph as ASCII art
mise run depgraph-mermaid   # print the module dependency graph as mermaid
mise run toc                # add and regenerate the tables of contents in the Markdown files
mise run lint-toc           # check that every Markdown document has an up-to-date table of contents

mise run build              # build the sdist and wheel into an emptied dist/
mise run build-verify       # fail if the built wheel carries the 0.0.0 fallback version
mise run clean              # delete build artifacts and bytecode outside .venv

mise run install            # sync .venv with uv.lock (rarely needed by hand — see below)
mise run reinstall          # delete .venv and sync from scratch

mise run demo-record        # record the demo to demo/demo.cast
mise run demo-upload        # upload demo/demo.cast to asciinema.org
mise run demo               # demo-record, then demo-upload
mise run demo-upload-latest # upload the demo CI recorded (see releasing-and-publishing.md)

# ci-preflight, ci-build and ci-demo-record are what the workflows run.

# Running tools directly
uv run --no-sync pytest tests/ -v                         # all tests
uv run --no-sync ruff format .                            # formatting
uv run --no-sync ruff check .                             # linting
uv run --no-sync pyright                                  # type-checking, strict, tests included
uv run --no-sync lint-imports                             # module boundaries
uv run --no-sync pytest tests/integration_fs/cli/test_cli.py::TestVersionCommand::test_version_flag -v   # run a single test
```

`uv run --no-sync` is the prefix to use rather than a bare `pytest`/`ruff`, as
the mise tasks do. `uv run` resolves the environment from the project root, so
it is correct regardless of what is on `PATH` — a bare command in a shell that
has *another* project's `.venv` active silently runs that project's copy of the
tool. `--no-sync` leaves installing to the `[deps.uv]` provider below, so
running a tool never changes `.venv`; any `mise run` creates `.venv` first if it
is missing.

Dependencies install themselves: `[deps.uv]` in `mise.toml` runs `uv sync`
before any `mise run` whenever `uv.lock` or `pyproject.toml` has changed, or
`.venv` has gone missing. So `mise run install` is seldom needed explicitly, and
`mise run reinstall` is for the case that automatic check cannot see — a `.venv`
that is *dirty* rather than *stale*, e.g. after a manual `uv pip install`. Add
or remove dependencies with `uv add` / `uv remove`.

<!-- toc -->
**On this page**

- [Python version](#python-version)
<!-- tocstop -->

## Python version

photree runs on one Python version, everywhere: the `python` pin in `mise.toml`
is the local development version, the version CI tests (the `preflight` workflow
has no version matrix), and the only version `requires-python` in
`pyproject.toml` accepts. There is no older floor to stay compatible with, so
code may use any feature of that version; ruff's `target-version` and pyright's
`pythonVersion` are set to match.

The shared rule is for an application to
[target the latest stable Python](https://github.com/iglootools/common/blob/main/guidelines/project-setup/python-tooling.md#target-the-latest-stable-python-unless-others-install-the-package),
and to stay on the newest one a lagging dependency supports
([When a dependency lags](https://github.com/iglootools/common/blob/main/guidelines/project-setup/python-tooling.md#when-a-dependency-lags)).
**Documented exception:** photree is on 3.14 rather than 3.15 because
onnxruntime (pulled in by the face-detection stack) publishes no cp315 wheels,
so `uv lock` cannot resolve on 3.15. Move to 3.15 when it does — check
[onnxruntime's files on PyPI](https://pypi.org/project/onnxruntime/#files) for
`cp315` wheels. Moving means changing, together: `[tools] python` in `mise.toml`
(then `mise lock`), `requires-python`, ruff `target-version` and pyright
`pythonVersion` in `pyproject.toml` (then `uv lock`), and the `python`
`allowedVersions` rule in `renovate.json`, which holds Renovate back from
proposing 3.15 until then.
