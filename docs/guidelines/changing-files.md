# Changing Files

The rules for code that writes, moves or deletes files in a gallery, an album
or a collection. Read it before adding or changing such a write.
[internals.md](../internals.md#staying-consistent-when-a-run-fails) describes
the mechanisms these rules rely on.

<!-- toc -->
**On this page**

- [Rules](#rules)
  - [Run every command that changes files through the command log](#run-every-command-that-changes-files-through-the-command-log)
  - [Change files with `common/filechanges.py`](#change-files-with-commonfilechangespy)
  - [Keep reads working while a command writes](#keep-reads-working-while-a-command-writes)
<!-- tocstop -->

## Rules

### Run every command that changes files through the command log

A command that changes a gallery, an album or a collection carries `@logged`
(`photree/clihelpers/commands.py`), under `@app.command`:

```python
@app.command("fix")
@logged("album fix", changes_param("album_dir"))
def fix_cmd(ctx: typer.Context, album_dir: ..., *, dry_run: ...) -> None:
```

- **The name** is the command's own, as typed: resuming finds it by that name.
- **The second argument** says what it changes. Use `changes_param`,
  `changes_gallery` or `changes_batch`, and `reads_param` or `reads_batch` for a
  command that copies what it reads.
- **A check command** carries `@reports_command` as well.
- **A batch** wraps each item in `undone_on_failure()` and ends it with
  `item_done(...)` (`photree/common/journal.py`), as `run_album_step` does. When
  doing an item twice would do harm, it skips those `is_item_done` returns.
- **An error a handler catches** after it changed something is raised out of
  `undone_on_failure()` first: a handler that exits on its own keeps what it
  changed.

Never add a marker file, a lock or a leftover detection for one operation.

**Why:** each operation used to have its own marker, and its own rules for what
refuses beside it. One log gives every command the same answer to "what if it
stops halfway", described in
[internals.md › The command log](../internals.md#the-command-log).

**Checked by:** `test-integration-fs`, for commands with a `--dry-run`.
**Not checked:** judgement.

### Change files with `common/filechanges.py`

In code a command runs, move, delete, create or replace a file of a gallery, an
album or a collection with the functions of `photree/common/filechanges.py`, or
with `write_yaml`, never with `Path.unlink`, `Path.rename` or `shutil`. Two
kinds of file are left out:

- **Derived files**, which a refresh rebuilds: call `derived_change` before the
  first, or pass `derived=True` to `write_yaml`.
- **What is built in a staging area**, until it is moved into place.

**Why:** a change made directly is missing from the log, so undoing the command
leaves it, and a deleted file is lost.

**Not checked:** judgement.

### Keep reads working while a command writes

A command that only reads never waits for a write, nor refuses because one is
running or was interrupted. So a write builds its new content out of sight, then
puts it in place in one step, as
[internals.md › Keep reads working during a write](../internals.md#keep-reads-working-during-a-write)
describes:

| To replace | Use |
|---|---|
| A metadata file | `write_yaml` (`photree/foundation/metadata_io.py`) |
| Any other file | `replaced_file` (`photree/common/replacement.py`) |
| A derived directory of an album | `rebuilt_dir` (`photree/album/derived/derived_dir.py`) |
| Any other directory | `replace_dir` (`photree/common/replacement.py`) |

Never empty a directory, or truncate a file, to fill it again.

This is a goal rather than a hard constraint. Where one step is not practical,
keep the time during which a read is disturbed short, and add the case to
[Where a write still disturbs a read](../internals.md#where-a-write-still-disturbs-a-read)
in the same change. A change that removes such a case removes its entry.

**Why:** a gallery refresh can take minutes, and someone may be browsing the
gallery or running `gallery stats` meanwhile: a directory being refilled shows
them missing photos, which looks like a loss. The list of exceptions is what
tells a later change what is left to fix.

**Not checked:** judgement.
