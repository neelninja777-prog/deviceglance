#!/bin/sh
set -eu

ROOT="$(cd "$(dirname "$0")" && pwd)"
PACKAGE_ROOT="$ROOT/Dependencies/wireguard-apple"
REVISION="2fec12a6e1f6e3460b6ee483aa00ad29cddadab1"

if [ ! -d "$PACKAGE_ROOT/.git" ]; then
  mkdir -p "$(dirname "$PACKAGE_ROOT")"
  git clone --quiet https://git.zx2c4.com/wireguard-apple "$PACKAGE_ROOT"
fi

git -C "$PACKAGE_ROOT" fetch --quiet origin "$REVISION"
git -C "$PACKAGE_ROOT" checkout --quiet --detach "$REVISION"

# Upstream uses platform constants that require Swift tools version 5.5.
python3 - "$PACKAGE_ROOT/Package.swift" <<'PY'
from pathlib import Path
import sys

manifest = Path(sys.argv[1])
contents = manifest.read_text()
old_header = "// swift-tools-version:5.3"
new_header = "// swift-tools-version:5.5"
if contents.startswith(old_header + "\n"):
    contents = new_header + contents[len(old_header):]
elif not contents.startswith(new_header + "\n"):
    raise SystemExit("Unexpected WireGuardKit Package.swift tools-version header.")
manifest.write_text(contents)
PY
