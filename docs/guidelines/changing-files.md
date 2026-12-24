# Changing Files

The rules for code that writes, moves or deletes files in a gallery, an album
or a collection. Read it before adding or changing such a write.
[internals.md](../internals.md#staying-consistent-when-a-run-fails) describes
the mechanisms these rules rely on.

<!-- toc -->
**On this page**

- [Rules](#rules)
  - [Keep reads working while a command writes](#keep-reads-working-while-a-command-writes)
<!-- tocstop -->

## Rules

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
| A derived directory of an album | `rebuilt_dir` (`photree/album/derived_dir.py`) |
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
