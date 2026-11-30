#!/bin/sh
# Install the pinned crane binary on the workflow's Linux x86-64 runner.
set -eu
dest=${1:?usage: sh scripts/install-crane.sh BIN_DIR}
mkdir -p "$dest"
archive=$(mktemp)
trap 'rm -f "$archive"' EXIT
curl --fail --silent --show-error --location --retry 3 \
  https://github.com/google/go-containerregistry/releases/download/v0.22.1/go-containerregistry_Linux_x86_64.tar.gz -o "$archive"
echo "0ab7a1d6932a213aed964ce97666c3077fe691c8606413674a8b3e0b9ec4cda0  $archive" | sha256sum -c -
tar -xzf "$archive" -C "$dest" crane
