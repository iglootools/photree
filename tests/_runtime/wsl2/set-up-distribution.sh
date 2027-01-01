#!/usr/bin/env bash
# Makes a new WSL2 distribution ready to run the tests: set-up-distribution.sh <mise version>
#
# Runs as root in the distribution, from the checkout on the Windows drive, and clones it to
# ~tester/photree: on a Windows drive, every file is executable and the tests are slow. Restart
# the distribution afterwards, for it to read /etc/wsl.conf again.
set -euo pipefail

mise_version=$1
checkout=$PWD

useradd --create-home --shell /bin/bash tester
echo "tester ALL=(ALL) NOPASSWD: ALL" >/etc/sudoers.d/tester
# metadata is what docs/installation.md tells users to set: Windows drives have no
# permissions without it.
cat >>/etc/wsl.conf <<'CONF'

[user]
default=tester

[automount]
options="metadata"
CONF

# The packages docs/installation.md asks for, and what mise and the checkout need.
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -qy --no-install-recommends \
    build-essential ca-certificates curl git libgl1 libglib2.0-0t64 libimage-exiftool-perl

curl -fsSL -o /usr/local/bin/mise \
    "https://github.com/jdx/mise/releases/download/v$mise_version/mise-v$mise_version-linux-x64"
chmod 755 /usr/local/bin/mise

# Where the tests of a Windows drive write.
install -d -o tester -g tester /mnt/c/photree-tests

# The checkout belongs to a Windows user, whom git does not trust.
git config --system --add safe.directory '*'
sudo --user=tester --login git clone --quiet "file://$checkout" photree
sudo --user=tester --login mise trust --quiet photree
