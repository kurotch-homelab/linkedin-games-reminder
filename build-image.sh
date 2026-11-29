#!/bin/sh
# Produce a local container image archive. Publishing is a separate release action.
set -eu
output=${1:?usage: sh build-image.sh OUTPUT.tar}
base=${PYTHON_BASE:-registry-1.docker.io/library/python@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64}
platform=${PLATFORM:-linux/amd64}
root=$(dirname "$0")
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
mkdir -p "$stage/app"
cp "$root/reminder.py" "$stage/app/reminder.py"
tar --owner=0 --group=0 --mtime=@0 -C "$stage" -cf "$stage/app.tar" app
crane mutate "$base" --platform "$platform" --append "$stage/app.tar" \
  --user 65532:65532 --cmd python,-B,/app/reminder.py \
  --label org.opencontainers.image.source=https://github.com/kurotch-homelab/linkedin-games-reminder \
  --tag ghcr.io/kurotch-homelab/linkedin-games-reminder:local --output "$output"
crane validate --tarball "$output"
