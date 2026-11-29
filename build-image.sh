#!/bin/sh
# Produce a local container image archive. Publishing is a separate release action.
set -eu
output=${1:?usage: sh build-image.sh OUTPUT.tar}
base=${PYTHON_BASE:-registry-1.docker.io/library/python@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64}
platform=${PLATFORM:-linux/amd64}
case "$platform" in
  linux/amd64) wheel_arch=x86_64 ;;
  linux/arm64) wheel_arch=aarch64 ;;
  *) echo "unsupported platform: $platform" >&2; exit 1 ;;
esac
root=$(dirname "$0")
stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
install -d -m 0755 "$stage/app"
install -m 0644 "$root/reminder.py" "$root/LICENSE" "$stage/app/"
# Install wheels matching the pinned CPython 3.12 runtime, including native extensions.
pip3 install --require-hashes --only-binary=:all: --no-compile --disable-pip-version-check \
  --implementation cp --python-version 3.12 --abi cp312 --platform "manylinux_2_28_$wheel_arch" \
  --platform "manylinux2014_$wheel_arch" --target "$stage/usr/local/lib/python3.12/site-packages" \
  -r "$root/requirements.txt"
tar --owner=0 --group=0 --mode='u+rwX,go+rX' --mtime=@0 -C "$stage" -cf "$stage/app.tar" app usr
crane mutate "$base" --platform "$platform" --append "$stage/app.tar" \
  --user 65532:65532 --cmd python,-B,/app/reminder.py \
  --label "org.opencontainers.image.source=https://github.com/${GITHUB_REPOSITORY:-kurotch-homelab/linkedin-games-reminder}" \
  --tag linkedin-games-reminder:local --output "$output"
crane validate --tarball "$output"
