#!/usr/bin/env bash
# Package the plugin into an installable .elyx archive (ZIP with the
# project files at the archive root, as Elyx expects).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT="$ROOT/builds/local_ai_assistant.elyx"
mkdir -p "$ROOT/builds"

# Exclude caches and native build artefacts; libllama-*.so under plugin/res
# (built by native/build.sh) are included automatically when present.
(cd "$ROOT" && zip -r "$OUT" refmap.yml plugin -x '*/__pycache__/*' '*.pyc' '.build/*')

echo "Built: $OUT"
unzip -l "$OUT" | head -40
