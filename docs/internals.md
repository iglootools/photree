# Internals

How photree carries out its domain at runtime: what it writes where, the order
it does things in, how it stays consistent when a run fails or is killed, and
the external commands it runs, with the reasons behind each choice. For
contributors changing that behavior, and for users who want to know exactly
what photree does to their files.

The concepts themselves (galleries, albums, media sources, collections, naming,
identifiers) are in [domain.md](./domain.md); where the code for each piece
lives is in [architecture.md](./architecture.md); every command and option is
in the [CLI reference](./cli-reference.md).

<!-- toc -->
**On this page**

- [Staying Consistent When a Run Fails](#staying-consistent-when-a-run-fails)
  - [The command log](#the-command-log)
  - [Plan, then validate, then write](#plan-then-validate-then-write)
  - [Build hidden, then rename into place](#build-hidden-then-rename-into-place)
  - [Keep reads working during a write](#keep-reads-working-during-a-write)
  - [Swap, with the old copy moved aside](#swap-with-the-old-copy-moved-aside)
  - [Refuse while an album or a collection is hidden](#refuse-while-an-album-or-a-collection-is-hidden)
  - [Copy into a staging area, then rename each file in](#copy-into-a-staging-area-then-rename-each-file-in)
  - [Write a temporary file, then rename it over the original](#write-a-temporary-file-then-rename-it-over-the-original)
  - [Mark a directory while it has to be rebuilt](#mark-a-directory-while-it-has-to-be-rebuilt)
  - [Move back on failure](#move-back-on-failure)
  - [Rebuild what is derived](#rebuild-what-is-derived)
  - [Which operation uses which](#which-operation-uses-which)
- [On-Disk Layout](#on-disk-layout)
  - [Gallery](#gallery)
  - [Album](#album)
  - [Browsable directories](#browsable-directories)
  - [Collection](#collection)
  - [GPS track](#gps-track)
  - [Metadata files](#metadata-files)
  - [The `browsable/` tree](#the-browsable-tree)
- [Processes](#processes)
  - [Finding the gallery and the link mode](#finding-the-gallery-and-the-link-mode)
  - [Album import](#album-import)
  - [Gallery import](#gallery-import)
  - [Album refresh](#album-refresh)
  - [Refreshing the gallery after a command](#refreshing-the-gallery-after-a-command)
  - [Collection refresh](#collection-refresh)
  - [Refreshing the `browsable/` tree](#refreshing-the-browsable-tree)
  - [Face detection](#face-detection)
  - [Face clustering](#face-clustering)
  - [Checks](#checks)
  - [Export](#export)
  - [Renaming albums from a CSV](#renaming-albums-from-a-csv)
  - [Normalizing names](#normalizing-names)
  - [Renaming a collection](#renaming-a-collection)
  - [Renaming an activity](#renaming-an-activity)
  - [Changing one period of an era](#changing-one-period-of-an-era)
  - [People and their groups](#people-and-their-groups)
  - [Suggestions](#suggestions)
  - [Copying curated files out and back](#copying-curated-files-out-and-back)
  - [Statistics](#statistics)
  - [iOS fixes](#ios-fixes)
  - [Collection import](#collection-import)
  - [Moving and removing media](#moving-and-removing-media)
  - [Splitting an album](#splitting-an-album)
  - [Merging albums](#merging-albums)
  - [Carrying deletions back to the archive](#carrying-deletions-back-to-the-archive)
  - [Format priority](#format-priority)
- [Image Engines](#image-engines)
  - [What is made of a DNG](#what-is-made-of-a-dng)
  - [Images an engine does not support](#images-an-engine-does-not-support)
- [External Commands](#external-commands)
  - [System dependencies](#system-dependencies)
  - [Commands photree runs](#commands-photree-runs)
  - [Parallelism](#parallelism)
<!-- tocstop -->

## Staying Consistent When a Run Fails

photree rewrites directories that hold the only copy of someone's photos, and a
run can stop anywhere: a full disk, a permission error, Ctrl-C, a closed laptop
lid. Every operation that changes more than one file is built from a handful of
techniques, described once here. The sections on each operation say which ones
they use, and link back.

The aim, in order of preference: undo the partial change; failing that, leave
something the next run detects and refuses to build on; failing that, make the
operation converge when it is simply run again.

### The command log

Every command that changes a gallery or an album goes through the command log,
which holds **one command at a time**. It does three things: keeps a second
command from starting, undoes a command that fails, and lets one that was
killed be finished or undone later. It follows
[event sourcing's command side](https://github.com/iglootools/common/blob/main/guidelines/philosophy.md),
reduced to a log of length one.

A run goes like this (`clihelpers/commands.py`, `foundation/commandlog.py`):

1. The command, its parameters and the directory it runs from become a record,
   and the command locks the log. Another command running, or left unfinished,
   refuses it.
2. Its handler runs. Each function that changes a file
   (`common/filechanges.py`) first writes the change to the log, flushed to
   disk, and keeps what the change removes in `.photree/staging/undo/`. The file
   is created with the first change: a dry run, a refusal and a command with
   nothing to do leave none.
3. The command ends, and the log says how:

| The command | What happens |
|---|---|
| Ends, with or without failed items | The log is deleted, which makes the changes final, then what was kept to undo them |
| Fails on one item of a batch | That item is undone and reported, and the batch goes on |
| Stops on an error, or Ctrl-C | What it changed since the last complete item is undone, then the log is deleted |
| Is killed, or cannot be undone | The log stays. Every other command that changes files refuses, and says so |

Undoing reads the log backwards. Each step looks at the files before touching
them, since a kill can fall between a line of the log and its change, and is
itself recorded, so an undo that is killed continues.

`photree command-log` handles a log that stayed:

| Command | Does |
|---|---|
| `show` | Says which command it is, and from when |
| `resume` | Undoes the item in progress, then runs the handler again with the recorded parameters. Items already complete are skipped. Typing the same command again from the same directory does the same |
| `rollback` | Undoes every change, complete items included |
| `discard --unsafe` | Deletes nothing and undoes nothing: the log and the kept files move to `.photree/discarded-commands/<id>/`. Works on a log that cannot be read, too |

Derived files are not in the log: undoing a command puts back the archive and
the metadata, and a refresh rebuilds the rest.

#### Where the log is

| The command changes | Its log is in |
|---|---|
| Anything in a gallery | The gallery's `.photree/` |
| One album outside any gallery | The album's `.photree/` |
| Several albums outside any gallery, found with `--dir` | The `.photree/` of that directory |
| Several albums or galleries named one by one | The first one's `.photree/` |
| Albums outside any gallery, named one by one, by `album split`, `albums merge` or `albums rename-from-csv` | The `.photree/` of the directory holding the first: these commands rename or delete the albums themselves |

Every other gallery or album the command changes gets a pointer to that log,
`.photree/command-elsewhere.json`, so it is held too. A pointer whose command is
gone means nothing.

A command that only reads takes no lock and never refuses. The exceptions are
those that copy what they read, `export` and the source of a `gallery import`,
which refuse an album that a command is changing or left half changed. The check
commands report the command, and fail when it is unfinished.

#### Why a file and a lock rather than a database

The lock is `flock(2)` on `.photree/command.lock`. The kernel releases it when
the process ends, however it ends, so a dead command is never mistaken for one
still running. The lock file names the process and its command, but only for the
messages. The log is a file of
JSON lines, to which only the lock's holder appends. That is all one command at
a time needs. RocksDB or SQLite would add a dependency and files that a user
cannot read, and would still not make the changes to the photos part of their
transactions.

#### When another version of photree wrote the log

A command killed before an upgrade is finished or undone after it:

- **Undoing depends on the log only**, not on the command, so a rollback works
  as long as the log can be read.
- **Resuming undoes the item in progress, then runs this version's command**
  with the recorded parameters. It refuses when the command, or a parameter, no
  longer exists or has to be given a value it did not have, and names the
  version that can resume.
- **A log this version cannot read** stops every command that changes files,
  naming the version that wrote it.

In each case the message gives the command to run with the other version,
`uvx photree@<version> command-log …`.

#### What the log does not cover

- **A filesystem without locks.** Some network shares have none: commands that
  change files refuse there. Others accept a lock without honouring it between
  machines, which photree cannot detect.
- **Room for what is replaced.** Deleted files stay until the command
  completes. `album fix-exif` keeps a copy of each file, which takes no room on
  APFS and as much as the files elsewhere.
- **An export that a write overtakes.** `export` checks the log as it starts
  and holds nothing, since it may read a disk it cannot write to. A command
  started meanwhile can leave the share with a mix, which the next export fixes.
- **What other programs change.** Undoing refuses to overwrite a file that took
  the place of one it has to put back, and says so.
- **The share directory.** `export` writes it file by file, with no undo.
- **A power cut** can undo a rename the disk had not stored yet. The log is
  flushed before each change, so the log never knows less than the disk.

### Plan, then validate, then write

The operation computes everything it will do (every copy, rename and delete)
and checks the whole plan before the first write: name collisions, targets that
already exist, two items claiming one target, files the plan would lose. Any
problem refuses the whole run, so a batch of fifty albums with one bad name
changes nothing.

#### Why validate the whole plan first

Most of photree's failures are predictable from the data (a date collision, a
name two albums would share), and a refusal before the first write needs no
rollback at all. Only filesystem errors are left to the techniques below.

### Build hidden, then rename into place

New content is built in a staging area inside a `.photree/`
(`<gallery>/.photree/staging/import/<album>`,
`<album>/.photree/import-in-progress/`), on the same filesystem as its target,
then renamed to its real name once complete. A failure removes the hidden copy.
A rename is atomic and does not fail for want of space, so the real name only
ever holds complete content.

Discovery never enters `.photree/`, so a hidden copy is never mistaken for an
album or a collection, and the next run of the same operation removes what a
killed run left there. Every directory an operation builds or moves aside lives
under `<root>/.photree/staging/<kind>/`, *root* being the gallery (or, for an
album rename outside any gallery, the albums' parent): one place to look, no
hidden sibling in the user's directories. With `albums/` or `collections/` on a
volume of its own, the first rename fails (`EXDEV`) before anything has moved.
An operation removes the staging directories it leaves empty.

### Keep reads working during a write

A command that only reads (`show`, `stats`, `list-*`, `check`), and whoever is
browsing the gallery's directories, should not be disturbed by a command that
writes. So a read takes no lock and never refuses because a write is running or
was interrupted, and a write builds its new content out of sight, then puts it
in place in one step, wherever that is practical:

- **A file** is
  [written to a temporary name and renamed over the original](#write-a-temporary-file-then-rename-it-over-the-original).
- **A directory** (`<name>-img/`, `<name>-vid/`, `<name>-jpg/`, the gallery's
  `browsable/` and `.photree/faces/`) is built in the staging area, then the two
  directories are exchanged in one system call (`common/replacement.py`):
  `renamex_np` with `RENAME_SWAP` on macOS, `renameat2` with `RENAME_EXCHANGE`
  on Linux. The old directory is deleted afterwards. A symlink inside a
  directory built this way is written relative to where the directory ends up,
  not to where it is built.

A directory of the user's inside a derived directory, or a derived directory
that is a link to elsewhere, is kept: photree then replaces the files in place,
one by one.

#### Where a write still disturbs a read

This is a goal rather than a guarantee. These are the known shortcomings, to be
addressed at some point:

- **No snapshot across files.** A read that spans several files can see some
  from before the write and some from after it, such as media IDs older than the
  directories they describe.
- **A file can vanish between being listed and being read**, when a write
  replaces the directory holding it. Running the command again succeeds.
- **Moves and renames show.** While `album mv-media`, `album split`,
  `albums merge`, `rename-from-csv`, `gallery rename-collection`,
  `gallery refresh` renaming a collection, or an import adding files to an
  archive runs, an item can be missing, in two places or under its old name.
- **A gallery reimport takes two renames**, so the album is missing between
  them.
- **exFAT and some network shares cannot exchange two directories.** photree
  falls back to two renames there, and the directory is missing between them.
  The gallery's four face index files are renamed one by one instead, and a read
  between two renames finds them disagreeing.
- **A rebuild needs room for a second copy** of the directory it replaces, until
  the old one is deleted: the JPEGs, and everything with the `copy` link mode.

### Swap, with the old copy moved aside

Replacing an existing directory takes two renames and a delete: the old copy
moves aside into the staging area, the new copy (built hidden, as above) moves
to the real name, then the old copy is deleted. If the second rename fails, the
old copy moves back. A failure before the swap leaves the live copy untouched.

### Refuse while an album or a collection is hidden

An album or a collection moved aside is in the staging area, where discovery
does not see it. A refresh would then drop it from its collections, and an
import would give it a new ID. [The command log](#the-command-log) puts it back
in every case but two: the log was discarded (`photree command-log discard
--unsafe`), or a version of photree older than the log was killed.

So every command that changes files first looks in `staging/replaced/`,
`staging/moving/` and `staging/renaming/`, and refuses while one holds
something. The check commands report it and fail. Each directory there keeps its
own name, which says where it belongs: the messages give that place.

### Copy into a staging area, then rename each file in

When files join a directory that already holds others (an archive receiving an
import), they are copied into `.photree/import-in-progress/` first, on the
album's filesystem, then renamed into place one by one. If a rename fails, the
[command log](#the-command-log) removes the files already renamed. The archive
therefore gains all the files or none, and a retry imports them instead of
reporting the first half as collisions.

### Write a temporary file, then rename it over the original

Every metadata file (`foundation.metadata_io.write_yaml`) is written to a
temporary name beside the original (`.<name>.tmp`), and the iOS selection CSV to
one in its album's `.photree/`, flushed to disk, then renamed over it. A run
killed mid-write leaves the old file whole; the next write overwrites the
temporary file.

When several files have to agree (the four gallery face files), their whole
directory is [built hidden and exchanged](#keep-reads-working-during-a-write)
instead. Where the filesystem cannot exchange two directories, the files are
renamed one after the other, the one that records what the others hold last: a
refresh that finds them disagreeing (a kill between two renames) rebuilds them
rather than extending them.

### Mark a directory while it has to be rebuilt

Each album marks its own browsable directories, in its own `.photree/`:

```text
2024-07-14 - Trip/
  .photree/
    needs-rebuild/
      main-jpg              empty: this album's main-jpg/ is not to be trusted
  main-jpg/
```

A refresh creates the marker before it rebuilds the directory, and removes it
only once every file is in place. The next refresh rebuilds a marked directory
even when its files pass the check, and destructive fixes refuse to trust it.
The marker outlives [the command log](#the-command-log), which is gone once a
command ends: a refresh that could not convert every photo is over, and its
`main-jpg/` still has gaps. See [Browsable directories](#browsable-directories).
A marker that is not empty records
[unsupported images](#images-an-engine-does-not-support).

Undoing a command puts back the marker of every directory it rebuilt: the
archive is as before, the directory is not, and a JPEG made from an edit that
is gone has the name of the right one.

#### Why the marker lives in `.photree/`

The browsable directories are the user's to browse and share, so photree keeps
its own files out of them. A marker inside the directory would also disappear
with it if the user deleted the directory by hand.

### Move back on failure

An operation that moves existing files between albums (`album mv-media`) has
each move in [the command log](#the-command-log). If one fails or the run is
interrupted, every file already moved goes back to where it was, and a partial
cross-filesystem copy is deleted. Metadata that follows the files is written
only once every file has arrived.

### Rebuild what is derived

Everything under `.photree/cache/`, the browsable and JPEG directories and the
gallery's `browsable/` tree are derived from the archive and the metadata. They
are rebuilt rather than repaired: a refresh rebuilds whatever its check finds
stale, and deleting them is always safe.

### Which operation uses which

Each row says what happens when the operation fails partway (an error) or is
killed partway (Ctrl-C, a crash, a power cut). *Undone*: the previous state is
restored, by the operation when it fails, and by `photree command-log resume` or
`rollback` when it was killed. *Detected*: the next run finds what was left and
refuses until it is dealt with. *Converges*: running the command again finishes
the job.

| Operation | Techniques | Failed or killed partway |
|---|---|---|
| `album import`, `albums import` | command log; plan first; staging area; rebuild marker | Undone, what was staged included: the album imports whole or not at all |
| `gallery import`: a new album | command log; build hidden (`staging/import/<album>`) | Undone |
| `gallery import --reimport`, and moving a renamed source | command log; build hidden (`staging/reimport/<album>`); swap (`staging/replaced/<album>`) | Undone, the old copy moved back |
| `album refresh`: browsable and JPEG dirs | build hidden (`staging/derived/<directory>`); rebuild marker | The old directory stays whole. Detected and converges: the next refresh rebuilds the marked dirs |
| `album refresh`: media IDs, EXIF cache | temporary file, per media source | Converges: existing IDs are kept, the next refresh finishes |
| `album refresh`: face data, and the `detect-faces` commands | temporary files, `.npz` before state | Converges |
| `gallery refresh`: event renames | command log; plan first; staging area (`staging/moving/<id>/<name>`) | Undone |
| `gallery refresh`: events of one album | command log; plan first; temporary file, per event | Converges. Killed, undone |
| `gallery refresh`: eras and themes | command log; temporary file, per collection | Converges. Killed, undone |
| `gallery refresh`: `browsable/` | plan first; build hidden (`staging/browsable/`) | The old tree stays; the next refresh rebuilds it |
| Face clustering | build hidden (`staging/faces/`) | The previous files stay whole. Killed between the renames of a filesystem that cannot exchange directories, detected: the next run re-clusters in full |
| `album mv-media` | command log; plan first; move back | Undone |
| `album split` | command log; plan first; build hidden (`staging/split/<album>`: each new album, before any photo joins it) | Undone |
| `albums merge` | command log; plan first | Undone |
| `album rm-media`, `album fix --rm-orphan`, `album fix-ios` | command log; plan first (moves) | Undone |
| `album fix --rm-upstream` | command log; plan first; refuses marked dirs | Undone |
| `album fix --id`, `--new-id`, the `init`, `metadata set` and `metadata edit` commands, `collection period`, `collection decline-suggestions` | command log; temporary file | Undone, album by album. Resuming `--new-id` keeps the new IDs already given |
| `album fix-exif` | command log (a copy of each file); one exiftool run, absolute per-file values | Undone when killed or interrupted. When exiftool fails on some files, the others stay written, and the command to run again on the failed ones is printed |
| `rename-from-csv`, `fix --normalize-names`, `gallery rename-collection` | command log; plan first; staging area (`staging/renaming/<n>/<album>`) | Undone |
| Export | plan first; stale files first | Converges: every export copies every file again. Killed, a file may be left truncated until then |
| `gallery rename-activity` | command log; plan first; temporary file | Undone |
| `gallery people add`, `gallery people group add`, `add-people`, `remove-people` | command log; plan first; temporary file | Undone |
| `gallery curated export` | build hidden (beside the directory it writes) | The directory is not created; the next run deletes what was built |
| `gallery curated import` | command log; plan first; temporary file | Undone |
| `collection import` | command log; temporary file | Undone |
| `gps-tracks import` | command log; plan first; temporary file | Undone |
| `gps-track refresh`, `gps-tracks refresh`, `gallery refresh`: GPS tracks | temporary file, per track | Converges: the IDs given are kept, the next refresh finishes |
| Face model download | temporary file (`.part`); build hidden; marker last | Converges: the next run downloads or extracts again |

## On-Disk Layout

### Gallery

A gallery is the directory holding `.photree/gallery.yaml`, created by
`gallery init`. Everything else appears as it is used:

```text
<gallery>/
  .photree/
    gallery.yaml            gallery-wide settings
    curated/                files the user wrote about the gallery (optional)
      people.yaml           the people the albums name: ID, name, nicknames
      people-groups.yaml    the groups of people: name, people, at-least
      regions.geojson       the regions the themes can look for
    faces/                  face clustering data (see Face clustering)
    staging/                what an import, refresh or rename is building or
                            moving (see Build hidden, then rename into place)
    command.lock            present while a command runs (see The command log)
    command.jsonl           the command running, or left unfinished
    discarded-commands/     what `photree command-log discard` kept
  albums/                   created by the first gallery import
    2023/
      2023-12-25 - Christmas/
    2024/
      2024-07-14 - 01 - Canada Trip - Hiking the Rockies/
      2024-07-15 - 02 - Canada Trip - Lake Louise/
  collections/
    events/
      2024/
        2024-07-14--2024-07-15 - Canada Trip/
    eras/
      2009-- - Living in Lisbon/
    themes/
      Outdoors and sports/
        Hiking/
    selections/
      Best of All Time/
  gps-tracks/
    2024/
      20240714T133000Z - hiking - 6h40 - 13.4km - 980m/
  browsable/                generated by gallery refresh
```

- **`albums/`** holds the albums. Gallery import places each one under the
  start year of its date (`2024 - Family` and `2024-07 - Summer` both land in
  `albums/2024/`). Discovery accepts an album at any depth under `albums/`, and
  nothing checks the year directory: the layout is what import produces, not a
  rule photree enforces.
- **`collections/`** holds the collections, in a directory for each
  [kind](./domain.md#collection), which is the only place the kind is recorded.
  The [category](./domain.md#theme-categories) of a theme is likewise the
  directory it is in.
  Discovery is recursive here too, and a collection found outside those
  directories fails the checks and stops `gallery refresh`. The refresh files
  events under the year they start; the others stay where they are.
- **`gps-tracks/`** holds the GPS tracks, by convention under the year their
  name starts with. Discovery is recursive, and finds a directory by the time
  its name starts with before it has metadata.
- **`browsable/`** is generated; see
  [The `browsable/` tree](#the-browsable-tree).

Gallery commands find albums only under `albums/`, collections only under
`collections/` and GPS tracks only under `gps-tracks/`. Anything elsewhere in
the gallery is left alone.

### Album

A directory is an album when it holds `.photree/album.yaml` and at least one
media source. A media source is an archive directory, `ios-<name>/` or
`std-<name>/`, holding `orig-img/` or `orig-vid/`; a name backs one archive type
only, and an album holding both `ios-X/` and `std-X/` is refused by every
command that reads its media sources. What a media source is, and how iOS and
std differ, is in [domain.md — Media Source](./domain.md#media-source).

```text
<album>/
  .photree/
    album.yaml              the album ID
    media-ids/              one file per media source: item UUID → key
      main.yaml
    curated/                files a person wrote about the album (optional)
      metadata.yaml         its kind: event or miscellaneous
      activities.yaml       what was done, and the GPS tracks it shows
      location.yaml         where it was taken
      people.yaml           who was there, by ID
    needs-rebuild/          markers for this album's browsable dirs to rebuild
    cache/                  derived, safe to delete
      exif/main.yaml        EXIF timestamps (see EXIF cache)
      bounds.yaml           the box around the located files (see Album bounds)
      faces/main.npz        face data (see Face detection)
      faces/main.yaml
      faces/main.unsupported.yaml   images no thumbnail could be made of (optional)
      faces/main-thumbs/
  to-import-ios-main/       iOS selection for media source "main" (input)
  to-import-ios-main.csv    the same, as a CSV
  to-import-std-nelu/       std files to import into "nelu" (input)
    orig/
    edit/
  to-import-gps-tracks/     recordings to file among the GPS tracks (input)

  ios-main/                 archive of iOS media source "main"
    orig-img/               originals, AAE sidecars, Live Photo videos
    edit-img/               edited images (IMG_E*) and their sidecars (IMG_O*)
    orig-vid/               standalone videos
    edit-vid/               edited standalone videos
  main-img/                 browsable: best variant of each image, Live Photo videos
  main-jpg/                 browsable: each image as JPEG
  main-vid/                 browsable: best variant of each video

  std-nelu/                 archive of std media source "nelu", same four dirs
  nelu-img/
  nelu-jpg/
  nelu-vid/
```

### Browsable directories

For each media source, three directories at the album root hold the versions a
person browses or shares. They are derived from the archive and rebuilt by
`album refresh`:

- **`<name>-img/`**: the best variant of each image, the edited one when there
  is one, otherwise the original. For an iOS source, each Live Photo's video
  (`.MOV` with the image's number) sits beside its image, the edited video when
  there is one. A video in `orig-img/` with no image of its number is not a Live
  Photo: it is left out, and the check reports it as a standalone video to move
  to `orig-vid/`.
- **`<name>-vid/`**: the same for standalone videos.
- **`<name>-jpg/`**: each image of `<name>-img/` as a JPEG, converted by the
  [image engine](#image-engines) from HEIC, HEIF and DNG, copied as-is from JPEG
  and PNG. Live Photo videos are
  left out.

The files of `<name>-img/` and `<name>-vid/` are hardlinks, symlinks or copies
of the archive's, as the [link mode](#link-modes) says. While a refresh rebuilds
one of these directories it is
[marked for rebuild](#mark-a-directory-while-it-has-to-be-rebuilt):

- `album refresh` rebuilds a marked directory even when its files pass the
  check, and drops the markers of directories no media source owns any more.
- `album fix --rm-upstream` refuses the whole run (nothing is deleted) when any
  selected media source has a marked directory, even with `--force`: the files
  missing from it were never written, not deleted by the user.
- `album check` fails on a marked directory, naming the refresh that rebuilds
  it. Only a refresh clears a marker.
- Export leaves `needs-rebuild/` out of the copied `.photree/`, as it does
  `cache/`.

With `--skip-heic-to-jpeg`, no image is converted or copied: `<name>-jpg/` is
left empty and unmarked.

### Collection

```text
<collection>/
  .photree/
    collection.yaml         collection metadata
  to-import/                files naming what collection import adds (input)
  to-import.csv             the same, as a CSV; both are read and merged
```

### GPS track

```text
<gps-track>/
  .photree/
    gps-track.yaml          the track's ID, and one per recording
  Track_ROCKIES.gpx         recordings
  morning_hike.fit
```

```yaml
id: 0192d4e4-3c4d-7e5f-a061-7c8d9e0f1a2b
recordings:
  0192d4e4-3c4d-7e5f-a061-7c8d9e0f1a2c:
    file: morning_hike.fit
    source: instinct 2s     # the device or app that made it
    activities:
    - hiking
    start: '2024-07-14T07:30:00-06:00'
    end: '2024-07-14T14:10:00-06:00'
    distance-km: 13.4
    climb-m: 980
title: Hiking the Rockies   # optional, a note
activities: [hiking]        # optional, corrects what the recordings say
```

Every visible file of the track's directory is a recording. photree reads one
when it gives it its ID, and never again: a FIT file of a long day takes most of
a second. The figures are the watch's own in FIT. For the other formats they
are worked out from the points: the climb leaves out moves of less than 5 m,
which a receiver standing still makes, and the UTC offset is that of the first
point's time zone, since those formats give times in UTC.

A file that is in none of the formats, or whose points have no times, gets an ID
and nothing else. The check reports it, and each refresh tries it again. The
check also reports a file in a directory inside the track.

A refresh gives an ID to the files that have none. It leaves alone a track that
lists a file no longer there, since a new file may be that one, renamed: a new
ID would break the links to it. It also leaves alone a track with no
`gps-track.yaml`, whose IDs may have been lost: only `gps-tracks init` gives it
new ones.

`gps-tracks refresh` and `gallery refresh` then name each track after its
recordings (`gps_track/naming.py`). `gps-track refresh`, on one track, does not:
renaming is for the gallery, where the names of the other tracks are known.

`gps-tracks import` finds a recording the gallery has already by its content,
comparing the files of one size, whatever their names: Garmin Connect names one
activity differently in each of its exports.

#### Recordings staged in an album

The `to-import-gps-tracks/` of the gallery's albums are emptied at the start of
`gallery refresh`, and of the refresh that ends a command, such as
`gallery import` (`gallery/importing/gps_intake.py`). The files go where
`gps-tracks import` puts them, and are deleted from the album. The directory
goes with the last of them.

Each album whose name has the same series and the same day, one day and not a
range, gets the link, as a line added to its `curated/activities.yaml`. The
links follow the files: a recording the gallery has already adds only the ones
that are missing. When a link cannot be added to one of the albums without
rewriting its file, nothing staged for them is filed. That, and a file that is
no recording, are reported, stay in the album, and make the command exit 1 once
the refresh is done.

An album imported later takes the links that the other albums of its series on
that day have, unless it has its own, so the order of the imports does not
matter. The source of an import is not changed: its recordings are filed from
the gallery's copy. When the album is in the gallery already, so nothing is
copied, the import warns about the recordings the gallery does not have.

### Metadata files

Every `.photree/*.yaml` file is read and written through
`foundation.metadata_io`, which
[writes atomically](#write-a-temporary-file-then-rename-it-over-the-original)
and tells an absent file from an unusable one:

- **Absent**, the file does not exist: commands that create metadata
  (`album init`, `fix --id`, a refresh of media IDs) may write it.
- **Present but unusable**, the file cannot be read (permissions, an I/O
  error), or is empty, truncated, not UTF-8, not a YAML mapping, or fails
  validation: `InvalidMetadataError`. A command on one album, collection or
  gallery stops and prints the file and the reason. A batch or gallery-wide
  scan reports it for that item, carries on with the others, and exits 1.

Unknown keys are ignored, and snake_case keys are accepted beside the kebab-case
ones photree writes. The files are photree's: edit them through the commands
([usage.md](./usage.md)), since a hand edit may be overwritten.

#### Why a corrupt file is never regenerated

A fresh `album.yaml`, `media-ids/*.yaml`, `collection.yaml` or `clusters.yaml`
would carry fresh IDs, and silently orphan every collection, face cluster or
export that referred to the old ones. A truncated `album.yaml` once lost an
album its ID this way.

#### `album.yaml`

```yaml
id: 0192d4e1-7c3f-7b4a-8c5e-f6a7b8c9d0e1
```

| Field | Type | Description |
|---|---|---|
| `id` | string | UUID v7 identifying the album, generated by import or `album init` |

`album fix --id` / `gallery fix --id` give an ID to albums without one.
`album fix --new-id` gives a copied album a new one; since a new ID orphans
every reference to the album, it runs only on albums named explicitly
(`albums fix --new-id --album-dir <album>`), never on a `--dir` scan, and
`gallery fix` does not offer it. It cannot repair a corrupt `album.yaml`, which
it has to read first.

#### `media-ids/<media source>.yaml`

Each media source has a file assigning a UUID v7 to each media item, by key
(image number for iOS, filename stem for std): one ID per item, whatever its
variants.

```yaml
images:
  0192d4e1-7c3f-7b4a-8c5e-f6a7b8c9d0e1: "0410"
  0192d4e1-7c3f-7b4a-8c5e-f6a7b8c9d0e2: "0411"
videos:
  0192d4e1-7c3f-7b4a-8c5e-f6a7b8c9d0e3: "0115"
```

| Field | Type | Description |
|---|---|---|
| `images` | map[string, string] | UUID → key of each image |
| `videos` | map[string, string] | UUID → key of each video |

A refresh derives the keys from the archive (`orig-img/`, `orig-vid/`): a new
key gets a new UUID, a key that disappeared loses its entry, and a surviving key
keeps its UUID. Two items holding the same UUID (a copied file) are separated:
the first, in media source order, images before videos, keeps it, the others
get new ones. A refresh deletes the file of a media source that no longer
exists, and its IDs with it. The check commands report a file out of sync with
the archive, and IDs shared by two items.

##### Why a file of its own

Albums are loaded in bulk by every gallery command, and most only need the
album ID: keeping the per-item IDs out of `album.yaml` keeps that load small.

#### `curated/metadata.yaml`

What an album is of. `album metadata set --kind` and `album metadata edit` write
it, as may the user:

```yaml
kind: miscellaneous
```

| Field | Type | Description |
|---|---|---|
| `kind` | string, optional | `event`, which an album is when nothing is said, or `miscellaneous` for pictures only kept together |

photree keeps whatever else the curated files hold, comments included: it adds,
changes or removes single lines, and refuses a file laid out so that it cannot.

#### `curated/activities.yaml`

What was done, and the GPS tracks that recorded it:

```yaml
activities:
- type: hiking
- type: meal
recorded:
- gps-track: gps-track_CGfDXY8hcYzXeZjaxPrrn
```

| Field | Type | Description |
|---|---|---|
| `activities[].type` | string | an activity, for the filters of the themes |
| `recorded[].gps-track` | string | external ID of a GPS track, or of one of its recordings |

An entry may say more in fields of its own, which photree ignores.

#### `curated/location.yaml`

Where the album was, for the regions of the themes. Nothing but the user writes
it, for an album whose files have no position:

```yaml
areas:
- south: 51.31     # decimal degrees
  west: -116.23
  north: 51.37
  east: -116.15
```

| Field | Type | Description |
|---|---|---|
| `areas` | list | boxes used in place of [the one around the located files](#album-bounds) |
| `areas[].south`, `areas[].north` | float | latitudes of the lower and upper edges |
| `areas[].west`, `areas[].east` | float | longitudes of the left and right edges; `west` is above `east` when the box crosses the 180th meridian |

#### `curated/people.yaml`

The gallery's file lists everyone the user named, with an ID. An album's file
lists the IDs of those who were there. Both, and the gallery's
`people-groups.yaml`, are shown in [domain.md — People](./domain.md#people).

#### `collection.yaml`

```yaml
id: 0192d4e1-7c3f-7b4a-8c5e-f6a7b8c9d0e1
albums:
- 0192d4e1-7c3f-7b4a-8c5e-f6a7b8c9d0e2
collections: []
images: []
videos: []
```

| Field | Type | Description |
|---|---|---|
| `id` | string | UUID v7 identifying the collection |
| `albums` | list[string] | album IDs |
| `collections` | list[string] | collection IDs |
| `images` | list[string] | image IDs |
| `videos` | list[string] | video IDs |

An event and an era use the first two lists, a selection uses all four, and a
theme uses none; see [domain.md — Collection](./domain.md#collection). The era's
lists are written by `gallery refresh`. An era also has:

| Field | Type | Description |
|---|---|---|
| `thread` | string | what the era is about: `home`, `occupation`, `lifestyle` or `relationship` |
| `periods` | list | the periods, which may not share a day |
| `periods[].dates` | string | a date as in a name, or a start without an end (`2024-07--`) |
| `periods[].title` | string, optional | name of the period; names a directory too |

An event may also have:

| Field | Type | Description |
|---|---|---|
| `follows-album` | bool, optional | whether the event is that of an album in no other, which a refresh makes, renames and removes with it |
| `activities` | list[string], optional | what the event was as a whole, such as `trip`, for the filters of the themes |

A theme lists nothing in `albums` and `collections`. It has:

| Field | Type | Description |
|---|---|---|
| `filter.regions` | list[string] | regions, as the `id` of a feature of the gallery's `curated/regions.geojson` |
| `filter.and-activities` | list[string] | activities of which one is needed too, beside one of `filter.activities` |
| `filter.excluded-activities` | list[string] | activities that leave an album or an event out, those of the events it is in included |
| `filter.eras` | list[string] | IDs of the eras an album or an event starts during, of which one is enough |
| `filter.excluded-eras` | list[string] | IDs of the eras whose albums and events are left out |
| `filter.people-at-least` | integer, optional | how many people an album needs: those it names, or the clear faces of one photo, whichever is more |
| `filter.groups` | list[string] | groups of people, as the `name` of one in the gallery's `curated/people-groups.yaml`, of which an album needs someone |
| `filter.group-people-at-least` | integer, optional | how many people of `filter.groups` an album needs, all of them taken together; one when left out |
| `filter.activities` | list[string] | activities, as the `type` of an entry of `curated/activities.yaml`, or as a GPS track or an event has them |
| `suggestions.words` | list[string] | words of the names to suggest, which add nothing |
| `suggestions.declined-albums`, `suggestions.declined-collections` | list[string] | IDs not to suggest again |
| `matched.albums` | list[string] | IDs of the albums the filter matched, written by `gallery refresh` |
| `matched.collections` | list[string] | IDs of the events the filter matched, written by `gallery refresh` |

A selection may also have:

| Field | Type | Description |
|---|---|---|
| `of.collection` | string | ID of the event, era or theme it is of |
| `of.period` | string, optional | title of the one period of that era |

The dates and names are checked when the file is read, so an era with a wrong
date or overlapping periods is reported like any unreadable `collection.yaml`.

#### `gallery.yaml`

```yaml
link-mode: hardlink
faces-enabled: true
face-cluster-threshold: 0.45
name-replacements:
  National Park: NP
location-replacements:
  Alberta: AB
```

| Field | Type | Default | Description |
|---|---|---|---|
| `link-mode` | string | `hardlink` | How refresh and import build browsable dirs: `hardlink`, `symlink` or `copy` |
| `faces-enabled` | bool | `true` | Whether refresh and import detect and cluster faces in this gallery |
| `face-cluster-threshold` | float or null | `null` | Cosine distance threshold for clustering, 0.0 to 1.0; `null` means 0.45. Lower is stricter |
| `name-replacements` | map of strings | empty | Words to replace in the series, title and location of names |
| `location-replacements` | map of strings | empty | Places to replace in locations, each a whole element between commas |

The [replacements](./domain.md#normalized-names) are checked when the file is
read: each must be written as names are, and none may rewrite what another
gives, so normalizing a name twice changes nothing more. Quote `"ON"` and
`"NO"`, which YAML reads as booleans.

`gallery metadata set` changes them; a threshold, once set, cannot be reset to
`null` from the CLI.

### The `browsable/` tree

`gallery refresh` generates `browsable/` at the gallery root: a navigable view
of the whole gallery, made of relative symlinks so the gallery can move.

```text
browsable/
  public/
    timeline/
      <YYYY>/<album>/               an album that is in no event
        main-jpg -> ../../../../../albums/<YYYY>/<album>/main-jpg
        main-vid -> …
      <YYYY>/<event>/               an event that is in no other
        <album>/…                   each of its albums, as above
        <nested event>/…            each of its events, recursively
        gps-tracks/<track> -> …     the tracks its albums link to
    eras/
      <thread>/<era>/
        <YYYY>/…                    its albums and events, as in the timeline
        <first date> - <period>/…   those of a titled period, instead of by year
    themes/
      <category>/…/<theme>/<YYYY>/…   its albums and events, as in the timeline
      People/By person/<name>/<YYYY>/…  those of a person, with no collection
      People/By group/<name>/<YYYY>/…   those of a group of people, likewise
      People/By group member/<name>/<YYYY>/…  those with anyone of the group
    events/
      1-day/<event>/…               every event, nested ones included
      2-to-6-days/<event>/…
      7-days-or-more/<event>/…
    selections/
      <selection>/
        images/<album> - <media source> - <file>.jpg
        videos/<album> - <media source> - <file>.mov
        <YYYY>/…                    its albums and events, as in the timeline
  private/
    (the same)
```

- **Albums** link each media source's `<name>-jpg/` and `<name>-vid/` that
  exists: JPEGs rather than `<name>-img/`, since every viewer opens them.
- **Years and periods** go by the first day, as an era's members do, so an album
  is never split. An event without a date, which is one without albums, would go
  under `undated/`.
- **Names inside an event** leave out the album's series when it is the event's
  title. The albums left with the name of another entry, on a filesystem that
  ignores case, get the next free part numbers of their day, or keep their full
  name when they have a part: two links in one place refuse the whole refresh.
- **A person** has the albums whose `people.yaml` names them, and a group of
  people those that name enough of its people. An event is shown whole when
  every album it holds is theirs, nested ones included. This is
  worked out on each refresh, rather than kept as a theme for each person:
  hundreds of directories would only repeat what the albums say.
- **A selection of a collection** is also in the collection's directory,
  wherever that is: beside an event's albums, beside the years of an era or a
  theme, or inside the directory of a period.
- **The GPS tracks of an event** are those that the `recorded` list of its own
  albums links to, by the ID of the track or of a recording; those of a nested
  event are inside it. Each is in the half its album is in, and in both when a
  public and a private album link to it. A link that leads nowhere is left out:
  `gallery check` reports it.
- **Images and videos** of a selection are linked file by file from
  `<name>-jpg/` and `<name>-vid/`, matched by the media source's own key rule
  (image number for iOS, stem for std). The link name carries the album and the
  media source, so two albums' `IMG_0001.jpg` do not collide. An ID that
  resolves to a key with no file links nothing.
- **Visibility** is decided for each album at each place: private when the album
  or an event that holds it is, directly or not, or when the era or theme it is
  shown in is. The private half has the same paths, so it holds only the private
  albums of a public event. A selection's file goes by the selection and its
  album.
- **The albums of events that contain each other** are shown as if they were in
  no event.

`gallery/browsable/layout.py` decides the places from names and metadata alone;
`gallery/browsable/refresh.py` reads the gallery and writes the links.

#### Why photree does not run on Windows itself

This tree needs symlinks, which Windows does not let every user create, and
nothing else there does the same job. That is the main reason why Windows users
run photree in WSL2:
[ADR-001](architecture-decision-record.md#adr-001--support-windows-through-wsl2-and-not-natively)
has the alternatives, and what else a native version would take.

## Processes

### Finding the gallery and the link mode

A command that needs a gallery takes `--gallery-dir`, which must hold
`.photree/gallery.yaml` (no fallback), or walks up from the current directory
to the first directory that does. Without one it exits, suggesting
`photree gallery init`.

#### Link modes

The link mode decides how a browsable file refers to its archive file:

| Mode | Made with | Notes |
|---|---|---|
| `hardlink` | `os.link` | No extra space; survives moving the album. Fails across filesystems with an error suggesting `symlink`: photree never falls back to another mode |
| `symlink` | a relative symlink | No extra space; works across filesystems |
| `copy` | `shutil.copy` | Independent files, for destinations that hold neither |

Refresh and import resolve it per album: the `--link-mode` option where the
command has one (the import commands), otherwise the `link-mode` of the
`gallery.yaml` found by walking up from the album, otherwise `hardlink`. A batch
resolves it for each album separately. The browsable check detects the mode a
file was actually made with, and a refresh rebuilds a directory built with
another mode, so changing `link-mode` rebuilds every browsable directory on the
next refresh. A file that is a link to its archive file is trusted without
reading it.

Export resolves its own link mode, used only to rebuild the `all` layout's
browsable directories inside the share: see [Export](#export).

### Album import

`album import` and `albums import` fill an album from its staging entries,
`to-import-{ios,std}-<media source>`, one per media source the album receives
(an album may have several, such as `to-import-ios-main/` and
`to-import-std-nelu/`).

1. **Validate everything.** Every staging entry of every album is
   [validated before anything is copied](#plan-then-validate-then-write): the
   album name (light check, with collisions against the other albums being
   imported, the album's sibling directories and, inside a gallery, every album
   of the gallery, in `album/importer/naming_gate.py`), the media source name
   (one staged for one type while the album holds the other type's archive under
   that name, or staged for both types), the archive collisions (an incoming iOS
   image number already in the archive's original or edit dirs, an incoming std
   stem already there, ignoring case), and the per-type rules below. Any problem
   refuses the whole import.
2. **Copy each entry into its archive**, [through a staging
   area](#copy-into-a-staging-area-then-rename-each-file-in): all of the entry's
   files arrive, or none.
3. **Consume the staging entry**: remove what was imported from it.
4. **Refresh derived data** once, for the whole album.

A photo the archive already holds is an archive collision. When every file the
import would copy for the colliding keys is already in the archive under its
name, byte for byte, there is nothing new to import: the photos were staged
again. The refusal then names the
staged entries to remove. Any other collision is either a new edit, which
[`--replace`](#replacing-edits) brings in, or another photo, to import into
another media source. photree deletes no staged file itself. A non-dry run first
deletes the `import-in-progress/` copies a killed run left.

#### Replacing edits

`album import --replace` imports over photos the archive already holds
(`album/importer/replacement.py`), for one edited again after its import. For
each of them:

- **Every original the archive holds has to come back byte for byte**, or the
  whole import is refused: a camera reuses its file numbers, so another original
  means that it may be another photo. That also refuses a photo whose original
  `album fix-exif` changed since. Originals never leave the archive.
- **The edits become the incoming ones.** An edit with no new version (the photo
  was reverted) is removed. An original's sidecar is only replaced by a new
  version of itself.
- **Files that did not change stay where they are**, so a photo staged again
  unchanged is only removed from staging.

The files about to be replaced are listed first, and are all a `--dry-run`
shows. They move aside into `import-in-progress/replaced/` while the new ones
move in, and back if that fails. The key does not change, so the refresh keeps
the photo's media ID. The import marks the browsable directories it affects for
rebuild, since the refresh only looks for missing files and would not see a
new edit under the old name.

#### iOS selection

For an iOS media source, the staging entry is a **selection**: a list of
filenames that photree matches, by image number, against a macOS Image Capture
directory. Only the names matter; two forms can be combined:

- **`to-import-ios-<name>/`**: files exported from Apple Photos. Their content
  is never read.
- **`to-import-ios-<name>.csv`**: one filename per row, no header. Only the
  first column is read, whitespace is stripped, blank rows are skipped and a
  byte order mark is ignored. A header row would be read as a filename, and
  refused. A CSV that is not UTF-8, or not valid CSV, refuses the import,
  naming the file and the line.

Both are merged, deduplicated by image number (the directory entry wins). The
list can come from Apple Photos, a phone, a script or an LLM: anything that
produces filenames.

Matching:

- **Image numbers** are every digit of the filename (`IMG_0410.HEIC` → `0410`).
  Only Image Capture files starting with `IMG_` are indexed.
- **The selection entry's extension** says whether it is an image or a video;
  any other extension (`.AAE`, `.txt`) matches nothing.
- **Each number's files are classified** as originals, and renders (`IMG_E*`
  media and `IMG_O*` sidecars).
- **Two files of one capture are taken as one**, with a warning: an original
  DNG with one HEIC, HEIF or JPEG (a RAW and its processed image) keeps the
  DNG, and an edit saved as both HEIC and JPEG keeps the HEIC. Formats are
  compared, not capture times, so the plan depends on the file names alone. An
  unrelated photo that happens to share a DNG's number is therefore also taken
  for its processed image: only EXIF capture times could tell the two apart.
- **A Live Photo** is an image whose number also has a video original; the
  video goes into `orig-img/` beside it.

Refused, since importing would pick a file at random or lose one:

| Problem | Typical cause |
|---|---|
| no original for the number | a typo, a photo not yet downloaded |
| several originals, other than a capture's pair | a number reused by the camera counter, an AirDropped JPG next to an iPhone HEIC |
| several renders, or several Live Photo videos | the same |
| a render sidecar with no render | an incomplete export |

A missing `.AAE` sidecar is only a warning: the photo imports without its edit
history.

After the copy, every directory entry and CSV row whose number was imported is
removed, including the second half of a Live Photo export (`IMG_0410.HEIC` and
`IMG_0410.MOV`). The directory is removed once only hidden files are left in
it. The CSV is deleted once empty, otherwise
[rewritten through a temporary file](#write-a-temporary-file-then-rename-it-over-the-original)
with its remaining rows, sorted, first column only. A selection entry left for
a number that was imported makes the import exit 1.

#### Std staging

For a std media source, the files themselves are imported. The staging
directory holds `orig/` and, optionally, `edit/`; their files go into the
archive's `orig-{img,vid}/` and `edit-{img,vid}/` by extension, matched across
`orig/` and `edit/` by stem. Refused:

- **anything the import would not copy**: a file that is neither an image nor a
  video, a subdirectory, or an entry beside `orig/` and `edit/`, so the user
  moves it out instead of losing it;
- **two files of one folder with the same stem**, images and videos compared
  together, ignoring case;
- **an edit with no original** of the same stem and kind, compared exactly,
  case included: the browsable directory would leave it out and
  `album fix --rm-orphan` would delete it, possibly the only copy of the photo.
  `album check` reports such an edit in an existing archive.

After the copy, the copied files are removed from the staging directory, then
`orig/`, `edit/` and the staging directory once only hidden files are left.

##### Why std stems are compared ignoring case

On a case-insensitive filesystem, the macOS default, `Photo.HEIC` becomes
`Photo.jpg` in the JPEG directory: the same file as a copied `photo.jpg`.

### Gallery import

`gallery import` (one album) and `gallery import-all` (a batch) copy albums
filled outside the gallery into `albums/YYYY/<album>/`.

1. **Validate the batch** before anything is written: each album's name, its
   date collisions against the batch and the albums the gallery will hold
   afterwards, the presence of a media source, duplicate IDs within the batch,
   and a source whose ID several gallery albums share (which of them it would
   replace cannot be told). Any problem refuses the
   whole run.
2. **Decide what each album is**, new or already imported, by its ID, then by
   its target name (below).
3. **Place each album**: a new one is
   [built hidden and renamed into place](#build-hidden-then-rename-into-place)
   (`.photree/staging/import/<album>`); with `--reimport`, an imported one is
   [swapped](#swap-with-the-old-copy-moved-aside). Derived data is refreshed in
   the hidden copy, before the rename. A new album with a series is then listed
   in its event, created if needed (see
   [domain.md — From a Series to an Event](./domain.md#from-a-series-to-an-event)).
   `--event`, `--event-activity`, `--selection` and `--activity` replace or add
   to this. The events are chosen with the plan, so a dry run lists them.
   Listing the album is part of importing it: a failure undoes both. Activities
   are added to `curated/activities.yaml` as new lines, so its comments stay; a
   file laid out so that they cannot be is refused.
4. **Check** each placed album with the full check, then
   [refresh the gallery](#refreshing-the-gallery-after-a-command), once
   for the batch.

An album whose placement fails is reported and the batch carries on; the
command exits 1. So does an album whose derived data partly failed (a JPEG
conversion, a face detection): it is placed, reported as failed, and not
checked.

#### Already imported?

Albums made by `album import` or `album init` carry an ID, and gallery import
keeps it, so a source and its gallery copy share their ID:

1. **By ID**: the source's ID is in the gallery. This also follows a renamed
   source: on reimport, the gallery album moves to the new name, unless another
   album holds it. A name that differs only in case, or in how an accent is
   encoded, is the album's own directory on macOS, and is taken over the same
   way.
2. **By target name**, for a source without an ID (an album assembled by hand):
   `albums/YYYY/<name>/` exists. Any directory counts, even one that is not an
   album.

Without `--reimport`, an imported album is compared with its gallery copy, in
both directions and as [a reimport does](#reimport): byte by byte, leaving out
the browsable and JPEG directories, hidden files, and the recordings
[staged in the source](#recordings-staged-in-an-album). When they hold the same
files, it is skipped with a warning, and a run whose only non-imports are skips
exits 0. When they do not, the whole run is refused, dry runs included, and the
files are listed: skipping would leave the user believing that the gallery has
what the source holds. `import-all --skip-imported` skips imported albums
without reading them, and says that it did not compare them. `--reimport` on a
new album is a normal import.

#### Reimport

The gallery copy's `album.yaml`, `media-ids/` and `curated/` are kept;
everything else in its `.photree/` (`cache/`, `needs-rebuild/`) is dropped.
`curated/` holds the files a person wrote about the album, which nothing can
rebuild, so photree copies every file there as it is, whatever its name. A file
only the source has is kept too. The source's media is copied into the hidden
`.photree/staging/reimport/<album>`, the kept metadata restored over it (the
source's own, when the gallery copy has none), and derived data rebuilt: media
IDs keep the UUID of every surviving key, drop removed keys, and give new keys
fresh UUIDs. The result is swapped in.

Everything the gallery copy gained since the first import would go with it, so
before anything is written, each file of the gallery copy is compared with the
source (`gallery/importing/reimport_loss.py`), leaving out the browsable and
JPEG directories and hidden files. The whole run is refused, dry runs included,
when a file:

- is **not in the source**, and would be deleted: a photo imported straight into
  the gallery album, a note;
- has **another content in the source**, compared byte by byte, and would be
  replaced: a date fixed with `fix-exif` in the gallery.

The refusal lists every such file. `--force` lists them as a warning and
proceeds. A reimport that only adds files, or brings back ones removed from the
gallery copy, needs no `--force`.

Refused even with `--reimport --force` (the **clobber guard**):

- the target name holds a different album (the source's ID differs from the
  copy's);
- the source has an ID and the target holds a directory without `album.yaml`:
  it is not the source's copy, and replacing it would delete what it holds;
- the source was matched by ID and renamed, and another album already holds
  the new name.

Each of these would delete another album's or the user's files. A different
album's metadata would also survive the reimport, leaving this source's photos
under that album's ID.

An ID-less source cannot be told apart from what it replaces, so `--reimport`
proceeds.

UUIDs survive a reimport only while the keys do: a re-export from Image Capture
that renumbers the files gives every item a new UUID, and breaks the collection
references to them.

### Album refresh

`album refresh` (and `albums refresh`, and the album step of `gallery refresh`)
brings an album's derived data up to date. It runs five steps in order, each
skipped when its check finds it fresh, each forced by an option:

| Step | Rebuilt when | Forced by |
|---|---|---|
| 1. Browsable dirs (`<name>-img/`, `<name>-vid/`) | a file is missing, extra, or linked with another link mode; or the dir is marked for rebuild | `--refresh-browsable` (also rebuilds the JPEGs) |
| 2. JPEG dirs (`<name>-jpg/`) | a JPEG is missing or extra; the dir is marked for rebuild; or step 1 rebuilt the source's `<name>-img/` | `--refresh-jpeg` |
| 3. Media IDs | `media-ids` is out of sync with the archive | (none) |
| 4. EXIF cache | per file: new, or its mtime changed | `--refresh-exif-cache` |
| 5. Face detection | per image: new, its mtime changed, or the model changed | `--redetect-faces`, `--refresh-face-thumbs` |

Before step 1, the markers of directories no media source owns are dropped.

- **Step 2 follows step 1** because the JPEG check compares names only: it
  cannot see an image whose content changed under the same name.
- **Steps 1 to 3 are decided before any runs** (`plan_album_refresh`), and a
  `--dry-run` stops at that plan. Steps 4 and 5 always run, choosing their
  files as they go: the rebuilds before them change the mtimes they compare.
- **Steps 4 and 5 compare mtimes per file**, unlike the check commands, which
  trust the EXIF cache: a refresh is where correctness is bought, a check where
  speed matters.
- **A directory without `album.yaml` is refused**: it is not an album.
- **A failed JPEG conversion or face detection** fails the album: the command
  reports it and exits 1. The image is retried on the next refresh.

### Refreshing the gallery after a command

The commands that change albums, and `collection init`,
`collection metadata set` and the collection imports, end by refreshing the
gallery holding them (`photree/clihelpers/gallery_refresh.py`), with the cycle
`gallery refresh` runs (`run_gallery_refresh`), limited to the albums that
changed. After the albums come the gallery's own steps, each built from the ones
before:

1. face clustering, when the gallery has `faces-enabled`;
2. the GPS tracks: the recordings staged in the albums are filed among them,
   then each track is read and named;
3. the collections;
4. `browsable/`.

The first step that fails stops the refresh and exits 1. A recording that cannot
be filed, or a track that cannot be read, stops nothing, and exits 1 at the end.

- **Which gallery**: the one found by walking up from each changed album or
  collection, when it is under the gallery's `albums/` or `collections/`. An
  album being filled elsewhere in the gallery's directory is not part of it yet.
  A batch refreshes each gallery once, even when some of its albums failed.
- **The changed albums first**: a command that changes media without refreshing
  the album (`fix --rm-upstream`, `fix --rm-orphan`, `fix-ios`, `fix-exif`,
  `mv-media`, `rm-media`, `split`, `merge`) has the album refreshed before the
  gallery, and
  needs the programs of a refresh for it. The gallery's other albums are not
  refreshed. A new ID, a rename or a face detection leaves the album's derived
  data alone, so its files are not touched.
- **`fix-exif` rebuilds** the browsable and JPEG directories of the album: it
  rewrites the originals in place, and the JPEG check compares names only.
- **Nothing changed, nothing refreshed**: a fix that finds nothing to fix, and a
  dry run, which says what it would refresh.
- **Not after `gallery cluster-faces`**, which changes no album: the refresh
  would cluster again at the threshold of `gallery.yaml`, undoing `--threshold`.
  Nor after `gallery metadata set`: its settings apply at the next refresh.
- **Albums outside a gallery** are refreshed after `split` and `merge` only,
  which leave albums whose EXIF cache no longer matches their dates and photos.
  There is then no gallery step.
- **A failed refresh** exits 1 and says that the command's changes were made.
  The gallery's checks (date collisions, leftovers, duplicate IDs) can stop it
  for a reason unrelated to the command.
- **`--no-gallery-refresh`** skips it all and prints the command to run later.

### Collection refresh

After the albums, the faces and the GPS tracks, a gallery refresh checks the
collections, dates the events, and fills the eras and the themes
(`photree/collection/refresh/`). It never changes what an event or a selection
lists, nor renames an album. Everything is planned before the first change, and
a dry run reports the plan.

#### Scan

Reads every album and collection. The refresh stops before changing anything
on:

- an album name that does not parse, or, once all parse, two albums whose dates
  collide;
- an album without a readable `album.yaml`, or a collection without a readable
  `collection.yaml`;
- a collection name that breaks the
  [naming rules](./domain.md#collection-naming);
- a collection outside the directories of the
  [kinds](./domain.md#collection).

#### Keeping the events of one album

The refresh first plans the events with `follows-album` in their
`collection.yaml` (`collection/refresh/album_events.py`). It groups the albums
that need one by the name it would have, then finds the event that lists one of
them already: that one keeps its ID, and takes the group's name and albums. A
group without one gets a new event, and an event that followed an album left
without a group is removed.

One that no longer looks like the event of an album, with an activity, a nested
event or albums of several names, loses the flag. So does one to remove that a
collection lists, that a selection is of, or whose directory holds a file of the
user's.

The removals come first, then the renames, then the events to save, so an event
can take the name that another leaves.

#### Dating the events

Each event is named after the narrowest date that covers its albums and its
nested events, computed from the innermost events outwards
(`collection/events/dates.py`). It moves when its start year changes, leaving
the old year directory empty. An event without an album in the gallery keeps its
name.

The refresh stops, with nothing renamed, on:

- an album or an event that several events list;
- an event that contains itself;
- a name that would be over 255 bytes with its new date;
- a new name that is taken, by a directory the plan does not itself move away or
  by another event of the plan. Directories are compared rather than names, so
  a case-only rename (`Trip` to `trip`) does not collide with itself on a
  case-insensitive filesystem.

Each rename goes through the gallery's staging area,
`.photree/staging/moving/<id>/<name>`, so two events can swap names. The renames
are made all or none: a failed one rolls back those already done, and lists any
directory it could not put back. The eras, the themes and the `browsable/` step
are then not run.

#### Naming and filling the eras

Each era is named after the years from its first period to its last
(`compute_era_date` in `collection/eras/members.py`). Its rename is refused on a
name too long or taken, and made in the same all-or-none batch as those of the
events.

Each era lists the albums in no event and the events in no other event whose
first day is in one of its periods, sorted by that day
(`collection/eras/members.py`). The events are taken with the dates the previous
step gives them, so one refresh is enough. The `collection.yaml` of an era is
written only when its lists change.

An era without a thread or a period stops the refresh before anything changes.
When an era cannot be saved, the refresh stops there, says what it changed, and
the next one finishes.

#### Filling the themes

The directories of the theme categories that are missing are created first, even
when no theme needs them.

The filter of each theme is applied to the activities of every album and event
(`collection/themes/`). An event has those written in it, and matches
too when each album in it, those of its nested events included, has one that the
filter looks for: this is worked out anew each time and written nowhere. What
the filter matches is saved in `matched`, apart from the lists that the user
fills in other collections. What the theme shows inside an event that matched is
left out of `matched`.

The rules are in `collection/themes/query/`, which reads no file:

- `conditions.py` has a class for each condition of a filter, with what it asks
  of an album and what it asks of an event;
- `exclusions.py` has what a filter leaves out;
- `evaluation.py` puts them together: each condition has to be met, and nothing
  may exclude the album or the event;
- `facts.py` has what they look at, which `collection/themes/loading.py` reads
  from the albums.

The activities of an album are the `type` of each entry of the `activities` of
its `curated/activities.yaml`, and those of each GPS track, or recording, that
its `recorded` list links to (`album/gps_links.py`). The `activities` of
the track's metadata, when it has that key, replace what its recordings say.

The regions of a filter are those of `.photree/curated/regions.geojson`
(`collection/themes/regions.py`): a `FeatureCollection` of `Polygon` and
`MultiPolygon` features whose `properties` have an `id` and a `title`. The box
of each album ([Album bounds](#album-bounds)) is widened by a thousandth of a
degree, since that of one photo has no area, then clipped by the polygons. The
share of its area inside them is what counts.

The eras of a filter are worked out from their periods, not read from the lists
saved in them, so a period that changes moves the theme in the same refresh.

How many people were in an album (`album/crowd.py`) is read only when a
filter asks for it: the length of its `people.yaml`, or the most faces one image
has in its [face data](#face-detection), whichever is more. A face counts when
the detector is sure enough of it and it is wide enough not to be someone far
behind. A gallery without face data goes by the names alone.

A filter names its groups, and who is in them is read from
`.photree/curated/people-groups.yaml` at each refresh. Only the `people.yaml` of
an album says who was there: a face has no name until the user gives it one.

The activities are read only when a theme has a filter, since that is one file
per album and per track. One that cannot be read counts as having none, and
`gallery check` reports it.

#### Why the lists are saved

They could be computed each time they are read. Saved, they can be read without
photree, and every command that counts, checks or renders the members of a
collection treats an era or a theme as any other.

### Refreshing the `browsable/` tree

The last step of a gallery refresh
[rebuilds `browsable/`](#rebuild-what-is-derived) from scratch:

1. **Read and plan everything.** The step stops before deleting anything on: an
   album or collection whose metadata cannot be read, a `people.yaml` or
   `people-groups.yaml` that is invalid, an album name that does not parse, two
   albums or two collections sharing an ID (a copied directory: only one could
   be rendered), or two different targets claiming one link name (two albums
   with one name in one place). A member listed twice is linked once. A member
   ID that no longer resolves is left out and reported as a warning.
2. **Check `browsable/` holds only directories and symlinks**, so a file a user
   saved there by mistake is never deleted.
3. **Build the new tree out of sight, then
   [swap it in](#keep-reads-working-during-a-write).** A write that fails leaves
   the old tree in place.

Events that contain each other are left out, the rest of the tree is built, and
the command reports them and exits 1. A dry run reports them the same way.

### Face detection

Faces are found per album during refresh and import
([album refresh](#album-refresh), step 5), with
[InsightFace](https://github.com/deepinsight/insightface), and grouped across
the gallery by [face clustering](#face-clustering). A gallery with
`faces-enabled: false` skips both; `album detect-faces`, `albums detect-faces`
and `gallery cluster-faces` run whatever it says, since the user asked for them
by name.

#### The model

InsightFace downloads its models from a GitHub release tag that can move, and
checks no hash. photree downloads the `buffalo_l` archive itself, the first time
a face is to be detected, from the URL and sha256 pinned in
`photree/album/derived/faces/model.py`:

- **The archive is verified before it is extracted** into
  `~/.insightface/models/<name>/`; a mismatch stops the run with both hashes
  and installs nothing. A `.photree-sha256` file in the extracted directory
  records the verified hash, so later runs skip the check. An archive already in
  `~/.insightface/models/` is reused when its hash matches.
- **A download that cannot connect, gets an HTTP error, or receives nothing for
  60 seconds** stops the run, naming the URL and the cause. In a batch, the
  failure is remembered: every later album fails with it, without downloading
  again.
- **Moving to a new archive** means downloading it, reviewing it and pinning
  its `shasum -a 256`.

#### Per image

Detection runs on a thumbnail, not the original, since OpenCV cannot read HEIC
or DNG: the [image engine](#image-engines) resizes each image of `orig-img/`
(videos are never scanned) to 1600 pixels on its longest side, never enlarging
it, into `.photree/cache/faces/<name>-thumbs/`. The thumbnails are made in
parallel, then each is analyzed in turn:

1. **RetinaFace** finds each face: its bounding box, a detection score, and 5
   landmarks (eyes, nose, mouth corners). It looks at the thumbnail fitted in a
   square of 1280 pixels.
2. **ArcFace** turns each face into a 512-dimensional, L2-normalized embedding:
   faces of one person give nearby vectors.

The sizes are what tells the faces of a group photo apart. At 640 pixels for
both, the usual values, the faces at the back are a few pixels wide: some are
missed, and the embedding of many of the others is like nobody's. Larger ones
take about as long as making the thumbnail, and find little more.

InsightFace runs on `CoreMLExecutionProvider` where it is available (Apple
silicon), falling back to the CPU. Boxes and landmarks are in thumbnail pixels;
the original's and the thumbnail's sizes are stored to scale them.

Only the detection and recognition models of `buffalo_l` are loaded. Face data
written before photree stored the detector's keypoints holds 5 contour points
instead, until its images are detected again; nothing reads the landmarks yet.

`--redetect-faces` (`--redetect` on the standalone commands) detects every image
again, reusing the thumbnails. `--refresh-face-thumbs` (`--refresh-thumbs`)
regenerates every thumbnail from its original, then detects every image again.
A model change does both. A thumbnail or detection failure on one image is
recorded and retried on the next refresh; any other exception is a bug, and
propagates. Thumbnails of removed images are deleted.

The thumbnails are kept, at about 0.4 MB each, so that detecting again does not
convert every original.

#### Album face data

Per media source, `.photree/cache/faces/` holds `<name>.npz` (the faces),
`<name>.yaml` (what was processed) and `<name>-thumbs/`. `album refresh` deletes
those of a media source the album no longer has, since the gallery clusters
every `.npz` file it finds.

`.npz` arrays, one row per face:

| Array | Shape | Dtype | Description |
|---|---|---|---|
| `keys` | `(N,)` | unicode (`<U…`) | media key of the face's image |
| `face_indices` | `(N,)` | int32 | index of the face within its image |
| `det_scores` | `(N,)` | float32 | detection confidence |
| `bboxes` | `(N, 4)` | float32 | `[x1, y1, x2, y2]` |
| `landmarks` | `(N, 5, 2)` | float32 | the 5 landmarks |
| `embeddings` | `(N, 512)` | float32 | ArcFace embeddings |

Processing state:

```yaml
model-name: buffalo_l
model-version: "1.1"
processed-keys:
  "0410":
    mtime: 1712345678.123
    file-name: IMG_0410.HEIC
    face-count: 2
    orig-width: 4032
    orig-height: 3024
    thumb-width: 1600
    thumb-height: 1200
```

A face data or state file that exists but cannot be read is an error, never
read as absent; `--redetect-faces` replaces it without reading it.

##### Why the `.npz` is read with pickling disabled

Unpickling a crafted file runs its code, and an album can arrive from anywhere.
Older photree saved `keys` as an object array, which only unpickling reads:
such a file is never loaded. `album check` reports it, and the next refresh
detects every image of the source again.

### Face clustering

Clustering groups the faces of every album of the gallery by person. It runs in
`gallery refresh` after the album refresh,
[after a command that changes albums](#refreshing-the-gallery-after-a-command),
and in `gallery cluster-faces`, in `.photree/faces/`:

| File | Holds |
|---|---|
| `face-index.faiss` | a FAISS `IndexFlatIP` of every embedding |
| `face-manifest.yaml` | which album, media source and face each index row is |
| `clusters.yaml` | each cluster's UUID and member rows, and the threshold used |
| `album-checksums.yaml` | the checksum of each album `.npz` already ingested |

The four files are
[replaced together](#keep-reads-working-during-a-write). A read of several of
them that sees the directory replaced meanwhile starts again
(`common.replacement.read_whole`).

#### Full or incremental

| Situation | What runs |
|---|---|
| Only new albums or media sources (no checksum recorded for them) | **Incremental**: each new face joins the cluster of its nearest existing face when it lies within the threshold, otherwise starts a cluster of its own |
| An ingested album changed (its `.npz` checksum differs), or was removed | **Full** re-cluster |
| The threshold differs from the one `clusters.yaml` records | **Full** |
| No clusters yet, or clusters empty while checksums record data | **Full**, so new faces group with each other |
| The four files disagree (an interrupted save, an older photree) | **Full** |
| `--redetect-faces` or `--refresh-face-thumbs` (`gallery refresh`), `--redetect` or `--refresh-thumbs` (`cluster-faces`) | **Full** |

A new source with no faces records only its checksum. A full re-cluster reloads
every album's `.npz` and rebuilds the index; removing every face leaves an empty
index, never the old rows. `--dry-run` reports which mode would run and how many
new faces it would add, writing nothing.

`gallery cluster-faces --threshold` overrides the threshold for that run, and
`clusters.yaml` records it: the next `gallery refresh` sees `gallery.yaml`'s
threshold differ and re-clusters back at it.

#### The algorithm

Agglomerative clustering, cosine distance, average linkage:

```python
AgglomerativeClustering(
    n_clusters=None,
    metric="cosine",
    linkage="average",
    distance_threshold=0.45,  # face-cluster-threshold
)
```

Above 10,000 faces, a sparse k-nearest-neighbour connectivity matrix (k = 50,
from FAISS) keeps memory at O(N·k) instead of O(N²).

`IndexFlatIP` is an exact inner-product search: on L2-normalized embeddings,
inner product is cosine similarity, and at a personal library's scale exact
search is fast enough that an approximate index would only add error.

#### Cluster UUIDs

Each cluster gets a UUID v7 when created. A full re-cluster keeps them by
matching medoids (each cluster's face nearest its normalized centroid): a new
cluster inherits the UUID of the old cluster whose medoid is nearest, within the
threshold. Each old UUID goes to one new cluster at most; a new cluster whose
nearest old one is taken inherits the next nearest still within the threshold.

### Checks

photree validates albums at two levels.

**The light check** reads only names and `album.yaml`, so it is fast enough to
gate anything that reorganizes the gallery:

- each album name: it is [normalized](./domain.md#normalized-names), it parses,
  its dates and ranges are real, its tags, part number and spacing are
  canonical, and it is [portable](./domain.md#portable-names). An album outside
  any gallery is checked against the text rules alone;
- each media source name, before `album import` for those staged, and in the
  full check: it is portable;
- date collisions: non-private single-day albums on one date that their part
  numbers do not tell apart (one has none, or two share one).

It runs before `gallery refresh` changes anything, before `gallery import`
(collisions against the gallery as it will be), and before `album import`
(collisions against the batch and the album's sibling directories). An album
filled outside the gallery cannot see the gallery's albums, so a collision with
one of them is only caught by `gallery import`.

**The full check** adds what needs the files. It runs in `album check`,
`albums check`, `gallery check`, and after `gallery import`:

- the directory structure;
- the album ID and `media-ids`, in sync with the archive;
- per media source: browsable dirs consistent with the archive, JPEGs complete,
  duplicates;
- [EXIF date matching](#exif-date-matching);
- the EXIF cache and face data: present for each media source once the cache
  exists, model version, legacy `.npz` files;
- across albums: date collisions with sibling albums (`album check`), and
  duplicate album and media IDs (`albums check`, `gallery check` only);
- the [unfinished command](#the-command-log), or what a discarded one
  [left hidden](#refuse-while-an-album-or-a-collection-is-hidden).

A browsable file linked to its archive file is trusted. A copied one is compared
by size, and, unless `--no-checksum`, byte by byte with `filecmp`, which stops
at the first difference; nothing is stored. `--no-check-exif-date-match` skips
EXIF reading, and `--no-check-naming` skips the name checks, EXIF date matching
included.

#### EXIF date matching

The full check compares each file's capture time, from `<name>-jpg/` and
`<name>-vid/`, with the album date (`album/check/exif_date.py`, on top of
`dates.py`). Every range excludes its end:

| Album date | Each file must fall in | Also |
|---|---|---|
| Single day (`YYYY-MM-DD`) | `[date, date + 2 days)`: the next day allows for time zones and midnight | at least one file on the date itself, unless the part is above 01 |
| Range (`YYYY-MM-DD--YYYY-MM-DD`) | `[start, end + 1 day)` | |
| Month or year (`YYYY-MM`, `YYYY`) | `[start, end + 1 day)`: `2024` is Jan 1 2024 to Jan 1 2025 | |

Files without a readable timestamp are skipped, and an album where none has one
skips the match. A mismatch is a warning, but the check commands treat it as
fatal unless `--no-fatal-exif-date-match` is given; the check after
`gallery import` never fails on it.

Timestamps come from the first tag present and parsable, in this order:

1. `CreationDate`: QuickTime, with a time zone. First, because an edited iOS
   video's `CreateDate` (`IMG_E*.MOV`) is when the edit was rendered, in UTC.
2. `DateTimeOriginal`: EXIF, on photos; absent from QuickTime files.
3. `CreateDate`: the fallback for either.

Timestamps are compared as naive wall-clock times: an offset (on
`CreationDate`) is parsed and dropped, so photos and videos compare alike.

#### EXIF cache

Reading every file with exiftool is the slowest part of a check, so refresh
caches the timestamps and GPS positions, per media source, in
`.photree/cache/exif/<name>.yaml`:

```yaml
version: 3
files:
  main-jpg/IMG_0410:
    mtime: 1721008370.5
    file-name: main-jpg/IMG_0410.jpg
    timestamp: "2024-07-14T14:32:50"
    latitude: 51.31813           # decimal degrees
    longitude: -116.15549
  main-vid/IMG_0115:
    mtime: 1721010622.3
    file-name: main-vid/IMG_0115.MOV
    timestamp: null              # no timestamp found
    latitude: null               # not located
    longitude: null
```

Entries are keyed by browsable directory and stem, so `clip.jpg` and `clip.mp4`
do not collide, and store the album-relative path.

- **Refresh** re-reads a file that is new or whose mtime changed, prunes files
  that are gone, and rebuilds a cache without the current `version`.
  `--refresh-exif-cache` re-reads everything, replacing a corrupt cache without
  reading it. It deletes the cache of
  a media source the album no longer has.
- **Checks** use the cache only when every media source has a current one, and
  then **trust it without comparing mtimes**: a file edited since the last
  refresh is checked against its old timestamp. Otherwise they read every file
  with exiftool. Either way, the date match runs only when exiftool is
  installed. `check --refresh-exif-cache` first refreshes the cache,
  comparing mtimes, which revalidates it.
- **`list-albums` and `albums list`** sum up a current cache: first and last
  capture time, median position, and the distance to the farthest located file.
  Without one, they leave those values out and say so on standard error.
- **A cache directory without a file for some media source** fails the check:
  the cache is stale.
- A cache file that exists but cannot be read is an error, never read as absent.

#### Album bounds

Asking where every album of a gallery was would mean reading every EXIF cache,
which is one entry per photo. So once a refresh has brought that cache up to
date, it saves the box around the located files in `.photree/cache/bounds.yaml`
(`album/derived/bounds.py`):

```yaml
south: 51.31813              # decimal degrees, null when nothing is located
west: -116.2261              # above east when the box crosses the 180th meridian
north: 51.36402
east: -116.15549
```

One position in twenty is left out at each end of both axes: a phone just
switched on may believe that it is still elsewhere. The file is written again
only when the EXIF cache changes, or when it is missing or cannot be read.

The `areas` of the album's `curated/location.yaml`, when it has any, are used in
its place: each has a `south`, `west`, `north` and `east`.

### Export

`album export`, `albums export` and `gallery export` copy albums to a **share
directory** marked by a `.photree-share` file, shaped by an album layout and a
share layout ([domain.md — Exporting](./domain.md#exporting)). An export mirrors
the album: running it again brings the share up to date.

1. **Plan every copy**: the files the album layout exports, plus `.photree/`
   without `cache/`, `needs-rebuild/`, `curated/` and dotfiles. `curated/` can
   tell what a share should not, such as where a friend lives. A directory under
   `--dir` that holds no album is exported whole, whatever the layout.
2. **Find stale files**: those in the album's target directory that this export
   would not write (media deleted since, a layout no longer exported).
3. **Remove the stale files**, then empty directories.
4. **Copy each file** with `shutil.copy2`, after unlinking the destination, so a
   link an earlier export left is replaced, never written through to the file
   it points to.
5. **`all` layout**: rebuild `<name>-img/` and `<name>-vid/` inside the share
   from the exported archive, Live Photo videos included, with the export's link
   mode. The exported album then passes `album check`.

Stale files go before the copies because step 5 rebuilds from the exported
archive, which must no longer hold deleted media.

A batch refuses albums that would share a target directory (compared ignoring
case, for case-insensitive volumes): exporting either would delete the other's
files as stale. A per-album filesystem error is reported and the batch carries
on.

The export's link mode is the `--link-mode` option, then the export profile's,
then `hardlink`; `gallery.yaml` is not read, since the share is not part of the
gallery. The `albums` share layout, which reproduces the gallery's
`albums/YYYY/` tree, requires the `all` album layout, which exports complete
albums; the settings are checked before anything is written.

### Renaming albums from a CSV

`albums rename-from-csv` and `gallery rename-from-csv` rename albums from a CSV
of `id`, `series`, `title` and `location` (other columns ignored, a missing one
refused):

- **Only the series, title and location can change**; the date, part and tags
  are kept from the current name. Fields are compared after NFC normalization,
  so macOS's decomposed names do not read as changes.
- **The new name must parse back to the same fields**, or the row is refused: a
  title `Paris @ Night` would read back as a location, and `A - B` as a series.
- **The new name is [normalized](./domain.md#normalized-names)**, so a CSV
  edited in a spreadsheet, which likes curly quotes, gives names that pass the
  checks.
- **Swaps, chains and case-only renames are allowed**: collisions are checked
  against the final names.

Every album first moves to `<root>/.photree/staging/renaming/<n>/<album>`, then
to its target, so a swap never meets its own target; *root* is the album's
gallery, or its parent outside any gallery. An error or Ctrl-C rolls back every
move done and lists any album it could not put back, with where it belongs.

### Normalizing names

`gallery fix --normalize-names` renames the albums and the collections of a
gallery to their [normalized names](./domain.md#normalized-names), in one run of
the same machinery: all of them, or none when two would get one name or a name
would be over 255 bytes.

`albums fix --normalize-names` renames only the albums it is given, each with
the rules of its gallery. Neither combines with the other fixes, which work on
the paths the albums had before.

### Renaming a collection

`gallery rename-collection` changes the title of a collection and keeps the
rest of its name. With `--rename-albums`, it also renames the albums that an
event or its nested events list, when their series is the event's old title. An
album with another series was not named after this event, and keeps it.

The renames are one run of the machinery above: all of them, or none. A refresh
never does this by itself, since it would edit the names of albums.

### Renaming an activity

`gallery rename-activity` gives an activity another name in the albums, the
events, the GPS tracks and the filters of the themes, or merges it into one in
use: what has both keeps one. The albums' files are edited line by line, so
their comments stay. It refuses, before any change:

- **an activity that a recording of a GPS track has**: the recording would still
  say it;
- **a merge that makes a filter look for an activity and leave it out** at once;
- **an album whose `activities.yaml` is laid out** so that no line can be
  changed alone.

### Changing one period of an era

`collection period add`, `set` and `remove` change one period, named by its
title or dates, and leave the others as they are. A selection of a period names
it by its title, so a new title is also written in those selections, and a
period that a selection is of cannot be removed. The last period stays: an era
has at least one. Periods that would overlap are refused.

### People and their groups

The gallery's `people.yaml` and `people-groups.yaml` are the user's, so the
`gallery people` commands add, change or remove lines as text, and keep the
comments. Someone is given by ID, name or nickname; a name goes before a
nickname, and one that several people share is refused.

Which albums are a person's or a group's is worked out on each refresh, and
never written down: see [the `browsable/` tree](#the-browsable-tree).

### Suggestions

The `gallery list-*-suggestions` commands print guesses. No check fails on them,
and nothing applies them by itself (`photree/gallery/suggestions/`).

| Command | Suggests | Leaves out |
|---|---|---|
| `list-name-suggestions` | one spelling for a series, title or place written several ways, the most common; the ending most albums give a place; a look at a title that holds its location | what `--normalize-names` fixes, and a place whose endings show that it is the name of several |
| `list-event-suggestions` | the shortest event that holds the dates of an album, or of a shorter event, that is in none | what is dated by a month or a year alone |
| `list-metadata-suggestions` | activities for an album with none, its GPS tracks' counted as its own; a kind for an album of 7 days or more that has none written | an album dated by a month or a year alone, for the kind |
| `list-theme-suggestions` | the albums and events with one of the theme's `suggestions.words` in their series, title or location, as whole words, without regard to case or accents | what the theme shows already or the user declined, and what is inside an event suggested |

An event that a refresh keeps for a single album is never suggested: the album
is, in its place.

### Copying curated files out and back

`gallery curated export` writes a directory laid out as the gallery is, with the
`.photree/curated/` and the `album.yaml` of each album that has curated files.
`gallery curated import` finds each album again by the ID in that `album.yaml`,
so a rename on either side does no harm. Without `--overwrite`, a file that the
gallery has in another version refuses the whole import: it may have been edited
there since. A file only the gallery has stays.

### Statistics

`album stats`, `albums stats` and `gallery stats` read the files' sizes and
count:

- **On-disk sizes count a hardlinked file once**, for the first directory that
  holds it, the archive first. The apparent size counts every link.
- **A picture or a video counts once**, whatever its variants, by key from the
  archive, or from the browsable directory when there is no archive.
- **An album counts for the year its name starts with**, even when it ends in
  another. A name that does not parse stops the command.

### iOS fixes

`album fix-ios` repairs the archives of iOS media sources
(`photree/album/fix/ios/`). Everything is planned before any file is touched,
and in this order, each step leaving out the files the ones before delete:

1. `--rm-orphan-sidecar` deletes the `.AAE` files without a media file;
2. `--prefer-higher-quality-when-dups` keeps one format per image number
   ([Format priority](#format-priority));
3. one of `--rm-miscategorized`, `--rm-miscategorized-safe` and
   `--mv-miscategorized` deals with the edits in `orig-*/` and the originals in
   `edit-*/`. A move that would overwrite a file refuses the run.

### Collection import

`collection import` adds members to a collection from its `to-import/`
directory and `to-import.csv` (`entry,date`), merged. Each entry is classified
as an album or collection ID, an album directory name, or a media filename. A
media filename is matched by key in every album of the gallery:

- **One match**: imported. A date hint outside the album's date range warns.
- **Several**: the date hint keeps the candidates whose album date range
  contains it; without a hint the entry is ambiguous, and refused.
- **Two entries resolving to one item** are a duplicate, and refused.
- **What the collection may not hold** is refused, before anything is written: a
  member its kind does not hold, one that another event lists, or an event that
  already contains the target (or the target itself). An era takes no import at
  all, since a refresh would replace what it added, nor does a theme, which its
  filter fills ([why](./domain.md#why-nothing-is-added-to-a-theme-by-hand)). In
  a `collections import` batch, each collection sees what the ones before it
  added, so two events cannot take one album, nor list each other, in one run.

The date hint comes from the staged file's EXIF for `to-import/`, and from the
`date` column for the CSV. Entries are deduplicated on the value and the date
hint together.

#### Why the date hint is part of the deduplication

Two different photos often share a filename across albums (`IMG_0001.jpg`).
Deduplicating on the name alone dropped the second row, and then deleted the CSV
as fully imported.

### Moving and removing media

`album mv-media` moves media items, with all their variants, from one album to
the media source of the same name in another. It refuses when that source has
the other type there, or has one of the items already:

- **It reads both albums' `media-ids` before moving any file**, and refuses
  when either cannot be read.
- **It is all or nothing**: when a file fails to move or the run is
  interrupted, every file already moved goes back
  ([move back on failure](#move-back-on-failure)).
- **The moved IDs follow the files** into the destination's `media-ids`, so
  collections that reference them still resolve. They are written once every
  file has arrived, the destination's first: a run killed between the two
  writes leaves the IDs in both files, and the source's next refresh drops them.

`album rm-media` removes items with all their variants. Both commands refuse a
path that matches no file, and treat a Live Photo's video as part of its image.

### Splitting an album

`album split` plans from the archive, then moves files
(`photree/album/regroup/split.py`):

- **What it counts**: images and videos of the media source chosen, by key. A
  Live Photo is one item, and edits and sidecars do not count.
- **Capture times come from the originals**, read with `exiftool` in one run,
  and only when the album is over the maximum. The EXIF cache is not used: it
  may be missing or out of date outside a refresh.
- **Even sizes**: it finds the fewest albums that hold everything, then the
  lowest maximum that needs no more of them. 81 photos give 41 and 40, not 80
  and a lone one.
- **A photo with no capture time** stays beside the one before it by key,
  usually the previous shot, with a warning. When no counted photo has one, the
  split is refused.
- **A time outside the dates of a longer album** counts as the nearest day of
  the album, with a warning:
  [the name holds the date](./domain.md#why-the-name-not-exif-holds-the-date).
- **The other media sources follow**: an album takes their photos from its first
  counted photo, or the start of that photo's day when cutting between days, up
  to the start of the next album.

The album is renamed to the first of the new ones, and the photos of the others
move out of it with all their variants and media IDs. A file with no original
stays in the first. Each new album gets a copy of the files in
`.photree/curated/`: what a person wrote about the whole holds for each part. A
part number or a name that another album has is refused.

### Merging albums

`albums merge` moves the files of each album into the first one listed, then
deletes it (`photree/album/regroup/merge.py`). It has no `--dir`, so that no
album is merged because of where it is. It refuses, before any change:

- **a media item or a file name that two of the albums hold**, ignoring case.
  iOS numbers start over after 9999, so the same number may be another photo;
- **a file that belongs to no media source** in an album it would delete, but
  for those macOS writes (`.DS_Store`, `._*`);
- **a file in the `.photree/curated/`** of an album it would delete, unless the
  first album holds the same one: nothing can rebuild it;
- **private albums with public ones**, albums of different galleries, and a
  media source that is iOS in one and std in another.

**Browsable directories are marked for rebuild** when one album had to rebuild
its own, or has none while another does. Without the mark, `fix --rm-upstream`
would take the missing files for
[deletions](#carrying-deletions-back-to-the-archive) and delete their originals.

Both commands also rewrite the events and themes that list the albums, and leave
the eras to the refresh. Every collection is read before the first change, so
one that cannot be read stops the command.

### Carrying deletions back to the archive

`album fix --rm-upstream` deletes from the archive each item the user deleted
from a browsable directory (`<name>-img/`, `<name>-jpg/` or `<name>-vid/`),
with all its variants. Those directories are its only signal, and a directory
that was never generated, such as `<name>-jpg/` after `--skip-heic-to-jpeg`,
looks exactly like one whose every file was deleted: taking it at face value
once wiped a whole archive. So every media source is planned before anything
is deleted, and a refusal leaves the album untouched:

- **A missing browsable directory is never a signal**: its source is reported
  as skipped.
- **An empty `<name>-jpg/` is skipped too**, as is one holding none of the
  JPEGs it should, unless `--force` is given: it is derived, and created empty
  when conversion is skipped.
- **A plan that would delete every item of an archive is refused** unless
  `--force` is given, such as after emptying `<name>-img/`.
- **A [marked](#mark-a-directory-while-it-has-to-be-rebuilt) directory
  refuses the run, even with `--force`**: its gaps are files refresh never
  wrote, and `--force` only vouches for the user's own deletions.

A browsable directory is compared with the archive by item key, never by file
name. An edit added or moved since the last refresh renames the item's
browsable file, so a directory older than the archive still holds every item
the user kept, and must not read as deletions.

### Format priority

When one key exists in several image formats (an iOS capture's pair, or std
files), the browsable directory takes the DNG, then the HEIC; between the other
formats (HEIF, JPEG, PNG) it takes the first by file name.
`album fix-ios --prefer-higher-quality-when-dups` deletes the others only for
keys that have a DNG or a HEIC.

## Image Engines

Converting a HEIC or DNG photo takes a program or a library that reads it, and
no one of them fits every system. An `ImageEngine`
(`photree/imageengine/engine.py`) hides which:

| Engine | Used on | Made of |
|---|---|---|
| `sips` | macOS | the program that comes with macOS |
| `pillow` | every other system | Pillow, with pillow-heif for HEIC and rawpy (LibRaw) for DNG |

`local_image_engine` picks it from the system, and no option changes it:

- **`sips` on macOS**, though the other works there too: it keeps the HDR gain
  curve, reads every DNG that Apple's cameras write, and needs no download.
- **The libraries of `pillow` are dependencies under an environment marker**
  (`sys_platform != 'darwin'`), so a Mac does not install them. An extra would
  leave every user on Linux to find out about it from a failed import. The `dev`
  group has them on every system, so that the tests on a Mac run both engines.
- **Not pi-heif**, the build of pillow-heif without the GPL encoder: it is no
  longer maintained, and its last release has a known vulnerability.

### What is made of a DNG

The `pillow` engine takes the first of these that it can:

1. **The JPEG preview in the file, when it is full size**, or for a thumbnail,
   as large as needed. The camera made it, so it is closer to what `sips` makes
   than the raw data developed by LibRaw: on a ProRAW photo of an iPhone 12 Pro,
   the mean difference was 6 levels out of 255, against 19.
2. **The raw data**, developed by LibRaw. A DJI drone, for one, puts a preview
   960 pixels wide in a photo of 4032.
3. **Nothing**: the image is unsupported. LibRaw cannot read raw data compressed
   with JPEG XL, which iPhones write since the iPhone 16 Pro, but their photos
   have a full-size preview.

### Images an engine does not support

An engine raises `UnsupportedImageError` for an image that it cannot read though
nothing is wrong with it, and `ImageEngineError` for a damaged one. A damaged
image fails the refresh. An unsupported one does not: a later refresh could do
no better on the same machine.

- **The album records it**, with the engine and the versions of its libraries:
  in the marker of `<name>-jpg/`, and in `cache/faces/<name>.unsupported.yaml`
  when its faces could not be looked for.

  ```text
  .photree/needs-rebuild/main-jpg
    engine: pillow 13.0.0, pillow-heif 1.9.0, rawpy 0.28.0
    files: [IMG_0003.DNG]
  ```

- **The same engine does not try it again**, until the file changes. Another one
  does: the gallery moved to a Mac, or a library was upgraded.

- **The JPEG it had is kept** when the directory is rebuilt, since this machine
  could not make it again.

- **`album fix --rm-upstream` refuses the directory**, as any marked one. The
  missing JPEG would otherwise read as one the user deleted, and its original
  would be deleted, also later and on another machine.

- **The commands that refresh albums list it** at the end, and the checks warn.
  Both read what the album records (`photree/album/derived/unsupported.py`).

## External Commands

### System dependencies

photree runs two external programs, and only `exiftool` outside macOS:

| Program | Used for |
|---|---|
| `sips` (macOS) | JPEG conversion, face detection thumbnails |
| `exiftool` | reading and writing capture timestamps |

`photree/common/sysdeps.py` declares them, with their purpose and install hint;
`photree/clihelpers/sysdeps.py` turns them into the CLI gate.

**The gate runs before the first change.** A missing program is a property of
the machine, not of an album, so failing per album would only repeat the same
failure, after some albums had been written. The gate prints a line per program,
install instructions for what is missing, and exits 1 having changed nothing.
Which ones are required follows the [image engine](#image-engines): the table
names `sips`, which the engine of the other systems does not run. Every lookup
(the gate, the import preflight, each exiftool session) uses the command
runtime's `which` (`photree/clihelpers/runtime.py`), so they agree on what is
installed.

| Command | Requires |
|---|---|
| `album import`, `albums import` | `sips`, `exiftool` (`sips` not with `--skip-heic-to-jpeg`) |
| `album import-check`, `albums import-check` | `sips`, `exiftool` |
| `gallery import`, `gallery import-all` | `sips`, `exiftool` |
| `album refresh`, `albums refresh`, `gallery refresh` | `sips`, `exiftool` |
| `collection import`, `collections import` | `exiftool` |
| `album detect-faces`, `albums detect-faces` | `sips` |
| `album check`, `albums check`, `gallery check` | `exiftool` with `--refresh-exif-cache`, otherwise nothing |
| `gallery cluster-faces` | `sips`; `exiftool` too with `--redetect` / `--refresh-thumbs` |
| `album fix-exif` | `exiftool`; `sips` too for an album in a gallery |
| `album mv-media`, `album rm-media`; `fix --rm-*` and `fix-ios` at every scope | `sips`, `exiftool` for an album in a gallery, not with `--no-gallery-refresh` |
| `album split` | `exiftool`; `sips` too, not with `--no-gallery-refresh` |
| `albums merge` | `sips`, `exiftool`, not with `--no-gallery-refresh` |
| `check system` | reports the image engine and the programs a refresh needs, exits 1 if one is missing |

The check commands need `exiftool` only to refresh the cache: EXIF date matching
is optional there, and prints a "skipped" line without it.

**Defense in depth:** `common.exif.get_metadata` raises
`MissingSystemDependencyError` when it has to start exiftool on a machine that
has none, where PyExifTool would raise a bare `FileNotFoundError` that reads
like a missing photo. The CLI entry point prints the same install instructions
for it, so a path the gate does not cover still fails legibly.

#### Why exiftool, through PyExifTool

PyExifTool keeps one exiftool process running (`-stay_open`), so a gallery-wide
check does not start one per album.

- **Not Pillow with pillow_heif**: Pillow reads no video metadata, so a second
  library (pymediainfo, ffprobe) would be needed for the videos; its per-file
  Python overhead is no faster than exiftool's batch mode, which reads headers
  without decoding pixels; and it needs a plugin per format.
- **Not a pure-Python EXIF reader** (exifread, plum): they read JPEG and TIFF
  families, not videos.

### Commands photree runs

Every external command, with its exact arguments. Paths are passed as
arguments, never through a shell.

| Command                                                                              | Purpose                                                                                                                 |
| ------------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------- |
| `sips -s format jpeg <src> --out <dst>`                                              | Convert a HEIC, HEIF or DNG image to JPEG for `<name>-jpg/`                                                             |
| `sips -s format jpeg --resampleHeightWidthMax 1600 <src> --out <dst>`                 | Make a face detection thumbnail                                                                                         |
| `sips -g pixelWidth -g pixelHeight <path>`                                           | Read an image's size, to scale face boxes                                                                               |
| `sips -s format heic <src> --out <dst>` | Make the HEIC photos of the demo data (`photree demo seed`), and nothing else |
| `exiftool -stay_open True -@ - -common_args -G -n` (started by PyExifTool)           | Read capture timestamps during refresh and checks, one process for the whole run                                        |
| `exiftool -json -<tag>… -@ -`                                                        | Read each file's timestamp for `fix-exif`'s plan                                                                        |
| `exiftool -json -a -G1 -DateTimeOriginal -CreateDate -ModifyDate -CreationDate -@ -` | Read every copy of each date tag, by group, to plan a `fix-exif` shift                                                  |
| `exiftool -@ - -common_args -q -overwrite_original_in_place`                         | Write `fix-exif`'s plan: one `-execute` block per file with its absolute values, `-echo3` reporting each file's outcome |

exiftool reads its file list from an argfile on stdin (`-@ -`), one absolute
path per line in `#[CSTR]` form, so no number of files exceeds the OS argument
limit, no file name reads as an option, and a newline in a name survives.

`fix-exif` plans each file's new values, then writes them as absolute values,
never as a relative `+=`: writing the same plan twice gives the same result.
It writes `DateTimeOriginal`, `CreateDate`, `ModifyDate` and `CreationDate`; a
shift moves every copy of each tag (EXIF, XMP, QuickTime) from its own value,
keeping its time zone and subseconds, and leaves a value it cannot parse
alone. It writes in place, keeping each file's inode,
so browsable files hardlinked to the archive see the new dates at once; the
converted JPEGs in `<name>-jpg/` do not, and `album refresh
--refresh-browsable` regenerates them. exiftool carries on past a file it
cannot write: the command lists the files it wrote, then only those that
failed, with exiftool's diagnostics and the command to re-run on them alone,
and exits 1. Files with no date tag are left out. When exiftool's per-file
report cannot be matched to the files, every file is reported as failed, and a
shift's advice is to check the dates with `--dry-run` first, since some may
already be shifted.

### Parallelism

Albums are processed one at a time; within an album, image conversions and face
thumbnails run on a thread pool (`photree/common/parallelism.py`) sized by the
runtime's CPU count. Threads are enough, since the work happens in `sips`
subprocesses, or in C libraries that release the interpreter's lock. Callbacks
such as progress updates run on the worker threads, so they must be thread-safe.
