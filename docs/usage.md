# Usage

How to do each thing with photree, from a new gallery to an export, one task at
a time. For what photree can do, see [features.md](./features.md); for every
command and option, the [CLI reference](./cli-reference.md); for what the words
mean, [domain.md](./domain.md).

<!-- toc -->
**On this page**

- [Installation](#installation)
- [Configuration](#configuration)
  - [Config file location](#config-file-location)
  - [Config file format](#config-file-format)
- [Gallery](#gallery)
  - [Initialize Gallery](#initialize-gallery)
  - [Import Media into an Album](#import-media-into-an-album)
  - [Import Albums into Gallery](#import-albums-into-gallery)
  - [Check Albums](#check-albums)
  - [Normalize Names](#normalize-names)
  - [Split and Merge Albums](#split-and-merge-albums)
  - [Delete Photos You Do Not Want](#delete-photos-you-do-not-want)
  - [Correct Wrong Dates](#correct-wrong-dates)
  - [Move Photos to Another Album](#move-photos-to-another-album)
  - [Repair an iPhone Album](#repair-an-iphone-album)
  - [Say What an Album Is Of](#say-what-an-album-is-of)
  - [Say Who Was There](#say-who-was-there)
  - [Edit and Back Up Curated Files](#edit-and-back-up-curated-files)
  - [Keep GPS Tracks](#keep-gps-tracks)
  - [Find and Group Faces](#find-and-group-faces)
  - [See How Much Space It Takes](#see-how-much-space-it-takes)
  - [One Command at a Time](#one-command-at-a-time)
  - [Finish or Undo an Interrupted Command](#finish-or-undo-an-interrupted-command)
  - [Collections](#collections)
  - [Export Albums](#export-albums)
<!-- tocstop -->

## Installation

See [Installation instructions](./installation.md)

## Configuration

photree uses a TOML config file for default settings. The config file is
optional — all values can be overridden via CLI flags.

### Config file location

photree searches for `config.toml` in these directories, in order:

1. `$XDG_CONFIG_HOME/photree/config.toml` (typically
   `~/.config/photree/config.toml`)
2. Platform user config dir (macOS:
   `~/Library/Application Support/photree/config.toml`)
3. Platform site config dir (macOS:
   `/Library/Application Support/photree/config.toml`)

The first file found is used. The commands that read it (`import`,
`import-check` and `export`, under `album` and `albums`, and `gallery export`)
also take `--config <path>` to use a specific file.

### Config file format

```toml
[importer]
# Directory where macOS Image Capture saves imported files
# \u2019 is the Unicode right single quotation mark (') used by macOS in device names.
# A regular ASCII apostrophe (') won't match the actual directory name.
image-capture-dir = "~/Pictures/Jane\u2019s iPhone"

[exporter.profiles.mega]
share-dir = "~/MEGAsync/to-share"
share-layout = "flat"
album-layout = "browsable-jpg"
link-mode = "hardlink"

# Space-efficient archival backup (originals only, organized by month).
# link-mode is unused by the archive layout (no browsable dirs are rebuilt).
[exporter.profiles.mega-backup]
share-dir = "~/MEGAsync/backup"
share-layout = "by-month"
album-layout = "archive"
```

## Gallery

Most operations (check, fix, stats, export) are available in three flavours:

- **`photree gallery <op>`** — operates on all albums within an initialized
  gallery (resolved from cwd or `--gallery-dir`). This is the recommended way to
  manage albums.
- **`photree album <op>`** — operates on a single album directory.
- **`photree albums <op>`** — batch variant that scans a directory (`--dir`) or
  accepts explicit album directories (`--album-dir`, repeatable). Does not
  require a gallery.

**The gallery follows its albums.** A command that changes albums or collections
filed in a gallery (an import, a fix, a move, a rename, a new collection) ends
by refreshing that gallery: face clusters, collections and `browsable/`. So
photos can be imported straight into an album of the gallery, in as many runs as
needed. For a series of small edits, skip the refresh and run it once at the
end:

```bash
photree album rm-media -a albums/2024/... main-jpg/IMG_0410.jpg --no-gallery-refresh
photree album rm-media -a albums/2024/... main-jpg/IMG_0411.jpg --no-gallery-refresh
photree gallery refresh
```

A command that changes an album's files refreshes the album first, which brings
back a photo deleted from a browsable directory unless
`album fix --rm-upstream` has carried the deletion to the archive. Run that
first.

When the gallery itself has a problem, such as two albums with the same date,
the command says that its own changes were made and that only the gallery
refresh failed, and exits 1. Fix the problem and run `photree gallery refresh`.

This document covers the `gallery` commands and the Image Capture import
workflow. See the [CLI Reference](./cli-reference.md) for the full `album` and
`albums` variants.

### Initialize Gallery

Initializes gallery-level metadata in the current (or specified) directory.
Creates a `.photree/gallery.yaml` file that applies to all albums underneath.

```bash
# Initialize with default settings (hardlink)
photree gallery init

# Initialize with symlink mode
photree gallery init --link-mode symlink

# Initialize a specific directory
photree gallery init -g ~/Pictures/albums
```

The `link-mode` setting in `gallery.yaml` decides how `refresh` and `import`
build the browsable directories of the gallery's albums; the import commands'
`--link-mode` overrides it. Export does not read it: its link mode comes from
`--link-mode` or the export profile.

See [internals.md](./internals.md) for the gallery metadata format and
resolution rules.

### Import Media into an Album

Imports media into an album's media sources from per-source staging
directories named `to-import-{ios,std}-<media-source>`. A single album can
carry several — one per media source, iOS or std — and one `album import` run
processes them all. See [domain.md](./domain.md#importing) for the concepts
(media sources, selections, Image Capture variants) and
[internals.md](./internals.md) for the album layout.

**Workflow:**

1. Create the album directory
2. Stage the media to import (see the two source types below)
3. Run `photree album import` from the album directory

**iOS sources — `to-import-ios-<name>/` (+ optional `.csv`):**

An iOS source is a *selection*: a list of filenames photree matches by image
number against the macOS Image Capture directory. The file contents don't
matter, only the names. Two forms, which may be combined:

- **`to-import-ios-<name>/` directory** — export from Apple Photos into this
  subfolder. The most common workflow: Photos is convenient for curating a
  selection, and the exported files provide the filename list.
- **`to-import-ios-<name>.csv`** — a one-column file (no header) with one
  filename per row (e.g. `IMG_0410.HEIC`). Useful when the selection is
  generated programmatically (a script, AppleScript, an LLM, a phone app).

**std sources — `to-import-std-<name>/`:**

A std (non-iOS) source imports the files themselves — no selection list, no
Image Capture directory. Place your files under `orig/` (and optionally
`edit/`); they are copied into `std-<name>/` split by extension. Each file in
`edit/` needs its original, under the same stem, in `orig/`: the import refuses
an edit without one. The staging directory is removed on success, so the import
refuses one holding anything else (another file type, a subdirectory): move
those out first.

```bash
# Import all staged media for a single album
photree album import -a "2024-06-15 - Summer Vacation"

# Import staged media for all albums under a directory, at any depth
photree albums import -d ~/Pictures/albums

# Dry run to preview what would happen
photree album import -n
```

**Photos edited again after their import.** Stage them again and add
`--replace`: their edits are replaced by the new ones, and they keep their
media IDs, so collections still find them. For an iOS source, download the new
versions with Image Capture first. For a std source, stage the original in
`orig/` next to the new edit. A photo whose original changed is refused, since
it may be another photo with the same number.

```bash
# See which files would be replaced, then replace them
photree album import --replace -n
photree album import --replace
```

The Image Capture source directory (needed only when an iOS source is present)
is resolved in this order:

1. `--source` / `-s` flag (explicit)
2. `importer.image-capture-dir` from the config file
3. Default: `~/Pictures/iPhone`

See
[internals.md — Album Import](./internals.md#album-import)
for the full details.

### Import Albums into Gallery

Imports an existing album directory into the gallery's `albums/YYYY/` structure.
Automatically generates a missing album ID, refreshes browsable directories
and JPEGs, and runs integrity checks.

```bash
# Import a single album into the gallery (resolved from cwd)
photree gallery import -a "2024-06-15 - Summer Vacation"

# Import into a specific gallery
photree gallery import -a "2024-06-15 - Summer Vacation" -g ~/Pictures/gallery

# Batch import multiple albums
photree gallery import-all -d ~/Pictures/incoming-albums
photree gallery import-all -a album1 -a album2 -g ~/Pictures/gallery

# Dry run
photree gallery import -a "2024-06-15 - Summer Vacation" -n
```

The gallery directory is resolved in this order:

1. `--gallery-dir` / `-g` flag (explicit)
2. Walk up from cwd looking for `.photree/gallery.yaml`

**Validation gate.** Before anything is copied, every album is validated
(naming, cross-album date collisions, and the presence of a media source).
If any album fails, nothing is imported. When a name is only
[not normalized](./domain.md#normalized-names), such as `Banff -> Jasper`, the
error shows the normalized one; add `--normalize-names` to import under it:

```bash
photree gallery import -a "2024-06-15 - Banff -> Jasper" --normalize-names
```

**A series puts a new album in an event.** Importing
`2024-07-14 - Trip to Lisbon - Old town` adds it to the event "Trip to Lisbon"
of those days, or creates it. The import lists the events first, and so does
`--dry-run`. See
[domain.md — From a Series to an Event](./domain.md#from-a-series-to-an-event).

**Say what the new albums belong to** as you import them:

```bash
# Into an event, made if needed, inside another one
photree gallery import-all -d ~/Desktop/exports --event "Iceland/Glacier days"

# Into a trip, which the themes that look for "trip" then show
photree gallery import-all -d ~/Desktop/exports --event Iceland --event-activity trip

# Into an event given by its ID, whatever its dates
photree gallery list-collections | grep -A 1 Iceland
photree gallery import -a "2024-09-01 - Ice cave" \
  --event collection_CGfDJFYCKgz6rNJ9eFo1i

# With an activity, which themes look for, and into a selection
photree gallery import -a "2024-06-15 - Bow Lake" \
  --activity canoeing --selection "To show the club"
```

`--event` takes titles without a date, or IDs, and wins over the series. The
import then lists the themes whose words the new names have. See
[domain.md — Saying It on Import](./domain.md#saying-it-on-import).

**Already imported albums are skipped, if nothing changed.** An album is
"already imported" when its ID is already in the gallery (the normal case —
`album import` and `album init` assign an ID that import preserves), or, as a
fallback for an ID-less source, when its target directory name already exists.
It is then compared with its gallery copy, file by file:

- **Same content**: it is skipped with a warning, and the other albums are
  imported. A run that only skips still exits 0.
- **Another content**, in the source or in the gallery: nothing is imported, and
  the files that differ are listed. Use `--reimport` for that album, or
  `--skip-imported` to import only the albums the gallery does not have.

```bash
# Import the new albums; leave the others as they are, without comparing them
photree gallery import-all -d ~/Pictures/incoming-albums --skip-imported
```

**Re-importing after the source changed.** Use `--reimport` to replace an
already-imported album's media with the current source while preserving its
`.photree/` metadata (the album ID and per-media-id UUIDs, so collection
membership and identity survive):

```bash
# Replace media of already-imported albums, keeping their identity
photree gallery import -a "2024-06-15 - Summer Vacation" --reimport
photree gallery import-all -d ~/Pictures/incoming-albums --reimport
```

`--reimport` rebuilds derived data (browsable dirs, JPEGs, EXIF cache, faces),
re-syncs media IDs (surviving keys keep their UUID, removed keys are pruned,
new keys get fresh UUIDs), and swaps the result into place atomically — the
existing copy is left untouched if anything fails. On a not-yet-imported
album, `--reimport` behaves like a normal import.

`--reimport` is refused when it would lose something: a file the gallery album
has and the source does not (photos you imported straight into it), or one whose
content differs (dates you fixed there). The files are listed; copy the ones you
want into the source, or add `--force` to lose them:

```bash
photree gallery import -a "2024-06-15 - Summer Vacation" --reimport --force
```

If the target name is already occupied by a *different* album (a different
ID), the import is refused even with `--reimport --force`; rename the source
first.

> **Note:** media-id UUIDs are preserved only when the source's keys (iOS
> image numbers, std filename stems) are stable. A re-export that renumbers
> files produces new keys, so their UUIDs rotate and collection references to
> those media items break.

### Check Albums

Validates all albums in the gallery. photree uses two validation levels:

- **Light check** (naming only) — validates album directory names and date
  collisions. Used automatically as a gate before `gallery refresh`,
  `gallery import`, `album import` and `albums import`.
- **Full check** — includes structure, integrity (copied browsable files are
  compared with the archive byte by byte), EXIF dates,
  cross-album collision detection, and what an interrupted run left behind: what
  needs fixing (a directory a refresh did not finish rebuilding, a command that
  did not finish, an album or a collection left hidden in `.photree/staging/`)
  is an error, and a temporary file, safe to delete, is a warning. Used by the
  `check` commands below.

Use `--no-checksum` or `--no-check-exif-date-match` to skip expensive
operations. See
[internals.md — Checks](./internals.md#checks)
for details.

```bash
# Check all gallery albums (resolved from cwd)
photree gallery check

# Check a specific gallery
photree gallery check -g ~/Pictures/gallery

# Compare copied files by size only, for faster checks
photree gallery check --no-checksum

# Treat warnings as errors
photree gallery check -W
```

### Normalize Names

Every name is written one way: see
[domain.md — Normalized Names](./domain.md#normalized-names). Add your own
replacements to the gallery, then rename what they change:

```bash
# Words, in any part of a name
photree gallery metadata set --name-replacement "National Park=NP"

# Places, in locations only
photree gallery metadata set --location-replacement "Alberta=AB"

# Remove one
photree gallery metadata set --name-replacement "National Park="

# See the new names, then apply them
photree gallery fix --normalize-names --dry-run
photree gallery fix --normalize-names
```

photree also compares the names with each other and lists those worth a look. To
apply the suggestions you agree with, remove the other rows from the CSV:

```bash
photree gallery list-name-suggestions
photree gallery list-name-suggestions --output csv --file names.csv
photree gallery rename-from-csv names.csv
```

### Split and Merge Albums

Split an album that holds too many photos, for instance to share it on Facebook,
which accepts 80 in one album:

```bash
# See what would be done, then split into albums of at most 80
photree album split -a "2024-07-14 - Hiking" -n
photree album split -a "2024-07-14 - Hiking"

# Another maximum
photree album split -a "2024-07-14 - Hiking" --max-media 200

# Count another media source than main, or all of them together
photree album split -a "2024-07-14 - Hiking" --media-source nelu
photree album split -a "2024-07-14 - Hiking" --all-media-sources
```

An album of one day becomes `2024-07-14 - 01 - Hiking`,
`2024-07-14 - 02 - Hiking`, and so on. A longer one is split between days, and
each new album is dated by the days it holds. When a single day is over the
maximum, a warning gives the command that splits it into parts.

To put albums together, list each one. The first one listed gives the merged
album its title, and the others are deleted once their photos have moved:

```bash
photree albums merge -a "2024-07-14 - 01 - Hiking" -a "2024-07-14 - 02 - Hiking"
```

A merge that would lose something is refused, such as two albums holding the
same photo, or a file photree does not manage in an album to delete. See
[domain.md — Splitting and Merging](./domain.md#splitting-and-merging) for the
rules on dates, parts and IDs.

Both commands then refresh the albums, and the gallery when they are in one.
`--no-gallery-refresh` skips it all, and prints the commands to run later.

### Delete Photos You Do Not Want

Delete them from a browsable directory of the album, such as `main-jpg/`, in the
Finder or any viewer. Then carry the deletions to the originals:

```bash
# See which originals would go, then delete them
photree album fix -a "2024-07-14 - Hiking" --rm-upstream -n
photree album fix -a "2024-07-14 - Hiking" --rm-upstream
```

Run it before any refresh, which would bring the photos back. It deletes the
original, the edit and the sidecar for good, and refuses to empty an archive
unless you give `--force`. To name the photos instead, whatever the browsable
directories hold:

```bash
photree album rm-media -a "2024-07-14 - Hiking" main-jpg/IMG_0410.jpg
```

### Correct Wrong Dates

A camera whose clock was wrong gives dates that `check` reports as outside the
album. `fix-exif` rewrites them in the files you name, in place. Name those of
the archive, edits included: the JPEGs of `main-jpg/` are made from them, so a
date changed only there is lost. Look at the plan first:

```bash
cd "2024-07-14 - Hiking"

# Shift by hours or days, each file from its own time
photree album fix-exif std-nelu/orig-img/* --shift-time -6 -n
photree album fix-exif std-nelu/orig-img/* --shift-time -6

# Set the day, and keep the time of each file
photree album fix-exif std-nelu/orig-img/DSC_0042.jpg --set-date 2024-07-14
```

To undo a shift, shift back by as much.

### Move Photos to Another Album

```bash
photree album mv-media -s "2024-07-14 - Hiking" -d "2024-07-15 - Lake" \
  main-jpg/IMG_0410.jpg -n
```

Every variant of the photo follows, with its ID, so the collections that list it
still find it. It goes to the media source of the same name.

### Repair an iPhone Album

When `check` reports files in the wrong directory, orphan sidecars or an image
in two formats, it prints the command that fixes each. They are options of
`fix-ios`:

```bash
photree album fix-ios -a "2024-07-14 - Hiking" --rm-orphan-sidecar -n
photree album fix-ios -a "2024-07-14 - Hiking" --mv-miscategorized -n
```

### Say What an Album Is Of

Give an album activities, for the themes to find it, and say when it is only
pictures kept together and nothing that happened:

```bash
cd "albums/2024/2024-07-14 - 01 - Canada Trip - Hiking the Rockies"

# Answer one question at a time
photree album metadata edit

# Or say it in one command
photree album metadata set --add-activity hiking
photree album metadata set --kind miscellaneous

# See it
photree album show
```

To find the albums where something may be missing, and to see what every album
has:

```bash
photree gallery list-metadata-suggestions
photree gallery list-albums --output csv --file albums.csv
```

To keep the list of activities short, look at those in use and merge the ones
that mean the same. The albums, events, GPS tracks and themes all follow:

```bash
photree gallery list-activities
photree gallery rename-activity hike hiking --dry-run
photree gallery rename-activity hike hiking
```

See [domain.md — What the User Says of an
Album](./domain.md#what-the-user-says-of-an-album) for the kinds.

### Say Who Was There

Give each person an ID, once:

```bash
photree gallery people add "Ada Lind" --nickname Addie
photree gallery people list
```

Then list the IDs of those who were there in the album's
`.photree/curated/people.yaml`:

```yaml
people:
- person: person_CGfDXY8hcYzXeZjaxPrrp  # Ada
```

`photree album show` names them, and `photree gallery check` reports an ID that
nobody has. `photree gallery refresh` then gives each person a directory with
their albums, in `browsable/public/themes/People/By person/`.

People who were often together can be a group:

```bash
# An album of the group has at least 3 of them, unless you say otherwise
photree gallery people group add "Paddling club" "Ada Lind" Bo --at-least 2

# Change who is in it, by name, nickname or ID
photree gallery people group add-people "Paddling club" Cy
photree gallery people group remove-people "Paddling club" Bo
```

They are in the gallery's `.photree/curated/people-groups.yaml`, which you may
also edit:

```yaml
groups:
- name: Paddling club
  at-least: 2 # 3 unless you say otherwise
  people:
  - person_CGfDXY8hcYzXeZjaxPrrp # Ada
  - person_CGfDXY8hcYzXeZjaxPrrq # Bo
```

```bash
# How many albums each group has
photree gallery people group list
```

A refresh, such as the one each of these commands ends with, shows the albums
where at least that many of them were, in
`browsable/public/themes/People/By group/`, and those with any of them in
`By group member/`. See [domain.md — People](./domain.md#people).

### Edit and Back Up Curated Files

The files you write about an album, such as `location.yaml`, are in its
`.photree/curated/`. [internals.md](./internals.md#curatedmetadatayaml) gives
the format of each. To back them up, or to edit many of them at once, copy them
all to a new directory, then back:

```bash
# Copy every album's curated files, with no photos
photree gallery curated export ~/curated

# Edit them, see what would change, then apply it
photree gallery curated import ~/curated --overwrite -n
photree gallery curated import ~/curated --overwrite
```

The directory is laid out as the gallery is. Each album in it keeps its
`.photree/album.yaml`, whose ID finds the album again even when it was renamed
in between. To add curated files to an album that has none, copy its
`album.yaml` beside them.

Without `--overwrite`, a file the gallery has in another version stops the
import before anything is written: it may have been edited in the gallery since
the export. Importing never deletes a curated file.

### Keep GPS Tracks

Import the recordings of your outings, as FIT, GPX, TCX, KML or KMZ files, or as
the ZIP files Garmin Connect gives:

```bash
photree gps-tracks import ~/Downloads/12345678901.zip ~/Downloads/morning.gpx
```

Each gets a directory named after what it says, and an ID:

```text
gps-tracks/2024/20240714T133000Z - hiking - 6h40 - 13.4km - 980m/
  12345678901_ACTIVITY.fit
```

You can import the same file twice: a recording the gallery has already is left
out. A planned route, whose points have no times, is refused.

When a watch had the wrong activity, or to note what an outing was, edit the
track's `.photree/gps-track.yaml`, then run `photree gps-tracks refresh`, which
renames the track:

```yaml
title: Hiking the Rockies
activities: [hiking]
```

To import the recordings of an outing with its albums, put them in a
`to-import-gps-tracks/` directory of one of them, before
`photree gallery import`:

```text
2024-07-14 - 02 - Lake trip - Hike/
  ios-main/
  to-import-gps-tracks/
    ride.fit
    hike.fit
```

They become GPS tracks, linked to that album and to those of the same series on
the same day. For an album in the gallery already, put the directory in the
gallery's album, then run `photree gallery refresh`.

To link an album to an outing by hand, write the ID in the `recorded` list of
its `.photree/curated/activities.yaml`:

```yaml
recorded:
  - gps-track: gps-track_CGfDXY8hcYzXeZjaxPrrn
```

The themes then count what the track recorded among the activities of the album.

`photree gallery check` reports a link that leads to no track. See
[domain.md — GPS Track](./domain.md#gps-track) for the naming rules.

### Find and Group Faces

photree finds the faces of each photo and groups those that look alike. A
gallery does it on every refresh and import, unless you turn it off:

```bash
# Turn it off, or on again, for the whole gallery
photree gallery metadata set --no-faces-enabled
photree gallery metadata set --faces-enabled

# Do it once, whatever the setting
photree gallery cluster-faces
```

The first run downloads the model, about 288 MB. When two people end up in one
group, a lower threshold is stricter:

```bash
photree gallery metadata set --face-cluster-threshold 0.4
photree gallery refresh
```

See
[Face Detection and Clustering](./features.md#face-detection-and-clustering).

### See How Much Space It Takes

```bash
photree gallery stats
photree album stats -a "2024-07-14 - Hiking"
```

The size on disk counts a hardlinked file once. A legend at the end explains
each column.

### One Command at a Time

photree lets one command change a gallery at a time, or an album when it is
outside any gallery. A second one is refused and names the first: run it again
once the first is done.

- **Commands that only read keep working** meanwhile: `show`, `stats`, the
  `list-*` commands and the `check` commands. A `check` also names the command
  that is running, since its changes can explain what the check finds.
- **An export, and the source of a `gallery import`, are refused** too, because
  they would copy albums that are half changed.
- **A dry run** is refused as the real run would be.

What a command leaves when it does not reach its end:

| The command | What it changed |
|---|---|
| Fails, or is stopped with Ctrl-C | Put back. In a batch, the albums already done stay done |
| Fails on one album of a batch | That album is put back, and the batch goes on |
| Is killed (`kill`, a crash, a power cut) | Left half done, until you [finish or undo it](#finish-or-undo-an-interrupted-command) |

`photree command-log show` says what is running, since when, and in which
process. If a command is stuck, press Ctrl-C where it runs. If that does not
stop it, `kill` that process, then finish or undo it.

### Finish or Undo an Interrupted Command

After a command was killed, every other command that changes the same gallery or
album refuses, names it, and prints the commands below. Run them from the
gallery or the album, or pass `--dir`:

```bash
# See which command it was
photree command-log show

# Finish it: albums already done are not done again
photree command-log resume

# Or undo all of it, albums already done included (-n lists what would be undone)
photree command-log rollback -n
photree command-log rollback
```

After a rollback, run `photree gallery refresh`, or `photree album refresh`
outside a gallery, to bring the JPEGs and the other derived files up to date.

This also works when photree was upgraded in between. When the new version
cannot resume or read what the old one started, the message gives the command
that does it with the old version.

When neither works, the message says why, such as a file that cannot be written.
Fix that and try again. If you cannot, give up on the command:

```bash
photree command-log discard --unsafe
photree gallery check
```

The files stay half changed, and other commands run again. What the command had
deleted or replaced is kept under `.photree/discarded-commands/`: copy back what
you need, then delete that directory. An album the command had moved aside is
named, with the place to move it back to, and has to be dealt with before
another command runs.

### Collections

A collection is an **event** (the albums of a trip, a wedding, a week of
skiing), an **era** (the years in a city, a job), a **theme** (what keeps coming
back, such as a sport) or a **selection** (what you pick by hand: photos,
videos, albums and events). The directory it is in says which. See
[domain.md — Collection](./domain.md#collection) for what each may hold.

**Make an event of a few albums:**

```bash
cd ~/Pictures/gallery
mkdir -p "collections/events/Iceland"
photree collection init -c "collections/events/Iceland"

# List the albums by name or ID, one per row. to-import.csv is UTF-8, with the
# header row "entry,date"
cat > "collections/events/Iceland/to-import.csv" <<'EOF'
entry,date
2024-07-14 - Hiking the Rockies,
album_CGfDJFYCKgz6rNJ9eFo1i,
EOF
photree collection import -c "collections/events/Iceland"
```

The gallery refresh that follows renames the event to the dates of its albums,
such as `collections/events/2024/2024-07-14--2024-07-28 - Iceland`. An event can
list other events the same way, by name or ID. An album, or an event, is in one
event at most.

**Find the albums an event may lack:**

```bash
# Albums and events in no event that fall within the dates of one
photree gallery list-event-suggestions
```

**Make an era:**

```bash
mkdir -p "collections/eras/Living in Lisbon"
photree collection init -c "collections/eras/Living in Lisbon" \
  --thread home --period 2019-09--2021-06 --period 2024-07--

# Change one period, by its title or dates, or add one
photree collection period set -c "collections/eras/2019-- - Living in Lisbon" \
  2024-07-- 2024-07--2025-01-15
photree collection period add -c "collections/eras/2019--2025 - Living in Lisbon" \
  "2026-03-- - Second flat"

# Change its thread, or all of its periods
photree collection metadata set -c "collections/eras/2019-- - Living in Lisbon" \
  --period "2019-09--2021-06 - First flat" --period 2024-07--2025-01-15
```

The gallery refresh that follows names it after the years of its periods, such
as `collections/eras/2019-- - Living in Lisbon`, and lists in it every album and
event that starts during one of them. A period without an end (`2024-07--`) is
for an era that still lasts. Eras of one thread (`home`, `occupation`,
`lifestyle` or `relationship`) are shown together.

**Make a theme:**

```bash
mkdir -p "collections/themes/Outdoors and sports/Canoe camping"
photree collection init -c "collections/themes/Outdoors and sports/Canoe camping" \
  --activity canoeing --activity canoe-camping

# Add or remove one activity; --activity replaces them all
photree collection metadata set -c "collections/themes/Outdoors and sports/Canoe camping" \
  --add-activity portage --remove-activity canoeing
```

The directory of `collections/themes/` it is in is its category, one of the
seven that `gallery refresh` creates there. To change it, move the theme and
refresh.

The gallery refresh that follows lists in it the albums and events with one of
the activities. Those of an album are in its `.photree/curated/activities.yaml`
and in the GPS tracks it links to. An event has its own:

```bash
# The themes that look for "trip" show this event whole
photree collection metadata set \
  -c "collections/events/2024/2024-07-14--2024-07-28 - Iceland" --activity trip
```

**Make a theme for a part of the world:** draw it in any map editor that saves
GeoJSON, and save it in the gallery as `.photree/curated/regions.geojson`. A
rough polygon does:

```json
{
  "type": "FeatureCollection",
  "features": [
    {
      "type": "Feature",
      "properties": { "id": "sintra", "title": "Sintra hills" },
      "geometry": {
        "type": "Polygon",
        "coordinates": [
          [[-9.6, 38.7], [-9.3, 38.7], [-9.3, 38.9], [-9.6, 38.9], [-9.6, 38.7]]
        ]
      }
    }
  ]
}
```

```bash
# The regions, and how many albums are in each
photree gallery list-regions

# The hikes there: with an activity and a region, both are needed
photree collection init -c "collections/themes/Outdoors and sports/Hikes in Sintra" \
  --activity hiking --region sintra

# The day hikes: those that are no part of a backpacking trip
photree collection init -c "collections/themes/Outdoors and sports/Day hikes" \
  --activity hiking --exclude-activity backpacking

# The visits to Lisbon, without the years lived there
photree collection init -c "collections/themes/Places and trips/Visits to Lisbon" \
  --region lisbon --exclude-era "collections/eras/2019--2021 - Living in Lisbon"

# The meals with family or friends: a meal, and one of the two others
photree collection init -c "collections/themes/Food and parties/Shared meals" \
  --activity meal --and-activity family-gathering --and-activity social-gathering

# The big gatherings: one of these, with at least ten people
photree collection init -c "collections/themes/Food and parties/Big gatherings" \
  --activity party --activity birthday --people-at-least 10

# The evenings with friends: one of these, with someone of the group
photree collection init -c "collections/themes/People/Paddling friends" \
  --activity meal --activity party --group "Paddling club"
```

Nothing is added to a theme by hand: give the albums and events that belong an
activity it looks for, in words of your own if needed, such as `paddling-club`.
To pick albums that have nothing else in common, make a selection.

**Find what a theme may lack:**

```bash
# Words that suggest members, and add none
photree collection metadata set -c "collections/themes/Celebrations/Christmas" \
  --suggestion-word Christmas --suggestion-word Xmas

# Albums and events with one of the words in their names, by theme, with IDs
photree gallery list-theme-suggestions

# Give those that belong an activity the theme looks for; never see the others again
photree collection decline-suggestions -c "collections/themes/Celebrations/Christmas" \
  album_CGfDJFYCKgz6rNJ9eFo1i "2024-12-02 - Christmas tree farm"
```

**Pick photos, albums and events into a selection:**

```bash
mkdir -p "collections/selections/Best of 2024"
photree collection init -c "collections/selections/Best of 2024"

# One that shows the best of an event, an era or a theme is shown inside it too;
# --of-period is for one period of an era
photree collection metadata set -c "collections/selections/Best of 2024" \
  --of "collections/eras/2019--2025 - Living in Lisbon" --of-period "First flat"

# Media filenames, albums and events; the date tells apart files of one name in
# several albums
cat > "collections/selections/Best of 2024/to-import.csv" <<'EOF'
entry,date
IMG_0410.HEIC,2024-07-14
IMG_0410.HEIC,2024-12-25
2024-07-14 - Lake,
EOF
photree collection import -c "collections/selections/Best of 2024"

# Or add an album to one while importing it
photree gallery import -a "2024-08-02 - Ridge" --selection "Best of 2024"
```

**Rename a collection:**

```bash
# The date, location and tags are kept
photree gallery rename-collection -c "collections/events/2024/2024-07 - Iceland" \
  "Around Iceland"

# Also rename the event's albums whose series is its old title
photree gallery rename-collection -c "collections/events/2024/2024-07 - Iceland" \
  "Around Iceland" --rename-albums
```

To take a member out of a collection, delete its ID from the collection's
`.photree/collection.yaml`, then run `photree gallery refresh`.

**Check collections:**

```bash
# Check a single collection
photree collection check -c my-event/ -g ~/Pictures/gallery

# Check all collections in the gallery
photree collections check

# Gallery check includes collection checks
photree gallery check
```

### Export Albums

Exports all gallery albums to a shared directory (cloud sync folders, external
volumes). The gallery is resolved like every other `gallery` command
(`--gallery-dir`, or walking up from the current directory); `--dir` /
`--album-dir` narrow the export to a subset.

```bash
# Export using a named profile
photree gallery export -p mega

# Export with explicit flags
photree gallery export --share-dir ~/MEGAsync/to-share --album-layout browsable-jpg

# Dry run: report what would be exported, without writing to the share
photree gallery export -p mega --dry-run
```

**Album layouts:**

- `browsable-jpg` (default): exports `{name}-jpg/` and `{name}-vid/` (most
  compatible formats)
- `browsable`: exports `{name}-img/`, `{name}-jpg/`, `{name}-vid/`
- `all`: exports archival directories (orig/edit), `{name}-jpg`, and `.photree/`
  metadata (excluding the derived `cache/`), and recreates browsable dirs with
  links. Album and media IDs travel with the export, so the copy is still
  recognized as the same album.
- `archive`: exports only the archive (orig/edit) plus `.photree/` metadata
  (excluding the derived `cache/`). All browsable/JPEG dirs are dropped — they
  are regenerable via `photree albums refresh`. Space-efficient for backups to
  destinations without hardlink/symlink support (e.g. MEGA).

No layout exports `.photree/curated/`, the files you wrote about an album. An
export used as a backup does not hold them: back them up with
[`gallery curated export`](#edit-and-back-up-curated-files).

**Share directory layouts:**

- `flat`: albums placed directly under the share directory
- `albums`: albums organized by year (`2024/2024-06-15 - Summer Vacation/`)
- `by-month`: albums organized by month
  (`2024-06/2024-06-15 - Summer Vacation/`); for date ranges, the start month is
  used

Two albums of one export that would land in the same directory, such as
`2023/Misc` and `2024/Misc` under the `flat` layout (names differing only in
case count as the same), are both reported as failed and neither is exported:
the second would otherwise delete the first's files as stale. Rename one of
them.

The share directory must contain a `.photree-share` sentinel file to prevent
accidental exports.

Re-exporting into the same share directory mirrors each album: files an
earlier export left there that the album no longer has (deleted media, a
directory the new album layout drops) are removed.

A typical MEGA backup profile combines `by-month` + `archive`:

```bash
photree gallery export --share-dir ~/MEGAsync/backup --share-layout by-month --album-layout archive
```

See [CLI Reference](./cli-reference.md) for full option details.
