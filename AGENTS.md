# AGENTS.md

photree is a CLI that imports, organizes, verifies and exports iOS photo albums
as plain directories, keeping originals, edits and sidecars without a
proprietary database. Python, uv, Typer; mise installs the tools.

## Commands

- `uv run --no-sync iglootools repo checks preflight --quick`: every lint and
  the fast tests, before each commit.
- `uv run --no-sync iglootools repo checks preflight`: every lint and test CI
  runs, before review and after a change it might break.
- `uv run --no-sync iglootools repo checks fmt` after editing any file.
- `mise deps install` in a new clone or worktree, before any of them.
- `uv run --no-sync iglootools --help` lists the shared commands for the jobs
  every iglootools project has, such as merging a pull request once green or
  adopting a release of common;
  [iglootools-usage.md](https://github.com/iglootools/common/blob/main/guidelines/iglootools-usage.md)
  says what each does.
- Run a tool of the project's environment with `uv run --no-sync <tool>`, and
  one mise installs with `mise exec -- <tool>`, never bare.
- `uv run --no-sync iglootools repo checks gen` regenerates every generated file
  and section: the CLI reference, the config field tables, the Module Overview,
  the task reference, the tables of contents and the iglootools tasks in
  mise.toml.

## Guidelines

The shared iglootools guidelines govern every change. Claude Code loads them
through the `iglootools` plugin. Other agents: read `coding/general.md`,
`coding/python.md` and `coding/git.md` before any change, and the guideline
whose trigger matches the files you are changing, using
[iglootools/common's index](https://github.com/iglootools/common/blob/main/guidelines/README.md).
Read [docs/guidelines/README.md](docs/guidelines/README.md) before any change
too: it says which of this project's guidelines files, holding its exceptions
and its own rules, govern the change.

## Where things are

[CONTRIBUTING.md](CONTRIBUTING.md) indexes every document, from setup to the
domain and the architecture. Read a document when the task reaches it, not up
front.
