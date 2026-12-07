#!/bin/bash
set -euo pipefail

project_root="$(cd "$(dirname "$0")/.." && pwd)"
app_path="$project_root/dist/Jarvis.app"

rm -rf "$app_path"
mkdir -p "$app_path/Contents/MacOS"
cp "$project_root/macos/Info.plist" "$app_path/Contents/Info.plist"
module_cache="$(mktemp -d /private/tmp/jarvis-swift-cache.XXXXXX)"
trap 'rm -rf "$module_cache"' EXIT
swiftc "$project_root/macos/JarvisAppLauncher.swift" \
    -framework AppKit \
    -module-cache-path "$module_cache" \
    -o "$app_path/Contents/MacOS/Jarvis"

echo "Created $app_path"
