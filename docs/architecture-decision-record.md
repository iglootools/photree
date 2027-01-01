# Architecture Decision Record

The decisions that shaped photree and that someone would otherwise argue about
again. Entries are appended, newest at the bottom, and are not edited: a new
entry supersedes an old one.

<!-- toc -->
**On this page**

- [ADR-001 — Support Windows through WSL2, and not natively](#adr-001--support-windows-through-wsl2-and-not-natively)
  - [Context](#context)
  - [Decision](#decision)
  - [Rationale](#rationale)
  - [Consequences](#consequences)
<!-- tocstop -->

## ADR-001 — Support Windows through WSL2, and not natively

**Date:** 2027-01-01

**Status:** Accepted

### Context

photree runs on macOS and Linux, and on Windows
[in WSL2](installation.md#windows-in-wsl2), where its tests run once a week. A
version that runs on Windows itself would spare its users from installing WSL2.

Much of it would work already. Every dependency has a build for Windows on
x86-64, the `pillow` [image engine](internals.md#image-engines) is not tied to
Linux, and the names of albums, collections and GPS tracks avoid what Windows
refuses.

The rest was estimated by reading the code. Nothing was run on Windows.

### Decision

photree does not run on Windows itself. Windows users run it in WSL2.

### Rationale

**Symlinks are the main blocker.** The
[`browsable/` tree](internals.md#the-browsable-tree) is made of them: it shows
each album in several places without copying it, and its links are relative so
that the gallery can move. Windows has symlinks, but photree could not count on
them:

- **Creating one needs
  [Developer Mode or an administrator](https://docs.python.org/3/library/os.html#os.symlink).**
  Asking for either is a lot for a program that sorts photos, and an
  organization can forbid both on its computers.
- **[exFAT has none](https://learn.microsoft.com/windows/win32/fileio/filesystem-functionality-comparison)**,
  and many external drives use it.
- **A link is to a file or to a directory, set when it is created.** photree
  builds the tree elsewhere and then moves it, so Windows cannot see what a link
  leads to, and photree would have to say. This one is easy to fix.

Nothing else on Windows does the same job:

| Instead of symlinks | Why not |
|---|---|
| Junctions | They store absolute paths, so moving the gallery breaks them. They link directories only, and a selection links single photos. |
| Hard links | They [link files only](https://learn.microsoft.com/windows/win32/fileio/hard-links-and-junctions), so each photo would need one in every place its album is shown, instead of one link per directory. exFAT has none either. |
| Copies | Each photo would take its space again in every place. |
| No `browsable/` | Browsing by event, era, theme and person is much of what a gallery is for. |

**The rest still has to be designed and tested.** None of it looks impossible:

| Concern | What is open |
|---|---|
| The lock of the [command log](internals.md#the-command-log) | It uses `flock`, which Windows lacks. The locks of Windows also stop others from reading what is locked, and photree reads there which command is running. |
| Files that are open | Windows often refuses to rename or delete a file that a program has open, or a directory that holds one. A photo viewer, an antivirus or a sync program could stop a command halfway, and also its [rollback](internals.md#move-back-on-failure). This is the largest risk to an album. |
| [Swapping directories](internals.md#keep-reads-working-during-a-write) | photree has no atomic exchange for Windows, only the two renames it falls back to, between which the directory is missing. |
| Paths | Separators in what photree writes and prints, long paths, and names with accents given to exiftool. |
| Tests | A test runtime for Windows, tests that assume Unix permissions or symlinks, and the development tools. |

**Little is gained for that cost.** WSL2 already gives Windows users all of
photree. The maintainer has no Windows computer, so a native version, which
renames and deletes the only copy of someone's photos, would be tested in CI
only.

### Consequences

- **Windows users install WSL2**, with the
  [limits it has](installation.md#windows-in-wsl2) on a Windows drive.
- **The code may assume Unix**: `flock`, symlinks, and renaming what is open.
- **Names stay portable**, since galleries are still copied to Windows drives
  and used there through WSL2.
- **What would reopen it:** Windows letting every user create symlinks, or a
  design of `browsable/` without them; and someone who uses photree on Windows
  and can test it there. A new version would put what differs between systems
  behind one interface, as the image engines do, and not in conditions spread
  over the code.
