# Omarchy Ambient Desktop (`io.github.samfortachon.ambient-desktop`)

An Omarchy 4.6+ shell plugin (`service` + `bar-widget`) that brings per-wallpaper ambient audio with smooth cubic-calibrated window fades, wallpaper-picker volume ducking, and a mouse-only auto-hiding status bar (ignoring keyboard typing).

## Demo

https://github.com/user-attachments/assets/0c843f2a-f935-450c-b9bc-03ad8db884dd

## Features

- **Per-wallpaper ambient audio (`scripts/ambience_daemon.py`)**:
  - Maps individual wallpapers (and section playlists) to normalized Opus tracks (`-16 LUFS`).
  - Plays only when the active Hyprland workspace has zero visible windows, display DPMS is on, and the session is unlocked.
  - Smooth `2500 ms` cubic-calibrated fade-out when opening any window/terminal, and `2000 ms` fade-in when returning to the empty desktop.
  - Smooth `600 ms` volume ducking (`55%` of base volume) while `omarchy-slant` or `omarchy-image-selector` is open.
- **Mouse-only auto-hide bar (`scripts/cursor_watch.py`)**:
  - Hides the status bar after `3s` without pointer movement.
  - Completely ignores keyboard typing and shortcuts.
- **Theme-aware bar widget (`AmbientBarWidget.qml`)**:
  - Supports horizontal and vertical bars (`root.vertical`, `root.fixedEdge`, `root.underFullscreen`), transparent bars (`root.barForeground`), and live translations (`en`, `es`).
  - Click opens a `PopupCard` with current track, prev/next, mute/unmute, volume `-`/`+`, and auto-hide toggle.
  - Right-click toggles mute; middle-click skips to the next track.
- **Optional motion patches (`patches/`, `config/hypr-animations.lua`)**:
  - Smooth `600 ms` / `550 ms` `Bar.qml` slide animation synchronized with Hyprland `windowsMove` (`barSmooth`).
  - Cinematic `580 ms` pullback open / `420 ms` cancel-expand animation for `bjarneo.slant`.

## Dependencies

- Omarchy `4.6+` (with `omarchy-shell` / Quickshell and Hyprland)
- `python3` (standard library only)
- `mpv` (audio playback via UNIX IPC socket)
- `yt-dlp` and `ffmpeg` (optional, only required to download/normalize tracks via `fetch-tracks`, `add`, or `set`)

## Installation

Runs entirely as an unprivileged user process and does not overwrite or modify any user configuration files automatically.

```bash
omarchy plugin add https://github.com/samfortachon/omarchy-ambient-desktop.git --enable
```

To place the optional control icon on your bar:

```bash
omarchy bar put io.github.samfortachon.ambient-desktop --section right
```

To download the optional bundled track catalog defined in `config/default-config.json` into `~/.config/omarchy/ambient-desktop/audio`:

```bash
~/.config/omarchy/plugins/io.github.samfortachon.ambient-desktop/scripts/ambience_daemon.py fetch-tracks
```

### Optional visual motion presets (manual opt-in)

If you also want the synchronized bar slide animation, transparent bar, dock hidden, and Slant pullback transition shown in the demo, you can apply them manually:

```bash
omarchy bar background none
omarchy dock visibility off
# Optional: append config/hypr-animations.lua to ~/.config/hypr/looknfeel.lua
# Optional: apply patches/bar-smooth-slide.patch to a cloned omarchy.bar
# Optional: apply patches/slant-pullback.patch to bjarneo.slant
```

## Usage

### Shell IPC

```bash
omarchy-shell io.github.samfortachon.ambient-desktop status
omarchy-shell io.github.samfortachon.ambient-desktop toggleMute
omarchy-shell io.github.samfortachon.ambient-desktop nextTrack
omarchy-shell io.github.samfortachon.ambient-desktop prevTrack
omarchy-shell io.github.samfortachon.ambient-desktop setVolume 45
omarchy-shell io.github.samfortachon.ambient-desktop toggleAutoHide
```

### Audio CLI

```bash
~/.config/omarchy/plugins/io.github.samfortachon.ambient-desktop/scripts/ambience_daemon.py status
~/.config/omarchy/plugins/io.github.samfortachon.ambient-desktop/scripts/ambience_daemon.py list
~/.config/omarchy/plugins/io.github.samfortachon.ambient-desktop/scripts/ambience_daemon.py add ciudad "https://www.youtube.com/watch?v=..."
```

## Removal

```bash
omarchy plugin disable io.github.samfortachon.ambient-desktop
omarchy plugin remove io.github.samfortachon.ambient-desktop
omarchy toggle bar off
```

## Credits

- Wallpaper picker base: [Slant](https://github.com/bjarneo/slant) by **bjarneo**
- Expand-to-fullscreen wallpaper transition fork: [vctorgab/slant](https://github.com/vctorgab/slant) (`feat/wallpaper-expand-transition`, PR [bjarneo/slant#1](https://github.com/bjarneo/slant/pull/1))

## License

MIT — see [LICENSE](LICENSE).
