# Installation

How to install photree and the programs it needs, for someone who will use it.
To work on its code, see
[setup-development-environment.md](./setup-development-environment.md).

<!-- toc -->
**On this page**

- [Supported Platforms](#supported-platforms)
- [System Requirements](#system-requirements)
  - [exiftool](#exiftool)
  - [OpenCV on Linux](#opencv-on-linux)
  - [Licenses of the Linux image libraries](#licenses-of-the-linux-image-libraries)
  - [Verifying prerequisites](#verifying-prerequisites)
  - [When a dependency is missing](#when-a-dependency-is-missing)
- [Windows, in WSL2](#windows-in-wsl2)
- [Install with uv](#install-with-uv)
- [Install with pipx](#install-with-pipx)
- [Shell Completion](#shell-completion)
<!-- tocstop -->

## Supported Platforms

| System | Support | Converts images with |
|---|---|---|
| macOS, on Apple silicon | full: the maintainer uses it there | `sips`, which comes with macOS |
| Linux, on x86-64 and ARM64 | tested on every change, but little used | Python libraries, installed with photree |
| Windows, [in WSL2](#windows-in-wsl2) | experimental: tested once a week | as on Linux |

photree converts HEIC and DNG photos to JPEG, and makes the thumbnails that face
detection reads. What the two ways of doing so make of a photo differs little:
[Features › Image Conversion](features.md#image-conversion) has the details,
such as the DNG photos that Linux cannot convert.

An iPhone's photos are imported from a folder that macOS Image Capture filled.
Elsewhere, copy that folder from a Mac, or import the photos
[as those of any other camera](features.md#media-sources).

## System Requirements

- Python 3.14
- [exiftool](https://exiftool.org/)
- On Linux, the libraries that [OpenCV](#opencv-on-linux) needs

### exiftool

photree uses exiftool to read and write EXIF timestamps: validating that media
file timestamps match album dates, populating the EXIF timestamp cache during
a refresh, and resolving collection selections.

**macOS** (Homebrew):

```bash
brew install exiftool
```

**Linux** (Debian and Ubuntu):

```bash
sudo apt install libimage-exiftool-perl
```

Verify the installation:

```bash
exiftool -ver
```

### OpenCV on Linux

Face detection uses OpenCV, which needs libraries that a desktop has and a
server may not. Without them it fails, with an error such as
`libxcb.so.1: cannot open shared object file`. On Debian and Ubuntu:

```bash
sudo apt install libgl1 libglib2.0-0
```

### Licenses of the Linux image libraries

photree is under the Apache License 2.0. Outside macOS, installing it also
installs [pillow-heif](https://pypi.org/project/pillow-heif/), to read HEIC.
**The builds of pillow-heif on PyPI are under the GPL version 2**, because they
include the x265 encoder, though its own code is under the BSD license.

- **To use photree, this changes nothing**: the GPL puts no condition on running
  a program.
- **If you distribute photree with its dependencies**, such as in a Docker
  image or an installer, the GPL applies to what you distribute: read it first.

On macOS, pillow-heif is not installed.

### Verifying prerequisites

```bash
photree check system
```

It names what converts the images and the formats it reads, prints one line per
external binary, and exits 1 if any is missing.

### When a dependency is missing

Commands that need an external binary probe for it **before** doing any work
and abort the whole run if it is absent — a missing binary is a property of the
machine, not of the album being processed, so a batch fails up front rather
than once per album, halfway through. See
[Internals — System Dependencies](internals.md#system-dependencies) for which
command requires what.

The `check` commands only partly follow this. Without `exiftool` they report
that the EXIF checks were skipped rather than failing, except with
`--refresh-exif-cache`, which needs it. The
[Internals table](internals.md#system-dependencies) lists each case.

## Windows, in WSL2

photree does not run on Windows itself, but it runs in
[WSL2](https://learn.microsoft.com/windows/wsl/install), the Linux that Windows
can run. **This is experimental.** The maintainer has no Windows computer and
does not use photree there. Only automated tests do, once a week, so keep
another copy of your photos.

Install Ubuntu in WSL2, then photree in Ubuntu as on any Linux. If your gallery
is on a Windows drive, first let WSL keep file permissions there. Add this to
`/etc/wsl.conf` in Ubuntu:

```ini
[automount]
options = "metadata"
```

Then run `wsl --shutdown` in PowerShell, and open Ubuntu again.

What to expect:

- **Windows drives are under `/mnt`**: `C:` is `/mnt/c`.
- **A gallery there is slower** than one in the files of Ubuntu itself, such as
  in your home directory. Windows shows those under `\\wsl.localhost`.
- **Do not rename an album from inside it** on a Windows drive, as `album split`
  does. WSL then no longer finds its files: the command fails and puts
  everything back. Run it from another directory, with `--album-dir`.
- **Hard links need NTFS**, which Windows uses for its own drive. On a drive in
  exFAT, as many USB drives are, use `--link-mode copy`.

## Install with uv

[uv](https://docs.astral.sh/uv/) installs CLI tools in isolated environments,
keeping your system Python clean:

```bash
uv tool install photree
```

photree requires Python 3.14. If no 3.14 interpreter is installed, uv downloads
a managed one for the tool's environment, so this works regardless of your
system Python.

To upgrade to the latest version:

```bash
uv tool upgrade photree
```

Upgrading from 0.12.0 or earlier, reinstall instead:

```bash
uv tool install --reinstall photree
```

Those versions installed OpenCV's headless build alongside the full one that
insightface requires. Both write the same `cv2` package, so the upgrade's
removal of the headless build deletes files the full build still needs, and
face commands then fail with `No module named 'cv2'`. `pipx upgrade` keeps
the old build installed and is not affected.

## Install with pipx

[pipx](https://pipx.pypa.io/) does the same thing, and is a fine alternative if
you already have it. Unlike uv, pipx does not fetch an interpreter by default:
it uses the Python it was installed with, so point it at a 3.14 interpreter
explicitly unless that is already 3.14:

```bash
pipx install --python python3.14 photree
pipx upgrade photree
```

## Shell Completion

photree supports tab completion for Bash, Zsh, Fish, and PowerShell.

Install completion for your current shell:

```bash
photree --install-completion
```

The option takes no argument: it detects the shell it runs in, so to set up
completion for another shell, run it from that shell.

To preview the completion script without installing it:

```bash
photree --show-completion
```

Restart your shell (or source the relevant config file) for completions to take
effect.
