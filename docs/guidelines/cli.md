# CLI Conventions

How photree's command-line layer applies the shared
[cli.md](https://github.com/iglootools/common/blob/main/guidelines/coding/cli.md):
its command hierarchy, the helpers that implement the shared rules, and where
CLI code ends and the domain begins.
[README.md](README.md#area-conventions) lists the paths these
conventions govern; read this before changing any of them, or adding a command
anywhere.

<!-- toc -->
**On this page**

- [Commands](#commands)
  - [Scope each command by its group: album, albums or gallery](#scope-each-command-by-its-group-album-albums-or-gallery)
  - [Offer the standard operations under the same names at every scope](#offer-the-standard-operations-under-the-same-names-at-every-scope)
  - [Suggest the next command with `relative_path` paths](#suggest-the-next-command-with-relative_path-paths)
- [Options](#options)
  - [Declare options through `clihelpers`](#declare-options-through-clihelpers)
  - [Write listings through `clihelpers/sink.py`](#write-listings-through-clihelperssinkpy)
  - [Offer no JSON output yet](#offer-no-json-output-yet)
- [Output](#output)
  - [Print through photree's consoles and progress bars](#print-through-photrees-consoles-and-progress-bars)
  - [Render errors and output with photree's helpers](#render-errors-and-output-with-photrees-helpers)
- [Errors and Exit Codes](#errors-and-exit-codes)
  - [Map each failure to the shared exit codes, and print its fix](#map-each-failure-to-the-shared-exit-codes-and-print-its-fix)
  - [Declare system dependencies in `sysdeps`, and check them before any change](#declare-system-dependencies-in-sysdeps-and-check-them-before-any-change)
- [The CLI and the Domain](#the-cli-and-the-domain)
  - [Resolve the gallery in the CLI layer, and pass the value in](#resolve-the-gallery-in-the-cli-layer-and-pass-the-value-in)
  - [Split a batch operation into command, wrapper and handler](#split-a-batch-operation-into-command-wrapper-and-handler)
  - [Gate gallery-wide changes on the light check, and run the full check on request](#gate-gallery-wide-changes-on-the-light-check-and-run-the-full-check-on-request)
<!-- tocstop -->

## Commands

### Scope each command by its group: album, albums or gallery

Commands act at one of three scopes (see `docs/usage.md`):

| Scope | Pattern | Resolution | Example |
|-------|---------|------------|---------|
| **Single item** | `album <op>`, `collection <op>` | `--album-dir`/`--collection-dir` (default: `.`) | `album check` |
| **Batch** | `albums <op>`, `collections <op>` | `--dir` (scan) or `--album-dir`/`--collection-dir` (repeatable) | `albums check` |
| **Gallery** | `gallery <op>` | `--gallery-dir` or resolved from cwd via `.photree/gallery.yaml` | `gallery check` |

**Why:** the scope a command acts on is in its name, so a user moves from one
album to a batch to the whole gallery by changing the group, not by learning new
commands.

**Not checked:** judgement.

- Gallery commands are the recommended entry point. Batch commands don't
  require a gallery. Single-item commands operate on one directory.
- Nested sub-commands are `typer.Typer` sub-apps (`gallery metadata set`,
  `collection metadata set`).

### Offer the standard operations under the same names at every scope

photree's verbs, as
[cli.md › Give the same operation the same verb in every command group](https://github.com/iglootools/common/blob/main/guidelines/coding/cli.md#give-the-same-operation-the-same-verb-in-every-command-group)
asks:

| Operation | Purpose | Available at |
|-----------|---------|-------------|
| `init` | Create metadata | album, collection, gallery |
| `show` | Display metadata | album, collection, gallery |
| `check` | Validate integrity | album, albums, collection, collections, gallery |
| `refresh` | Update derived metadata | album, albums, gallery |
| `import` | Import content | album, albums, collection, collections, gallery |
| `fix` | Repair issues | album, albums, gallery |
| `list` / `list-*` | List items with optional CSV | albums, gallery |
| `stats` | Aggregated disk usage and content statistics | album, albums, gallery |
| `metadata set` | Update settings after init | collection, gallery |

**Why:** the reason is the shared rule's; this table is the vocabulary a new
entity type reuses.

**Not checked:** judgement.

### Suggest the next command with `relative_path` paths

A suggested command follows
[cli.md › Make the CLI navigable from its own output](https://github.com/iglootools/common/blob/main/guidelines/coding/cli.md#make-the-cli-navigable-from-its-own-output),
with its paths printed through `relative_path`:

```text
Albums with missing IDs found:
  2024-07-14 - Trip
Run 'photree gallery fix --id' to generate missing album IDs.
```

**Why:** `relative_path` shows a path relative to where the user stands, which
is what a copied command needs.

**Not checked:** judgement.

## Options

### Declare options through `clihelpers`

The shared option rules, as photree implements them:

- **Directory options**: `--album-dir -a`, `--collection-dir -c`,
  `--gallery-dir -g`, `--dir -d` (scan base).
- **Shared options** are the `<NAME>_OPTION` constants of
  `clihelpers/options.py` (`DRY_RUN_OPTION`, `CHECKSUM_OPTION`,
  `LINK_MODE_OPTION`), as
  [cli.md › Declare an option several commands share once](https://github.com/iglootools/common/blob/main/guidelines/coding/cli.md#declare-an-option-several-commands-share-once-with-the-same-flags-everywhere)
  asks.
- **Path options** expand `~` with the `expand_user_path` callback (or
  `expand_user_paths` for a repeatable option) of `clihelpers/paths.py`, as
  [python.md › Expand `~` in the option's callback](https://github.com/iglootools/common/blob/main/guidelines/coding/python.md#expand--in-the-options-callback-then-check-and-resolve-the-path)
  describes.
- **Options that exclude each other** are checked in the command body, which
  raises `usage_error(...)` from `clihelpers/usage.py`: it prints to stderr and
  exits 2.
- **Dry run** is `DRY_RUN_OPTION`; a dry run skips every filesystem mutation.
  Its label comes from `common.output.formatting.format_dry_run`, which takes
  `dry_run` so a formatter words its line as hypothetical. The label is a Rich
  tag: print the line with `markup=True` through `console.print`, or Rich drops
  it.

**Why:** one helper per option keeps its flag, check and help the same in every
command that takes it.

**Not checked:** judgement.

### Write listings through `clihelpers/sink.py`

The listing commands select `human` (the default) or `csv` with `-o/--output`,
and write to a file with `-f/--file FILE`, as
[cli.md › Select the output format](https://github.com/iglootools/common/blob/main/guidelines/coding/cli.md#select-the-output-format-with--o--output-and-write-a-file-with--f--file)
asks, without its `json` format, a
[documented exception](#offer-no-json-output-yet):

- `-o/--output` is the shared `OUTPUT_FORMAT_OPTION`, an `OutputFormat` enum.
- `-f/--file` is `OUTPUT_FILE_OPTION`, for every format: write the output with
  `write_text` and `write_csv` from `clihelpers/sink.py`, never with
  `typer.echo`, which also closes the file.

**Why:** the sink is where a listing meets its file or standard output, so the
rules on what a machine format may print are kept in one place.

**Not checked:** judgement.

### Offer no JSON output yet

Overrides
[cli.md › Select the output format with `-o/--output`, and write a file with `-f/--file`](https://github.com/iglootools/common/blob/main/guidelines/coding/cli.md#select-the-output-format-with--o--output-and-write-a-file-with--f--file),
which asks every command that prints a result for `-o/--output json`: no
photree command offers JSON. The listing commands (`albums list` and
`list-media`, `album list-media`, `gallery list-albums`, `list-media` and
`list-collections`) take `-o/--output` with `human` and `csv` only. `album`,
`albums` and `gallery stats`, `album`, `collection` and `gallery show`, the
`check` commands, `check system` and `import-check` have no format selection
and print for a human only.

**Why:** photree's results are albums and media on disk, which a script reads
directly, and a listing it needs to process comes as CSV. A JSON format is a
schema scripts come to depend on, and photree's result models still change
from release to release.

**Retires when:** photree's 1.0 release, which freezes the CLI: before it,
`json` joins `OutputFormat`, every command named above takes
`-o/--output human|json`, and the listing commands keep `csv`.

## Output

### Print through photree's consoles and progress bars

photree's form of
[cli.md › Output](https://github.com/iglootools/common/blob/main/guidelines/coding/cli.md#output):

- **Consoles** (`clihelpers/console.py`): `console` for the result,
  `err_console` for errors and troubleshooting, `typer.echo()` for plain
  unformatted text.

- **Symbols** (`common/output/formatting.py`): `CHECK`, `WARNING` and `CROSS`.

- **Progress bars** (`clihelpers/progress.py`), context managers chosen by the
  operation:

  | Class | When to use | Output |
  |-------|------------|--------|
  | `SilentProgressBar` | Per-file operations where individual results are not needed | Spinner + count |
  | `FileProgressBar` | Per-file operations where each file gets a result line | `✓`/`✗` per file |
  | `StageProgressBar` | Multi-stage sequential operations (import, refresh) | `✓` per stage |
  | `BatchProgressBar` | Per-item batch operations (albums, collections) | `✓`/`✗`/`⚠` per item |

  ```python
  with BatchProgressBar(
      total=len(items), description="Checking", done_description="check"
  ) as progress:
      for item in items:
          progress.on_start(item.name)
          progress.on_end(item.name, success=True)
  ```

- **A step with no count** (resolving the album list, building an index) runs
  under `run_with_spinner`; album resolution in `albums/batchcli/resolution.py`
  already does.

- A bar labels its step "Checking..." while it runs, then "✓ check" or
  "✗ check".

**Why:** a bar or symbol drawn by hand looks different from the others, and
escapes its labels differently.

**Checked by:** `lint-ruff`. **Not checked:** judgement.

### Render errors and output with photree's helpers

The shared rules on presentation, errors and console output apply as written.
photree's helpers for them:

- **Rendering errors**: formatters in each package's `output.py` (or the CLI
  command) turn kinds and fields into messages, with paths through
  `common.fs.relative_path`.
- **Indentation**: `common.output.formatting.indent` (`INDENT` is the unit).
- **Escaping user text in Rich markup**:
  `common.output.formatting.markup_escape`. Formatters that embed user text
  escape it themselves and are printed with markup on; progress bars
  (`clihelpers/progress.py`) escape the labels they are given, so callers pass
  plain text.

**Why:** one helper per concern makes every command escape, indent and print
paths the same way; a format written by hand drifts from the others, and is
where unescaped user text slips into Rich markup.

**Not checked:** judgement.

## Errors and Exit Codes

### Map each failure to the shared exit codes, and print its fix

photree's cases of
[cli.md › Exit with 0, 1 or 2](https://github.com/iglootools/common/blob/main/guidelines/coding/cli.md#exit-with-0-1-or-2):

| Exit code | When |
|-----------|------|
| 0 | Normal completion, or "nothing to do" (no albums found) |
| 1 | Validation failures, check failures, missing metadata, resolution errors, missing system tools |
| 2 | Invalid config file; options that exclude each other, a command given nothing to do (no fields, no files, no fix selected), an option value photree validates itself |

An error prints the problem with `err_console.print()`, then the fix
(`"Run 'photree <command>' to <fix>."`), then raises `typer.Exit(code=1)`. A
usage error does both in one call, `raise usage_error("<problem>\n<fix>")`,
which exits 2.

**Why:** these are the cases a new command most often has to place; the reason
for the codes is the shared rule's.

**Not checked:** judgement.

### Declare system dependencies in `sysdeps`, and check them before any change

photree's form of
[cli.md › Provide preflight checks and troubleshooting commands](https://github.com/iglootools/common/blob/main/guidelines/coding/cli.md#provide-preflight-checks-and-troubleshooting-commands):
anything that shells out to `sips` or `exiftool` resolves its requirement
through `clihelpers/sysdeps.py` (`import_deps()`, `refresh_deps()`,
`EXIF_DEPS`, `FACE_DETECTION_DEPS`) and checks it **before** any filesystem
mutation.

**Why:** with every requirement declared in that one module, never inline at
the call site, adding a binary cannot leave a caller behind.

**Checked by:** `lint-boundaries`. **Not checked:** judgement.

- Add the binary itself to `common/sysdeps.py`, with its purpose and install
  hint, never as a bare `shutil.which`.
- Keep the command/requirement table in
  [internals.md](../internals.md#system-dependencies) in sync.

Two call styles, matching what the command does:

- **Gate** — `require_system_deps(...)` prints the check lines and exits on a
  miss. The default.
- **Fold into a wider report** — the import family probes with
  `check_system_dependencies(...)` and passes the statuses into
  `run_preflight`, so a broken setup reports the missing binary *and* the
  staging/Image Capture problems in one pass. `import-check` is a pure
  diagnostic and depends on this.

Probing PATH is the CLI layer's job, as reading ambient state is under
[general.md › Pass the clock, the environment and configuration in](https://github.com/iglootools/common/blob/main/guidelines/coding/general.md#pass-the-clock-the-environment-and-configuration-in).
Library functions take the resolved statuses as a parameter; output layers
render them with `common/output/sysdeps.py`, never by importing `clihelpers`
(only CLI modules — `*/cli/`, `albums/batchcli/`, `clihelpers/` — may import
`clihelpers`; an import-linter contract enforces this).

## The CLI and the Domain

### Resolve the gallery in the CLI layer, and pass the value in

Finding the gallery (walking up to `.photree/gallery.yaml`) is ambient state,
like probing PATH, so it is the CLI layer's job too. Core functions take the
resolved value — e.g. `link_mode: LinkMode` on `refresh_album_derived_data`
and `run_album_check` — and the CLI (or `albums/batchcli/`) calls
`foundation.gallery_metadata.resolve_link_mode`. A batch handler whose albums
may live in different galleries takes a resolver instead
(`link_mode_for=...` on `batch_refresh`, `batch_check` and the album batch
import), still supplied by the CLI.

**Why:** a core function that takes the value is tested with any link mode and
no gallery on disk, and runs unchanged when its albums come from several
galleries.

**Not checked:** judgement.

### Split a batch operation into command, wrapper and handler

photree's form of
[cli.md › Report progress from the core through callbacks](https://github.com/iglootools/common/blob/main/guidelines/coding/cli.md#report-progress-from-the-core-through-callbacks-and-draw-it-at-the-edge),
in three layers:

1. **CLI command** (`albums/cli/*_cmd.py`, `gallery/cli/*_cmd.py`) — argument
   parsing, delegates to the shared wrapper
2. **Batch wrapper** (`albums/batchcli/<operation>.py`) — progress bars,
   output formatting, `typer.Exit`. Shared between `albums` and `gallery`
   commands, so it is a sibling of `albums/cli/` rather than part of it: the
   `gallery` CLI never imports the `albums` command group
3. **Command handler** (`albums/cmd_handler/*.py`) — pure business logic with
   callbacks, no `typer`/`rich`/`clihelpers`. A callback receives a record,
   never a label: `on_end(name, error)` gets the exception an album's step
   raised (or `None`), a check's `on_end` an `AlbumCheckEnd` with its problem
   kinds, and the wrapper words them (`on_step_end`, `on_check_end`). It
   stays in `albums/` because it is the domain of "a set of albums" (alongside
   `albums/index.py` and `albums/renamer.py`); the batch wrappers and `gallery`
   depend on it, not the other way round

**Why:** the wrapper is shared by `albums` and `gallery`, so neither command
group imports the other.

**Checked by:** `lint-boundaries`. **Not checked:** judgement.

Album resolution helpers live in `albums/batchcli/resolution.py`:

- `resolve_check_batch_albums` — for check/list/refresh commands
- `resolve_batch_albums` — for archive-based commands (fix-ios)
- `resolve_init_batch_albums` — for init commands
- `resolve_gallery_albums` — for every `gallery` command that processes the
  gallery's albums: it scans `<gallery>/albums` only, through
  `discover_gallery_albums`, which the domain code also uses

### Gate gallery-wide changes on the light check, and run the full check on request

Two levels of album validation, used in different contexts:

- **Light check** (naming + cross-album collisions): fast, no media I/O.
  Used as a gate before `gallery refresh` and `gallery import`.
- **Full check** (structure, integrity, EXIF, cross-album): used by
  `check` commands. Supports `--no-checksum` and
  `--no-check-exif-date-match` to skip expensive operations.

**Why:** the light check is cheap enough to gate every gallery-wide change,
catching a collision before it is written; the full check reads every file, so
it runs when asked.

**Not checked:** judgement.

See [internals.md — Checks](../internals.md#checks).
