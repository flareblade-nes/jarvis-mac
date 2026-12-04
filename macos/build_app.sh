#!/bin/bash
set -euo pipefail

project_root="$(cd "$(dirname "$0")/.." && pwd)"
app_path="$project_root/dist/Jarvis.app"

rm -rf "$app_path"
mkdir -p "$app_path/Contents/MacOS"
cp "$project_root/macos/Info.plist" "$app_path/Contents/Info.plist"
cp "$project_root/macos/JarvisLauncher.sh" "$app_path/Contents/MacOS/Jarvis"
chmod +x "$app_path/Contents/MacOS/Jarvis"

echo "Created $app_path"
