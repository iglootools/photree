# Project-Specific Guidelines

The index of photree's own guidelines: where it departs from the shared
[iglootools guidelines](https://github.com/iglootools/common/blob/main/guidelines/README.md),
and the rules it adds. Read it before any change, to find which files govern
that change.

## Area conventions

Read in full every document whose row matches the change, before making it. A
change often matches several rows: a new command reaches `python.md` and
`cli.md`.

| Change | Conventions |
|-------|-------------|
| Any Python file, in `photree/`, `tests/` or `tools/` | [python.md](python.md) — deferred imports, the command's journal |
| `photree/cli/`, `photree/clihelpers/`, any `cli/` in a package, `photree/album/batch/batchcli/`, any `output.py` or `output/` — and adding a command, or rendering output or an error, anywhere | [cli.md](cli.md) — command hierarchy, options, output formats, rendering, progress, exit codes, system dependencies, CSV, batch architecture, validation levels |
| Any code that writes, moves or deletes files in a gallery, an album or a collection | [changing-files.md](changing-files.md) — the command log, the functions that change files, keeping reads working while a command writes |
| `photree/imageengine/` — and converting or reading an image anywhere | [image-engines.md](image-engines.md) — what an engine must respect, and every place that adding one reaches |
| `tests/` — and adding a parameter a test needs to control | [testing.md](testing.md) — suites, fakes, factories, patches |
| Introducing a new concept photree manages, such as collections or a future entity type | [adding-a-concept.md](adding-a-concept.md) — the checklist to run first |
