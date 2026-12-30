#!/usr/bin/env bash
set -euo pipefail

PLUGIN_ID="io.github.samfortachon.ambient-desktop"
PLUGINS_DIR="$HOME/.config/omarchy/plugins"

echo "==> Disabling and removing $PLUGIN_ID"
omarchy plugin disable "$PLUGIN_ID" 2>/dev/null || true
rm -rf "$PLUGINS_DIR/$PLUGIN_ID"

echo "==> Restoring status bar visibility"
omarchy toggle bar off 2>/dev/null || true

echo "==> Rescanning and restarting Omarchy shell"
omarchy-shell shell rescanPlugins >/dev/null 2>&1 || true
omarchy restart shell
echo "Uninstalled $PLUGIN_ID. Audio files in ~/Projects/wallpaper-ambience/audio were preserved."
