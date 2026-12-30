#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PLUGIN_ID="samfortachon.ambient-desktop"
PLUGINS_DIR="$HOME/.config/omarchy/plugins"
TARGET_DIR="$PLUGINS_DIR/$PLUGIN_ID"
HYPR_LOOK="$HOME/.config/hypr/looknfeel.lua"

echo "==> Validating plugin manifest in $REPO_DIR"
omarchy plugin validate "$REPO_DIR"

echo "==> Installing plugin to $TARGET_DIR"
mkdir -p "$TARGET_DIR"
rsync -a --delete \
  --exclude '.git' \
  --exclude '__pycache__' \
  --exclude '*.pyc' \
  --exclude 'audio' \
  "$REPO_DIR/" "$TARGET_DIR/"
chmod +x "$TARGET_DIR/scripts/cursor_watch.py" "$TARGET_DIR/scripts/ambience_daemon.py"
omarchy plugin validate "$TARGET_DIR"

# Stop legacy standalone services/plugins if migrating from earlier setup
if systemctl --user is-active --quiet wallpaper-ambience.service 2>/dev/null || \
   systemctl --user is-enabled --quiet wallpaper-ambience.service 2>/dev/null; then
  echo "==> Disabling legacy wallpaper-ambience.service (now managed inside plugin)"
  systemctl --user disable --now wallpaper-ambience.service 2>/dev/null || true
fi
if [[ -d "$PLUGINS_DIR/samfortachon.auto-hide-bars" ]]; then
  echo "==> Disabling legacy samfortachon.auto-hide-bars plugin"
  omarchy plugin disable samfortachon.auto-hide-bars 2>/dev/null || true
fi

echo "==> Enabling $PLUGIN_ID"
omarchy plugin enable "$PLUGIN_ID"

echo "==> Applying transparent bar and disabling dock"
omarchy bar background none
omarchy dock visibility off

# Apply smooth slide animation to cloned bar if not yet present
USER_BAR_DIR="$PLUGINS_DIR/${USER}.bar"
if [[ ! -d "$USER_BAR_DIR" ]]; then
  echo "==> Cloning omarchy.bar and applying smooth slide patch"
  omarchy plugin clone omarchy.bar
fi
if [[ -f "$USER_BAR_DIR/Bar.qml" ]] && ! grep -q "hideProgress" "$USER_BAR_DIR/Bar.qml"; then
  patch -p0 "$USER_BAR_DIR/Bar.qml" < "$REPO_DIR/patches/bar-smooth-slide.patch" || \
    echo "WARN: Could not auto-apply bar-smooth-slide.patch (Bar.qml may have diverged)"
fi

# Apply Slant cinematic pullback patch if bjarneo.slant is installed and unpatched
SLANT_DIR="$PLUGINS_DIR/bjarneo.slant"
if [[ -f "$SLANT_DIR/Main.qml" ]] && ! grep -q "openWithPullback" "$SLANT_DIR/Main.qml"; then
  echo "==> Applying Slant pullback animation patch"
  git -C "$SLANT_DIR" apply "$REPO_DIR/patches/slant-pullback.patch" || \
    echo "WARN: Could not auto-apply slant-pullback.patch"
fi

# Install Hyprland smooth window-lift & Slant layer rules idempotently
if [[ -f "$HYPR_LOOK" ]] && ! grep -q "barSmooth" "$HYPR_LOOK"; then
  echo "==> Adding Hyprland animation rules to $HYPR_LOOK"
  cp "$HYPR_LOOK" "${HYPR_LOOK}.bak.$(date +%s)"
  printf "\n" >> "$HYPR_LOOK"
  cat "$REPO_DIR/config/hypr-animations.lua" >> "$HYPR_LOOK"
  hyprctl reload >/dev/null
fi

echo "==> Restarting Omarchy shell"
omarchy restart shell
sleep 2

echo "==> Status check:"
omarchy-shell "$PLUGIN_ID" status || true
echo ""
echo "Done! To download any missing tracks from default-config.json, run:"
echo "  $TARGET_DIR/scripts/ambience_daemon.py fetch-tracks"
