#!/usr/bin/env bash
set -euo pipefail

if [[ "$(uname -s)/$(uname -m)" != Darwin/arm64 ]]; then
  echo "This build requires Apple Silicon macOS." >&2
  exit 1
fi

cd "$(dirname "$0")/.."
mkdir -p src-tauri/target
export CARGO_TARGET_DIR
CARGO_TARGET_DIR="$(mktemp -d "$PWD/src-tauri/target/orbit-local-arm64.XXXXXX")"
echo "Building local Orbit app in $CARGO_TARGET_DIR"

bash scripts/build-backend.sh
npm run tauri -- build --bundles app --no-sign --ci

app="$CARGO_TARGET_DIR/release/bundle/macos/Orbit.app"
sidecar="$app/Contents/MacOS/parallax-backend"
/usr/bin/lipo -verify_arch arm64 "$app/Contents/MacOS/parallax"
/usr/bin/lipo -verify_arch arm64 "$sidecar"

/usr/bin/codesign --force --sign - --timestamp=none "$app"
cmp src-tauri/binaries/parallax-backend-aarch64-apple-darwin "$sidecar"
/usr/bin/codesign --verify --deep --strict "$app"
echo "Built and verified $app"
