#!/usr/bin/env bash
# Local FPK build: sync version, then run fnpack 1.2.x (unsigned).
# Usage: FNPACK_BIN=/path/to/fnpack ./scripts/build-fpk.sh 1.0.0
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

VERSION="${1:-}"
if [ -z "$VERSION" ]; then
  VERSION="$(grep -E '^version' manifest | head -1 | sed 's/version[[:space:]]*=[[:space:]]*//')"
fi
echo "Building FPK version $VERSION"

FNPACK="${FNPACK_BIN:-fnpack}"
if ! command -v "$FNPACK" >/dev/null 2>&1 && [ ! -x "$FNPACK" ]; then
  echo "ERROR: fnpack not found. Set FNPACK_BIN=/path/to/fnpack" >&2
  exit 1
fi

BUILD_DIR="$ROOT/fpk-build"
rm -rf "$BUILD_DIR"
mkdir -p "$BUILD_DIR"
cp -r manifest ICON.PNG ICON_256.PNG config cmd wizard app "$BUILD_DIR/"

# fnOS requires lifecycle scripts to be executable.
chmod +x "$BUILD_DIR"/cmd/*

python3 scripts/sync-version.py "$VERSION" --dir "$BUILD_DIR"

(cd "$BUILD_DIR" && "$FNPACK" build)

FPK="$(find "$BUILD_DIR" -maxdepth 1 -name '*.fpk' | head -1)"
if [ -z "$FPK" ]; then
  echo "ERROR: no .fpk produced" >&2
  exit 1
fi
OUT="$ROOT/openwrt-mgr-${VERSION}.fpk"
mv "$FPK" "$OUT"
echo "FPK ready: $OUT"
