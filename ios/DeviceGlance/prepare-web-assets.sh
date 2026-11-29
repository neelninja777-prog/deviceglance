#!/bin/sh
set -eu

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
DEST="$(dirname "$0")/Resources/Web"

mkdir -p "$DEST/icons"
cp "$ROOT/index.html" "$ROOT/styles.css" "$ROOT/app.js" \
  "$ROOT/manifest.webmanifest" "$ROOT/service-worker.js" "$DEST/"
cp -R "$ROOT/icons/." "$DEST/icons/"
