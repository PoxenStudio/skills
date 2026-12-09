#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DIST_DIR="$ROOT_DIR/dist"

list_skills() {
  local dir
  for dir in "$ROOT_DIR"/*/; do
    [[ -f "${dir}SKILL.md" ]] && basename "$dir"
  done
}

usage() {
  echo "Usage: $0 <skill|all>" >&2
  echo "Skills: $(list_skills | tr '\n' ' ')" >&2
  exit 1
}

get_version() {
  python3 - "$1" <<'PY'
import json
import re
import sys
from pathlib import Path

root = Path(sys.argv[1])
manifest = root / "manifest.json"
if manifest.is_file():
    try:
        version = str(json.loads(manifest.read_text(encoding="utf-8")).get("version", "")).strip()
    except (OSError, ValueError):
        version = ""
    if version:
        print(version)
        raise SystemExit

skill = root / "SKILL.md"
if skill.is_file():
    match = re.search(r"^version:\s*[\"']?([^\"'\n]+)", skill.read_text(encoding="utf-8"), re.MULTILINE)
    if match:
        print(match.group(1).strip())
PY
}

build_skill() {
  local name="$1"
  local src="$ROOT_DIR/$name"
  if [[ ! -f "$src/SKILL.md" ]]; then
    echo "Unknown skill: $name" >&2
    return 1
  fi

  local version
  version="$(get_version "$src")"
  if [[ -z "$version" ]]; then
    echo "Missing version for $name (manifest.json or SKILL.md)" >&2
    return 1
  fi
  version="${version//[^[:alnum:]._-]/-}"

  mkdir -p "$DIST_DIR"
  local zip_path="$DIST_DIR/$name-$version.zip"
  rm -f "$zip_path"
  (
    cd "$ROOT_DIR"
    zip -qr "$zip_path" "$name" \
      -x '*/__pycache__' '*/__pycache__/*' \
         '*/node_modules' '*/node_modules/*'
  )
  echo "Built $zip_path"
}

[[ $# -eq 1 ]] || usage

if [[ "$1" == "all" ]]; then
  while IFS= read -r skill; do
    build_skill "$skill"
  done < <(list_skills)
else
  build_skill "$1"
fi
