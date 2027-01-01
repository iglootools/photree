# Features

What photree can do, by subject, for someone deciding whether it fits or looking
for the command that does something. To do it step by step, see
[usage.md](./usage.md).

<!-- toc -->
**On this page**

- [Import from macOS Image Capture](#import-from-macos-image-capture)
- [Image Conversion](#image-conversion)
- [Media Sources](#media-sources)
- [Album Naming Conventions](#album-naming-conventions)
- [Album Integrity Checks](#album-integrity-checks)
- [Linked Browsable Directories](#linked-browsable-directories)
- [Album Fixes](#album-fixes)
- [Splitting and Merging Albums](#splitting-and-merging-albums)
- [Gallery Commands](#gallery-commands)
- [Interrupted Commands](#interrupted-commands)
- [Collections](#collections)
- [GPS Tracks](#gps-tracks)
- [Face Detection and Clustering](#face-detection-and-clustering)
- [Album and Gallery Statistics](#album-and-gallery-statistics)
- [Export to Shared Directories](#export-to-shared-directories)
- [Configuration](#configuration)
- [Supported Formats](#supported-formats)
<!-- tocstop -->

## Import from macOS Image Capture

Import photos and videos from an iOS device via macOS Image Capture into an
organized album directory.

- Supports HEIC, ProRAW (DNG), JPEG, PNG images and MOV videos (including
  ProRes)
- Preserves all iOS variants: originals, edits (IMG_E\*), and AAE sidecars
  (Apple Adjustments and Edits)
- Matches selection files to Image Capture originals by numeric ID
- Builds browsable `main-img/` and `main-vid/` directories (edit if available,
  else original)
- [Converts images](#image-conversion) to JPEG for `main-jpg/`
  (sharing/web-compatible)
- Keeps one file of the format pairs Image Capture exports for one photo (a
  DNG with its HEIC or JPEG, an edit as both HEIC and JPEG), preferring DNG,
  then HEIC, and refuses any other image number holding several originals or
  edits as a collision
- Batch import across multiple albums (`albums import`)
- Import new edits over photos already imported, keeping their media IDs
  (`album import --replace`)
- Import straight into an album of a gallery, in several runs: every `album`,
  `albums` and `gallery` command that changes an album refreshes the gallery
  holding it (`--no-gallery-refresh` to skip it)
- Dry-run mode (`-n`, `--dry-run`) on every import command
- System dependencies (`exiftool`, and `sips` on macOS) are probed before a
  batch starts, so a missing binary aborts the whole run up front rather than
  failing album by album

## Image Conversion

photree converts HEIC, HEIF and DNG photos to JPEG, with the image engine of the
system it runs on. There is nothing to choose: `photree check system` shows
which one it is.

| | `sips`, on macOS | `pillow`, on Linux and WSL2 |
|---|---|---|
| HEIC, HEIF | yes | yes |
| DNG, Apple ProRAW included | yes | yes, when it has a full-size JPEG preview or LibRaw can read its raw data |
| EXIF metadata and color profile | kept | kept, but for a few DNG tags about the raw data |
| HDR gain map | partly kept | lost: the JPEG has the standard range |
| Rotated photos | rotated by their orientation tag | pixels rotated, and the tag reset |

- **DNG on Linux is best effort.** The JPEG preview that an iPhone puts in its
  ProRAW photos is used as it is. Other DNG photos are developed from their raw
  data, and their colors differ a little from those of a Mac.
- **A DNG compressed with JPEG XL, without a full-size preview,** cannot be
  converted on Linux yet.
- **An image the engine does not support is no failure.** photree lists it, and
  keeps the JPEG it has if a Mac made one. `album check` warns about it, without
  failing unless asked to with `--fatal-warnings`. The next refresh on a Mac, or
  with later libraries, converts it.

## Media Sources

Albums support multiple **media sources** — named sources of photos from
different people or devices.

- **iOS media sources** (`ios-{name}/`): imported via Image Capture, with
  archival and browsable directories
- **Standard media sources** (`std-{name}/`, `{name}-img/`, `{name}-vid/`):
  photos from non-iOS sources (other cameras, shared files)
- The default media source is `main`; additional media sources are detected
  automatically
- Each media source gets its own set of browsable directories (`{name}-img/`,
  `{name}-vid/`, `{name}-jpg/`)
- JPEG conversion applies to all media sources; iOS-specific checks and fixes
  apply only to iOS media sources

## Album Naming Conventions

Enforce and validate a structured naming convention for album directories.

- Target format: `DATE - [PART - ] [Series - ] Title [@ Location] [tags]`
- Dates: `YYYY-MM-DD`, `YYYY-MM`, `YYYY`, or ranges (`YYYY-MM-DD--YYYY-MM-DD`)
- Optional part number (`01`, `02`, ...) for multi-part albums
- Optional series prefix for grouping related albums
- Optional `[private]` tag
- Optional `@ Location` suffix
- Validates canonical spacing, allowed tags, and name length
- Normalized names: one way to write arrows, quotes, dashes, spaces and accents,
  plus the gallery's own replacements (`National Park` → `NP`, `Alberta` →
  `AB`), checked everywhere and applied by `--normalize-names`
- Portable names: refuses what Windows drives, WSL2 or MEGA cannot store, such
  as `:` and `?`, in every name photree manages, down to the folders of a
  gallery
- Cross-album date collision detection (warns when unrelated albums share the
  same date)
- A [series of one album](./domain.md#series-of-one-album) is a warning in a
  gallery: often a route or a title with one dash too many
- EXIF timestamp validation: checks that media file timestamps match the album
  date. Timestamps and GPS positions are cached in `.photree/cache/exif/` during
  `album refresh` to speed up subsequent checks. Use `--refresh-exif-cache` to
  force a cache rebuild. `check` commands skip this step gracefully when
  exiftool is absent; import and refresh require it.

## Album Integrity Checks

Validate that album directories are consistent and well-formed.

- Verifies `{name}-img/` and `{name}-vid/` match expected content from `orig/`
  and `edit/` sources
- Checks `{name}-jpg/` has a JPEG counterpart for every file in `{name}-img/`
- Detects missing, extra, and wrong-source files
- File comparison via size and an optional byte-by-byte content comparison
- Hardlink/symlink-aware: skips the content comparison when link integrity is
  verified
- Sidecar validation: detects orphan and missing AAE files
- Detects miscategorized files (edits in orig dirs or vice versa, and
  standalone videos in `orig-img/`, which are not Live Photo companions)
- Detects duplicate image numbers within the same prefix category
- Std sources: detects stems shared within a directory (ignoring case) and
  edits with no original
- Troubleshooting suggestions with actionable fix commands

## Linked Browsable Directories

Keep browsable directories from doubling disk usage by linking them to the
archive.

- `{name}-img/` and `{name}-vid/` are built as hardlinks (default), symlinks, or
  copies: the gallery's `link-mode` (`gallery init`, `gallery metadata set`), or
  `--link-mode` on the import commands
- `album refresh --refresh-browsable` (and its `albums` and `gallery`
  counterparts) rebuilds them, for instance after changing the link mode
- `{name}-jpg/` is never linked (JPEG conversions are separate files)

## Album Fixes

Repair and maintain iOS album consistency with targeted fix commands.

- **`--rm-upstream`**: Propagate deletions from browsable dirs to upstream dirs
  (useful after curating photos in `main-jpg/`). A missing browsable dir is
  never read as "everything was deleted", a run that would empty an entire
  archive is refused unless `--force` is given (available on `album fix`,
  `albums fix` and `gallery fix`), and a browsable dir whose last
  refresh failed or was interrupted is refused until a refresh completes
- **`--rm-orphan`**: Remove edited and main files with no corresponding original
- **`--rm-orphan-sidecar`**: Remove AAE sidecar files with no matching media
  file
- **`--prefer-higher-quality-when-dups`**: Keep only the highest-quality variant
  of each image that has a DNG or a HEIC (DNG > HEIC > the others)
- **`--rm-miscategorized`** / **`--rm-miscategorized-safe`** /
  **`--mv-miscategorized`**: Fix files in the wrong directory
- `fix` and `fix-ios` support dry-run mode (`-n`, `--dry-run`)

## Splitting and Merging Albums

Regroup photos into albums of the size you want, such as the 80 photos Facebook
accepts in one album.

- **`album split`**: Split an album by capture time into albums of at most
  `--max-media` photos and videos (80 by default). It counts one media source
  (`main`, or the one named with `--media-source`) or all of them
  (`--all-media-sources`); the others follow its time ranges
- An album of one day becomes numbered parts; a longer one is split between
  days, and each new album is dated by the days it holds
- **`albums merge`**: Merge the albums listed, and only those, into the first
- IDs are kept, and the events listing the albums are updated
- Both support dry-run mode (`-n`, `--dry-run`)

## Gallery Commands

Batch operations across multiple albums under a directory.

- **`gallery list-albums`**: List all discovered albums with parsed metadata
  (date, title, series, location, media sources) and, from the EXIF cache, when
  and where its media were captured (first and last capture time, median GPS
  position); supports human and CSV output formats
- **`gallery check`**: Check all albums (integrity, naming conventions, EXIF
  timestamps, cross-album date collisions), collections, GPS tracks and face
  clusters, and report what an interrupted run left behind
- **`gallery fix`**: Apply fixes to all albums; `--normalize-names` renames the
  albums and collections whose name is not normalized
- **`gallery list-name-suggestions`**: List the names worth a look, such as a
  place spelled two ways, as text or as a CSV that `rename-from-csv` applies
- **`gallery list-metadata-suggestions`**: List the albums without activities,
  and the long ones that may be pictures only kept together
- **`gallery list-activities`**: List the activities in use, with how many
  albums, events and GPS tracks have each, and the themes that look for it
- **`gallery rename-activity`**: Give an activity another name everywhere, or
  merge it into another one
- **`gallery list-event-suggestions`**: List the albums and events that are in
  no event but fall within the dates of one
- **`gallery list-theme-suggestions`**: List the albums and events whose names
  have a word of a theme; `collection decline-suggestions` turns one down for
  good
- **`gallery list-regions`**: List the parts of the world the user drew for the
  themes, and how many albums are in each
- **`gallery people add`** and **`gallery people list`**: Give the people you
  care about an ID, which albums list to say who was there, and see how many
  albums each was in
- **`gallery people group list`**: List the groups of people you wrote, such as
  a team, and how many albums enough of them were in
- **`gallery people group add`**, **`add-people`** and **`remove-people`**:
  Write a group, and change who is in it, without looking up their IDs
- **`gallery fix-ios`**: Apply iOS-specific fixes to all iOS albums
- **`gallery rename-from-csv`**: Rename albums by diffing current vs desired CSV
  files (exported from `list-albums --output csv`); only the series, title and
  location may be changed
- **`gallery rename-collection`**: Give a collection another title and, with
  `--rename-albums`, give an event's albums that title as their series
- **`gallery export`**: Batch export to a shared directory
- **`gallery curated export`** and **`gallery curated import`**: Copy the files
  you wrote about albums (`.photree/curated/`) out of the gallery, and back
  after editing them
- Gallery commands find the gallery through `--gallery-dir`, or from the
  current directory via `.photree/gallery.yaml`; `gallery import-all` and
  `gallery export` also take `--dir` (a directory to scan) or `--album-dir`
  (explicit list)

## Interrupted Commands

- One command changes a gallery or an album at a time: a second one is refused,
  naming the first and its process. Commands that only read are never refused,
  except those that would copy a half-changed album.
- A command that fails, or that you stop with Ctrl-C, puts back what it was
  changing. In a batch, only the album that failed is put back.
- A command that was killed (a crash, a power cut) can be finished with
  `photree command-log resume` or undone with `photree command-log rollback`

## Collections

Group what belongs together, whatever the album structure. The directory a
collection is in sets its kind.

- **Events** (`collections/events/`): the albums of a trip, a wedding or any
  other thing that happened, and the smaller events within it. An album is in
  one event at most. `gallery refresh` keeps each event's date to that of its
  albums
- **Events of one album**: `gallery refresh` keeps an event for each album that
  is in no other, under the album's name, but for those said to be
  `miscellaneous`
- **Events made on import**: `gallery import` puts a new album in the event its
  series names, and creates it when there is none. `--event`, `--selection` and
  `--activity` say what the new albums belong to, nested events included, and
  `--event-activity` what their event was
- **Eras** (`collections/eras/`): parts of a life, such as the years in a city
  or a job, each with one or several periods and a thread (`home`,
  `occupation`, `lifestyle` or `relationship`).
  `gallery refresh` names each era after the years of its periods, and lists in
  it what starts during them; `collection period` adds, changes or removes one
- **Themes** (`collections/themes/`): what keeps coming back, such as a sport or
  every trip, by the activities of the albums and events, by the region of the
  world they are in, by the eras they are in or outside of, by how many people
  were there and by the groups they are of, in seven categories such as `People`
  and `Places and trips`
- **Selections** (`collections/selections/`): photos and videos picked by hand
  from any album, and whole albums and events, shown inside the event, era or
  theme they are the best of
- **One browsable tree** (`browsable/`, made of links) shows the gallery as a
  timeline of events and single albums, by era, by theme, by person or group of
  people, by length of event, and by selection
- **Private content stays private**: a collection may mix private and public
  albums, images and videos, and the public browsable tree leaves the private
  ones out
- CLI commands: `collection init`, `collection show`, `collection check`,
  `collection import`, `collection metadata set`. All but `show` and `check`
  refresh the gallery afterwards

## GPS Tracks

Keep the GPS recordings of your outings beside the albums, in `gps-tracks/`.

- One directory per outing, holding every recording of it: FIT, GPX,
  TCX, KML or KMZ
- What was done, when, how far and how high, read from the recordings
- An ID for each track and each recording, so an album's
  `.photree/curated/activities.yaml` can link to them
- **`gps-tracks import`**: Copy recordings into the gallery, or a ZIP file of
  them, each into a track named after its start, activity, duration, distance
  and climb; one the gallery has already is left out
- **`to-import-gps-tracks/`** in an album: `gallery import` and
  `gallery refresh` import the recordings it holds, and link them to the album
  and to those of its series on the same day
- **`gps-track init`**, **`gps-tracks init`**: Give an ID to tracks made by hand
- **`gps-track refresh`**, **`gps-tracks refresh`**: Read the files added
  since and give them an ID; for a gallery, name the tracks after them. `gallery
  refresh` does it too
- **`gps-track check`**, **`gps-tracks check`**: Check names, files and IDs;
  `gallery check` also checks the links from the albums
- **`gps-track show`**, **`gallery list-gps-tracks`**: Show the IDs, as text or
  CSV
- **Beside the trip**: `browsable/` shows, inside each event, the tracks its
  albums link to, as private as those albums

## Face Detection and Clustering

Detect faces in album photos and cluster them by identity across the gallery.

- **Album-level face detection**:
  [InsightFace](https://github.com/deepinsight/insightface) (`buffalo_l` model)
  extracts face bounding boxes, landmarks, and 512-dimensional embedding vectors
  from each image
- **Thumbnail caching**: resized 1600px JPEGs cached in `.photree/cache/faces/`
  for fast re-detection
- **Gallery-level clustering**:
  [FAISS](https://github.com/facebookresearch/faiss) `IndexFlatIP` for
  similarity search + agglomerative clustering (cosine distance, average
  linkage) groups faces by identity
- **Incremental updates**: only new/changed images are re-processed; gallery
  clustering runs incrementally for additions, full rebuild for removals
- **Stable cluster UUIDs**: medoid matching preserves cluster identity across
  full re-clusters
- **CoreML acceleration**: uses Neural Engine on M-series Macs for face
  detection inference
- **Parallel thumbnail generation**: the thumbnails are made in parallel via
  `ThreadPoolExecutor`
- **Gallery config**: `faces-enabled` (default: true) and
  `face-cluster-threshold` (default: 0.45, validated to 0.0–1.0; 0.0 is a valid,
  maximally strict value) in `gallery.yaml`
- **Import integration**: `gallery import` and `gallery import-all`, and
  `album import` and `albums import` into an album of the gallery, run face
  detection per album and gallery-wide clustering when `faces-enabled: true`
- **Faces off per gallery**: `faces-enabled: false` keeps face detection, and
  the model download, out of every refresh and import of the gallery's albums
  (`album`, `albums` and `gallery refresh`, and the `import` commands), and
  `gallery refresh` and `import` skip clustering; `album detect-faces`,
  `albums detect-faces` and `gallery cluster-faces` still run when asked
- CLI commands: `album detect-faces`, `albums detect-faces`,
  `gallery cluster-faces`
- Refresh flags: `--redetect-faces` (re-run detection, reuse thumbnails),
  `--refresh-face-thumbs` (regenerate every thumbnail from its original and
  re-run detection; `gallery refresh` then re-clusters from scratch, as with
  `--redetect-faces`)

## Album and Gallery Statistics

Analyze disk usage, file counts, and content breakdowns.

- **`album stats`**: Show statistics for a single album
- **`gallery stats`**: Show aggregated statistics across all albums, with
  per-year breakdown
- **Size columns**: On-Disk (inode-deduplicated), Size (apparent), Archive
  (`ios-{name}/`), Browsable (`{name}-img/`, `{name}-vid/`), Derived
  (`{name}-jpg/`), Cache (`.photree/cache/`); Size = Archive + Browsable +
  Derived + Cache
- **Content breakdown**: By media type (images, videos, sidecars), by file
  format (extension), and by media source
- **Media source analysis**: Per-source file counts, archive/browsable/derived
  sizes, unique picture and video counts
- **Year breakdown** (gallery): Albums, pictures, videos, and sizes grouped by
  year
- **Unique media counting**: iOS pictures deduplicated by image number
  (originals), std pictures by filename stem
- **Legend**: Printed at the end of output explaining each metric
- **Limitation**: Albums spanning multiple years (date ranges) are attributed to
  the start year only

## Export to Shared Directories

Export albums to external volumes or cloud sync folders.

- **Profiles**: Named export configurations in TOML config (share directory,
  layout, link mode)
- **[Layouts](./domain.md#exporting)**: what of each album is exported, from the
  JPEGs and videos only to the whole archive, and how the albums are arranged in
  the share: side by side, by year or by month
- Sentinel file (`.photree-share`) required to prevent accidental exports to
  wrong directories
- Validation: `albums` share layout requires `album-layout=all`
- Re-export mirrors the album: files it no longer has are removed from the
  share
- Batch export via `gallery export`
- Dry-run mode (`-n`, `--dry-run`) on `album`, `albums` and `gallery export`,
  without writing to the share: `album export` reports the target and the
  files it would copy and remove, the batch commands the albums that would be
  exported or fail

## Configuration

TOML-based configuration with platform-aware search paths.

- Search order: `$XDG_CONFIG_HOME` > platform user config > platform site config
- Importer config: Image Capture source directory
- Exporter profiles: multiple named profiles with share-dir, share-layout,
  album-layout, link-mode
- CLI flags override profile values; profiles override defaults

## Supported Formats

| Format | Type | Notes |
|--------|------|-------|
| HEIC | Image | Native iPhone format (High Efficiency) |
| HEIF | Image | HEIC's container under its generic extension |
| DNG | Image | Apple ProRAW |
| JPEG/JPG | Image | Most Compatible mode, front camera, ProRAW edits |
| PNG | Image | Screenshots |
| MOV | Video | Standard and ProRes codec |
| MP4 | Video | Standard media sources only |
| AVI | Video | Standard media sources only |
| WMV | Video | Standard media sources only |
| AAE | Sidecar | Apple Adjustments and Edits |
