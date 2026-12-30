#!/usr/bin/env python3
"""
Ambient Desktop Audio Engine for Omarchy + Hyprland.

Plays a unique thematic track for each wallpaper (and loops its section
playlist) ONLY when the active workspace is clear (0 visible windows, display
awake, session unlocked). Features:
- Smooth cubic-calibrated wall-clock fade-out (2500ms) when opening windows
- Smooth fade-in (2000ms) when returning to an empty desktop
- Instant smooth volume ducking (600ms) while Slant / image-picker is open
- Zero-orphan `--exit-on-stdin-eof` mode when hosted by Omarchy Shell Service.qml
"""

from __future__ import annotations

import argparse
import atexit
import ctypes
import json
import logging
import os
import re
import select
import shutil
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

PLUGIN_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_TEMPLATE = PLUGIN_DIR / "config" / "default-config.json"
RUNTIME_DIR = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
MPV_IPC_PATH = RUNTIME_DIR / "wallpaper-ambience-mpv.sock"
STATE_PATH = RUNTIME_DIR / "wallpaper-ambience-state.json"

HYPR_RELEVANT_EVENTS = {
    "openwindow",
    "closewindow",
    "movewindow",
    "movewindowv2",
    "workspace",
    "workspacev2",
    "focusedmon",
    "focusedmonv2",
    "activespecial",
    "activespecialv2",
    "pin",
    "fullscreen",
    "changefloatingmode",
    "monitoradded",
    "monitorremoved",
    "activewindow",
    "activewindowv2",
    "openlayer",
    "closelayer",
}

PICKER_LAYER_NAMESPACES = {"omarchy-slant", "omarchy-image-selector"}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("ambient-desktop")


def resolve_data_dir() -> Path:
    env_dir = os.environ.get("OMARCHY_AMBIENT_DATA")
    if env_dir:
        return Path(os.path.expanduser(env_dir))
    legacy = Path.home() / "Projects" / "wallpaper-ambience"
    if (legacy / "config.json").is_file():
        return legacy
    user_cfg = Path.home() / ".config" / "omarchy" / "ambient-desktop"
    user_cfg.mkdir(parents=True, exist_ok=True)
    if not (user_cfg / "config.json").is_file() and DEFAULT_CONFIG_TEMPLATE.is_file():
        shutil.copy2(DEFAULT_CONFIG_TEMPLATE, user_cfg / "config.json")
    return user_cfg


DATA_DIR = resolve_data_dir()
CONFIG_PATH = DATA_DIR / "config.json"
AUDIO_DIR = DATA_DIR / "audio"
MUTED_FLAG = DATA_DIR / ".muted"


def load_config() -> dict[str, Any]:
    with CONFIG_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


def save_config(cfg: dict[str, Any]) -> None:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_PATH.with_suffix(".json.tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)
        f.write("\n")
    tmp.replace(CONFIG_PATH)


def find_hypr_dir() -> Path | None:
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    hypr_root = RUNTIME_DIR / "hypr"
    if sig:
        candidate = hypr_root / sig
        if (candidate / ".socket.sock").exists():
            return candidate
    if not hypr_root.is_dir():
        return None
    dirs = [p for p in hypr_root.iterdir() if p.is_dir() and (p / ".socket.sock").exists()]
    if not dirs:
        return None
    dirs.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return dirs[0]


def hypr_query_json(cmd: str) -> Any:
    hypr_dir = find_hypr_dir()
    if not hypr_dir:
        return None
    sock_path = hypr_dir / ".socket.sock"
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(1.5)
            s.connect(str(sock_path))
            s.sendall(f"j/{cmd}".encode("utf-8"))
            chunks: list[bytes] = []
            while True:
                data = s.recv(65536)
                if not data:
                    break
                chunks.append(data)
        raw = b"".join(chunks).decode("utf-8", errors="replace").strip()
        return json.loads(raw) if raw else None
    except Exception:
        return None


def mpv_ipc_command(command: list[Any], ipc_path: Path = MPV_IPC_PATH) -> dict[str, Any] | None:
    if not ipc_path.exists():
        return None
    payload = (json.dumps({"command": command}) + "\n").encode("utf-8")
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(0.5)
            s.connect(str(ipc_path))
            s.sendall(payload)
            data = s.recv(8192)
        if not data:
            return None
        first_line = data.split(b"\n", 1)[0].decode("utf-8", errors="replace")
        return json.loads(first_line)
    except Exception:
        return None


def is_session_locked() -> bool:
    try:
        res = subprocess.run(
            ["omarchy-shell", "lock", "isLocked"],
            capture_output=True,
            text=True,
            timeout=1.5,
            check=False,
        )
        return res.stdout.strip().lower() == "true"
    except Exception:
        return False


def is_wallpaper_picker_open() -> bool:
    layers = hypr_query_json("layers")
    if not isinstance(layers, dict):
        return False
    for mon_data in layers.values():
        levels = (mon_data or {}).get("levels") or {}
        for entries in levels.values():
            if not isinstance(entries, list):
                continue
            for layer in entries:
                if (layer or {}).get("namespace") in PICKER_LAYER_NAMESPACES:
                    return True
    return False


def resolve_background(cfg: dict[str, Any]) -> Path | None:
    link = Path(os.path.expanduser(cfg.get("background_link", "~/.local/state/omarchy/current/background")))
    try:
        return link.resolve(strict=True)
    except Exception:
        return None


def detect_section(bg_path: Path | None, cfg: dict[str, Any]) -> tuple[str | None, dict[str, Any] | None]:
    if bg_path is None:
        return None, None
    sections: dict[str, dict[str, Any]] = cfg.get("sections", {})
    parts_lower = [p.lower() for p in bg_path.parts[:-1]]
    for sec_key, sec_info in sections.items():
        if sec_key.lower() in parts_lower:
            return sec_key, sec_info
    fname = bg_path.name.lower()
    for sec_key, sec_info in sections.items():
        if fname.startswith(sec_key.lower() + "-") or fname.startswith(sec_key.lower() + "_"):
            return sec_key, sec_info
    return None, None


def resolve_track_entry(entry: Any) -> dict[str, Any] | None:
    raw = entry.get("file") if isinstance(entry, dict) else str(entry)
    if not raw:
        return None
    p = Path(os.path.expanduser(raw))
    if not p.is_absolute():
        p = DATA_DIR / p
    if not p.is_file():
        return None
    try:
        mtime = p.stat().st_mtime_ns
    except OSError:
        mtime = 0
    title = (entry.get("title") if isinstance(entry, dict) else None) or p.stem
    return {"path": p, "title": title, "mtime_ns": mtime}


def resolve_section_tracks(sec_info: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not sec_info:
        return []
    entries: list[Any] = []
    if isinstance(sec_info.get("tracks"), list):
        entries = sec_info["tracks"]
    elif sec_info.get("file"):
        entries = [{"file": sec_info["file"], "title": sec_info.get("title", "")}]
    out: list[dict[str, Any]] = []
    for entry in entries:
        resolved = resolve_track_entry(entry)
        if resolved:
            out.append(resolved)
    return out


def resolve_tracks_for_wallpaper(
    bg_path: Path | None,
    sec_info: dict[str, Any] | None,
    cfg: dict[str, Any],
) -> list[dict[str, Any]]:
    sec_tracks = resolve_section_tracks(sec_info)
    if bg_path is None:
        return sec_tracks

    wallpapers_map: dict[str, Any] = cfg.get("wallpapers", {}) or {}
    pinned_entry = wallpapers_map.get(bg_path.name) or wallpapers_map.get(bg_path.stem)
    pinned = resolve_track_entry(pinned_entry) if pinned_entry else None

    if pinned:
        rest = [t for t in sec_tracks if t["path"] != pinned["path"]]
        return [pinned] + rest

    if len(sec_tracks) > 1:
        idx = sum(ord(ch) * (i + 1) for i, ch in enumerate(bg_path.name)) % len(sec_tracks)
        return sec_tracks[idx:] + sec_tracks[:idx]
    return sec_tracks


def check_desktop_clear() -> tuple[bool, str]:
    monitors = hypr_query_json("monitors")
    if not monitors:
        return False, "hyprland_unavailable"

    focused = next((m for m in monitors if m.get("focused")), monitors[0])
    if not focused.get("dpmsStatus", True):
        return False, "display_off"

    active_ws = focused.get("activeWorkspace") or {}
    active_ws_id = active_ws.get("id")
    special_ws = focused.get("specialWorkspace") or {}
    special_ws_name = special_ws.get("name", "")
    focused_mon_id = focused.get("id")

    clients = hypr_query_json("clients")
    if clients is None:
        return False, "hyprland_unavailable"

    for c in clients:
        if not c.get("mapped", False) or c.get("hidden", False):
            continue
        ws = c.get("workspace") or {}
        if ws.get("id") == active_ws_id:
            return False, f"window_open:{c.get('class') or c.get('title') or 'window'}"
        if special_ws_name and ws.get("name") == special_ws_name:
            return False, f"special_window:{c.get('class') or 'window'}"
        if c.get("pinned", False) and c.get("monitor") == focused_mon_id:
            return False, f"pinned_window:{c.get('class') or 'window'}"

    if is_session_locked():
        return False, "session_locked"

    return True, "desktop_clear"


class MpvWorker:
    def __init__(self, ipc_path: Path) -> None:
        self.ipc_path = ipc_path
        self.proc: subprocess.Popen[bytes] | None = None
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()

        self._desired_playlist: tuple[tuple[str, int], ...] = ()
        self._desired_shuffle: bool = False
        self._desired_playing: bool = False
        self._desired_volume: float = 55.0
        self._fade_in_ms: int = 2000
        self._fade_out_ms: int = 2500
        self._duck_ms: int = 600

        self._current_playlist: tuple[tuple[str, int], ...] = ()
        self._current_volume: float = 0.0
        self._is_paused: bool = True

        self._thread = threading.Thread(target=self._run, name="mpv-worker", daemon=True)

    def start(self) -> None:
        self._ensure_mpv()
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        self._thread.join(timeout=2.0)
        self._kill_mpv()

    def set_target(
        self,
        tracks: list[dict[str, Any]],
        playing: bool,
        volume: float,
        fade_in_ms: int,
        fade_out_ms: int,
        duck_ms: int = 600,
        shuffle: bool = False,
    ) -> None:
        playlist_key = tuple((str(t["path"]), int(t["mtime_ns"])) for t in tracks)
        with self._lock:
            changed = (
                playlist_key != self._desired_playlist
                or shuffle != self._desired_shuffle
                or playing != self._desired_playing
                or abs(volume - self._desired_volume) > 0.1
            )
            self._desired_playlist = playlist_key
            self._desired_shuffle = bool(shuffle)
            self._desired_playing = playing
            self._desired_volume = max(0.0, min(100.0, float(volume)))
            self._fade_in_ms = max(0, int(fade_in_ms))
            self._fade_out_ms = max(0, int(fade_out_ms))
            self._duck_ms = max(0, int(duck_ms))
        if changed:
            self._wake.set()

    def _ensure_mpv(self) -> bool:
        if self.proc is not None and self.proc.poll() is None and self.ipc_path.exists():
            return True
        self._kill_mpv()
        try:
            self.ipc_path.unlink(missing_ok=True)
        except OSError:
            pass
        cmd = [
            "mpv",
            "--no-config",
            "--idle=yes",
            "--no-video",
            "--no-terminal",
            "--really-quiet",
            "--loop-playlist=inf",
            "--audio-client-name=wallpaper-ambience",
            "--volume=0",
            "--pause=yes",
            f"--input-ipc-server={self.ipc_path}",
        ]
        log.info("Starting mpv audio backend")
        self.proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self._current_playlist = ()
        self._current_volume = 0.0
        self._is_paused = True

        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            if self.ipc_path.exists():
                if self._send(["get_property", "pid"]) is not None:
                    return True
            time.sleep(0.05)
        log.warning("mpv IPC socket did not become ready in time")
        return False

    def _kill_mpv(self) -> None:
        if self.ipc_path.exists():
            # Gracefully quit any live mpv listening on our private IPC socket
            # (including a stale backend left behind by an earlier hard kill).
            self._send(["quit"])
        if self.proc is not None:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=1.5)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
            self.proc = None
        try:
            self.ipc_path.unlink(missing_ok=True)
        except OSError:
            pass

    def _send(self, command: list[Any]) -> dict[str, Any] | None:
        return mpv_ipc_command(command, self.ipc_path)

    def _set_volume(self, vol: float) -> None:
        vol = max(0.0, min(100.0, vol))
        self._send(["set_property", "volume", round(vol, 2)])
        self._current_volume = vol

    def _set_pause(self, paused: bool) -> None:
        self._send(["set_property", "pause", bool(paused)])
        self._is_paused = bool(paused)

    def _fade_to(self, target_vol: float, duration_ms: int, check_abort) -> bool:
        start_vol = self._current_volume
        if abs(target_vol - start_vol) < 0.5 or duration_ms <= 0:
            self._set_volume(target_vol)
            return True
        duration_s = duration_ms / 1000.0
        fading_out = target_vol < start_vol
        t0 = time.monotonic()
        while True:
            if self._stop.is_set() or check_abort():
                return False
            elapsed = time.monotonic() - t0
            frac = min(1.0, elapsed / duration_s)
            curved = (frac ** 1.4) if fading_out else (frac ** 0.75)
            vol = start_vol + (target_vol - start_vol) * curved
            self._set_volume(vol)
            if frac >= 1.0:
                break
            time.sleep(0.02)
        self._set_volume(target_vol)
        return True

    def _load_playlist(self, playlist: tuple[tuple[str, int], ...], shuffle: bool) -> None:
        self._set_pause(True)
        self._set_volume(0.0)
        self._send(["playlist-clear"])
        for idx, (path_str, _mtime) in enumerate(playlist):
            mode = "replace" if idx == 0 else "append"
            self._send(["loadfile", path_str, mode])
        self._send(["set_property", "loop-playlist", "inf"])
        self._send(["set_property", "loop-file", "no"])
        if shuffle and len(playlist) > 1:
            self._send(["playlist-shuffle"])
            self._send(["playlist-play-index", 0])
        self._current_playlist = playlist
        self._is_paused = True
        log.info("Loaded playlist (%d tracks): %s", len(playlist), Path(playlist[0][0]).name)

    def _run(self) -> None:
        while not self._stop.is_set():
            self._wake.clear()
            if not self._ensure_mpv():
                self._wake.wait(timeout=1.0)
                continue

            with self._lock:
                d_pl = self._desired_playlist
                d_shuffle = self._desired_shuffle
                d_play = self._desired_playing
                d_vol = self._desired_volume
                fade_in_ms = self._fade_in_ms
                fade_out_ms = self._fade_out_ms
                duck_ms = self._duck_ms

            if d_pl != self._current_playlist:
                if not self._is_paused and self._current_volume > 0.5:
                    self._fade_to(0.0, min(fade_out_ms, 900), lambda: False)
                if not self._is_paused:
                    self._set_pause(True)
                self._set_volume(0.0)

                if not d_pl:
                    self._send(["stop"])
                    self._send(["playlist-clear"])
                    self._current_playlist = ()
                    self._is_paused = True
                else:
                    self._load_playlist(d_pl, d_shuffle)
                continue

            if d_pl:
                if d_play:
                    was_paused = self._is_paused
                    if self._is_paused:
                        self._set_volume(self._current_volume)
                        self._set_pause(False)
                    if abs(self._current_volume - d_vol) >= 0.5:
                        dur = fade_in_ms if was_paused else duck_ms
                        def abort_vol_change() -> bool:
                            with self._lock:
                                return (
                                    (not self._desired_playing)
                                    or (self._desired_playlist != d_pl)
                                    or (abs(self._desired_volume - d_vol) >= 0.5)
                                )
                        self._fade_to(d_vol, dur, abort_vol_change)
                        continue
                else:
                    if not self._is_paused:
                        def abort_fade_out() -> bool:
                            with self._lock:
                                return self._desired_playing and (self._desired_playlist == d_pl)
                        completed = self._fade_to(0.0, fade_out_ms, abort_fade_out)
                        if completed:
                            self._set_pause(True)
                        continue

            self._wake.wait(timeout=1.0)


class InotifyWatcher(threading.Thread):
    IN_MODIFY = 0x00000002
    IN_ATTRIB = 0x00000004
    IN_CLOSE_WRITE = 0x00000008
    IN_MOVED_FROM = 0x00000040
    IN_MOVED_TO = 0x00000080
    IN_CREATE = 0x00000100
    IN_DELETE = 0x00000200

    def __init__(self, dirs: list[Path], callback, stop_event: threading.Event) -> None:
        super().__init__(name="inotify-watcher", daemon=True)
        self.dirs = dirs
        self.callback = callback
        self.stop_event = stop_event

    def run(self) -> None:
        libc = ctypes.CDLL("libc.so.6", use_errno=True)
        fd = libc.inotify_init1(0o0004000 | 0o2000000)
        if fd < 0:
            return
        mask = (
            self.IN_MODIFY
            | self.IN_ATTRIB
            | self.IN_CLOSE_WRITE
            | self.IN_MOVED_FROM
            | self.IN_MOVED_TO
            | self.IN_CREATE
            | self.IN_DELETE
        )
        watched = 0
        for d in self.dirs:
            if d.is_dir():
                if libc.inotify_add_watch(fd, os.fsencode(str(d)), mask) >= 0:
                    watched += 1
        if watched == 0:
            os.close(fd)
            return

        try:
            while not self.stop_event.is_set():
                r, _, _ = select.select([fd], [], [], 0.5)
                if not r:
                    continue
                try:
                    buf = os.read(fd, 4096)
                except BlockingIOError:
                    continue
                if buf:
                    offset = 0
                    triggered = False
                    while offset + 16 <= len(buf):
                        _wd, _mask, _cookie, length = struct.unpack_from("iIII", buf, offset)
                        offset += 16 + length
                        triggered = True
                    if triggered:
                        self.callback("fs_change")
        finally:
            os.close(fd)


def current_mpv_track_info(tracks: list[dict[str, Any]]) -> tuple[str, str]:
    path_res = mpv_ipc_command(["get_property", "path"])
    pos_res = mpv_ipc_command(["get_property", "playlist-pos"])
    count_res = mpv_ipc_command(["get_property", "playlist-count"])

    cur_path = (path_res or {}).get("data")
    pos = (pos_res or {}).get("data")
    count = (count_res or {}).get("data")

    title = "ninguna"
    if cur_path:
        for t in tracks:
            if str(t["path"]) == str(cur_path):
                title = t["title"]
                break
        else:
            title = Path(str(cur_path)).stem
    elif tracks:
        title = tracks[0]["title"]

    pos_str = f"{pos + 1}/{count}" if isinstance(pos, int) and isinstance(count, int) and count > 0 else f"0/{len(tracks)}"
    return title, pos_str


class AmbientDesktopDaemon:
    def __init__(self, exit_on_stdin_eof: bool = False) -> None:
        self.exit_on_stdin_eof = exit_on_stdin_eof
        self.stop_event = threading.Event()
        self.eval_lock = threading.Lock()
        self.mpv = MpvWorker(MPV_IPC_PATH)
        self.last_state_sig: tuple[Any, ...] | None = None

    def run(self) -> None:
        signal.signal(signal.SIGTERM, self._handle_signal)
        signal.signal(signal.SIGINT, self._handle_signal)
        atexit.register(self.mpv.stop)

        if self.exit_on_stdin_eof:
            threading.Thread(target=self._watch_stdin, name="stdin-eof", daemon=True).start()

        self.mpv.start()

        cfg = load_config()
        bg_dir = Path(os.path.expanduser(cfg.get("background_link", "~/.local/state/omarchy/current/background"))).parent

        InotifyWatcher([bg_dir, DATA_DIR], self.evaluate, self.stop_event).start()
        threading.Thread(target=self._hypr_event_loop, name="hypr-events", daemon=True).start()

        self.evaluate("startup")

        while not self.stop_event.is_set():
            self.stop_event.wait(timeout=1.5)
            if not self.stop_event.is_set():
                self.evaluate("poll")

        log.info("Shutting down ambient desktop audio daemon")
        self.mpv.stop()
        try:
            STATE_PATH.unlink(missing_ok=True)
        except OSError:
            pass

    def _watch_stdin(self) -> None:
        try:
            fd = sys.stdin.fileno()
            while not self.stop_event.is_set():
                r, _, _ = select.select([fd], [], [], 0.5)
                if r:
                    chunk = os.read(fd, 64)
                    if not chunk:
                        self.stop_event.set()
                        return
        except Exception:
            self.stop_event.set()

    def _handle_signal(self, signum: int, _frame: Any) -> None:
        log.info("Received signal %s", signum)
        self.stop_event.set()

    def _hypr_event_loop(self) -> None:
        while not self.stop_event.is_set():
            hypr_dir = find_hypr_dir()
            if not hypr_dir or not (hypr_dir / ".socket2.sock").exists():
                self.stop_event.wait(timeout=1.0)
                continue

            sock_path = hypr_dir / ".socket2.sock"
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                    s.settimeout(1.0)
                    s.connect(str(sock_path))
                    log.info("Connected to Hyprland event socket")
                    buf = b""
                    while not self.stop_event.is_set():
                        try:
                            chunk = s.recv(4096)
                        except socket.timeout:
                            continue
                        if not chunk:
                            break
                        buf += chunk
                        while b"\n" in buf:
                            line, buf = buf.split(b"\n", 1)
                            text = line.decode("utf-8", errors="replace")
                            event_name = text.split(">>", 1)[0]
                            if event_name in HYPR_RELEVANT_EVENTS:
                                self.evaluate(f"hypr:{event_name}")
            except Exception:
                self.stop_event.wait(timeout=1.0)

    def evaluate(self, trigger: str = "manual") -> None:
        with self.eval_lock:
            try:
                cfg = load_config()
            except Exception as exc:
                log.warning("Failed to read config.json: %s", exc)
                return

            bg_path = resolve_background(cfg)
            section, sec_info = detect_section(bg_path, cfg)
            tracks = resolve_tracks_for_wallpaper(bg_path, sec_info, cfg)

            base_vol = float(cfg.get("volume", 55))
            if sec_info and "volume" in sec_info:
                target_vol = float(sec_info["volume"])
            else:
                target_vol = base_vol

            fade_in_ms = int(cfg.get("fade_in_ms", 2000))
            fade_out_ms = int(cfg.get("fade_out_ms", 2500))
            duck_ms = int(cfg.get("duck_ms", 600))
            picker_ratio = max(0.0, min(1.0, float(cfg.get("picker_volume_ratio", 0.55))))
            shuffle = bool((sec_info or {}).get("shuffle", cfg.get("shuffle", False)))

            if MUTED_FLAG.exists():
                should_play = False
                reason = "manually_muted"
            elif not tracks:
                should_play = False
                reason = "no_section_track"
            else:
                should_play, reason = check_desktop_clear()

            effective_vol = target_vol
            if should_play and is_wallpaper_picker_open():
                effective_vol = round(target_vol * picker_ratio, 1)
                reason = "picker_ducked"

            self.mpv.set_target(
                tracks=tracks,
                playing=should_play,
                volume=effective_vol,
                fade_in_ms=fade_in_ms,
                fade_out_ms=fade_out_ms,
                duck_ms=duck_ms,
                shuffle=shuffle,
            )

            cur_title, cur_pos = current_mpv_track_info(tracks)
            sig = (section, cur_title, cur_pos, should_play, reason, effective_vol, target_vol, MUTED_FLAG.exists())
            if sig != self.last_state_sig:
                self.last_state_sig = sig
                log.info(
                    "[%s] section=%s track=%s playing=%s reason=%s vol=%.0f%%",
                    trigger,
                    section or "none",
                    cur_title,
                    should_play,
                    reason,
                    effective_vol,
                )
                state = {
                    "background": str(bg_path) if bg_path else None,
                    "section": section,
                    "title": cur_title if tracks else "",
                    "position": cur_pos,
                    "track_count": len(tracks),
                    "playing": should_play,
                    "reason": reason,
                    "volume": effective_vol,
                    "base_volume": target_vol,
                    "muted": MUTED_FLAG.exists(),
                    "updated_at": time.time(),
                }
                try:
                    tmp = STATE_PATH.with_suffix(".json.tmp")
                    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                    tmp.replace(STATE_PATH)
                except OSError:
                    pass


def cmd_status() -> int:
    cfg = load_config()
    bg = resolve_background(cfg)
    section, sec_info = detect_section(bg, cfg)
    tracks = resolve_tracks_for_wallpaper(bg, sec_info, cfg)
    clear, reason = check_desktop_clear()
    muted = MUTED_FLAG.exists()
    title, pos_str = current_mpv_track_info(tracks)
    state_str = "SONANDO" if (clear and tracks and not muted) else "EN SILENCIO"
    if muted:
        reason = "manually_muted"
    elif not tracks:
        reason = "no_section_track"
    print(f"Data dir:   {DATA_DIR}")
    print(f"Estado:     {state_str} ({reason})")
    print(f"Fondo:      {bg}")
    print(f"Sección:    {section or 'ninguna'}")
    print(f"Pista:      {title} [{pos_str}]")
    print(f"Volumen:    {cfg.get('volume', 55)}%")
    return 0


def cmd_list() -> int:
    cfg = load_config()
    for sec, info in cfg.get("sections", {}).items():
        tracks = resolve_section_tracks(info)
        print(f"\n[{sec}] ({len(tracks)} canciones)")
        for i, t in enumerate(tracks, 1):
            print(f"  {i}. {t['title']}")
    return 0


def cmd_skip(direction: str) -> int:
    cmd = "playlist-next" if direction == "next" else "playlist-prev"
    res = mpv_ipc_command([cmd, "force"])
    if not res or res.get("error") != "success":
        print("No se pudo cambiar de canción.", file=sys.stderr)
        return 1
    time.sleep(0.15)
    cfg = load_config()
    bg = resolve_background(cfg)
    _sec, sec_info = detect_section(bg, cfg)
    title, pos_str = current_mpv_track_info(resolve_tracks_for_wallpaper(bg, sec_info, cfg))
    print(f"Pista actual: {title} [{pos_str}]")
    return 0


def cmd_toggle(mode: str) -> int:
    if mode == "mute":
        MUTED_FLAG.touch()
        print("Ambient Desktop audio: SILENCIADO")
    elif mode == "unmute":
        MUTED_FLAG.unlink(missing_ok=True)
        print("Ambient Desktop audio: ACTIVADO")
    else:
        if MUTED_FLAG.exists():
            MUTED_FLAG.unlink(missing_ok=True)
            print("Ambient Desktop audio: ACTIVADO")
        else:
            MUTED_FLAG.touch()
            print("Ambient Desktop audio: SILENCIADO")
    return 0


def cmd_volume(value: int) -> int:
    value = max(0, min(100, value))
    cfg = load_config()
    cfg["volume"] = value
    save_config(cfg)
    print(f"Volumen actualizado a {value}%")
    return 0


def slugify(text: str) -> str:
    return re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")[:40] or "track"


def download_and_normalize(source: str, out_file: Path, title: str | None) -> str:
    is_url = (
        source.startswith("http://")
        or source.startswith("https://")
        or "youtube.com/" in source
        or "youtu.be/" in source
    )
    if is_url and not source.startswith("http"):
        source = "https://" + source

    with tempfile.TemporaryDirectory(prefix="wa-dl-") as tmpdir:
        tmp_path = Path(tmpdir)
        detected_title = title
        if is_url:
            if not detected_title:
                meta = subprocess.run(
                    ["yt-dlp", "--dump-json", "--no-playlist", source],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if meta.returncode == 0 and meta.stdout.strip():
                    try:
                        detected_title = json.loads(meta.stdout.splitlines()[0]).get("title")
                    except Exception:
                        pass
            subprocess.run(
                ["yt-dlp", "-q", "-f", "bestaudio/best", "--no-playlist", "-o", str(tmp_path / "src.%(ext)s"), source],
                check=True,
            )
            candidates = list(tmp_path.glob("src.*"))
            if not candidates:
                raise RuntimeError("Failed to download audio.")
            src_file = candidates[0]
        else:
            src_file = Path(os.path.expanduser(source)).resolve()
            if not src_file.is_file():
                raise FileNotFoundError(f"File not found: {src_file}")
            if not detected_title:
                detected_title = src_file.stem

        out_file.parent.mkdir(parents=True, exist_ok=True)
        tmp_out = out_file.with_name(out_file.stem + ".tmp.opus")
        subprocess.run(
            [
                "ffmpeg", "-y", "-i", str(src_file), "-vn",
                "-af", "loudnorm=I=-16:TP=-1.5:LRA=11",
                "-c:a", "libopus", "-b:a", "160k",
                "-f", "opus", str(tmp_out), "-loglevel", "error",
            ],
            check=True,
        )
        shutil.move(str(tmp_out), str(out_file))
        return detected_title or out_file.stem


def cmd_fetch_tracks() -> int:
    cfg = load_config()
    jobs: list[tuple[Path, str, str]] = []
    seen: set[Path] = set()
    for sec_info in cfg.get("sections", {}).values():
        for entry in sec_info.get("tracks", []):
            rel = entry.get("file")
            src = entry.get("source")
            if not rel or not src:
                continue
            dst = Path(os.path.expanduser(rel))
            if not dst.is_absolute():
                dst = DATA_DIR / dst
            if dst in seen or (dst.is_file() and dst.stat().st_size > 100_000):
                continue
            seen.add(dst)
            jobs.append((dst, src, entry.get("title", dst.stem)))
    if not jobs:
        print("Todas las pistas configuradas ya están descargadas.")
        return 0
    print(f"Descargando {len(jobs)} pistas faltantes en {DATA_DIR} ...")
    failed = 0
    with ThreadPoolExecutor(max_workers=6) as ex:
        futs = {ex.submit(download_and_normalize, src, dst, title): (dst, title) for dst, src, title in jobs}
        for fut in as_completed(futs):
            dst, title = futs[fut]
            try:
                fut.result()
                print(f"  OK: {dst.name} ({title})")
            except Exception as exc:
                failed += 1
                print(f"  FAIL: {dst.name} -> {exc}", file=sys.stderr)
    return 1 if failed else 0


def cmd_add_or_set(section: str, source: str, title: str | None, replace: bool) -> int:
    slug = section.strip().lower()
    cfg = load_config()
    sec_entry = cfg.setdefault("sections", {}).setdefault(slug, {"tracks": []})
    tracks = sec_entry.get("tracks") if isinstance(sec_entry.get("tracks"), list) else []
    next_num = 1 if replace else (len(tracks) + 1)
    out_file = AUDIO_DIR / slug / f"{next_num:02d}-{slugify(title or 'track')}.opus"
    final_title = download_and_normalize(source, out_file, title)
    if not title:
        better = AUDIO_DIR / slug / f"{next_num:02d}-{slugify(final_title)}.opus"
        if better != out_file:
            shutil.move(str(out_file), str(better))
            out_file = better
    rel_file = str(out_file.relative_to(DATA_DIR))
    new_entry = {"title": final_title, "file": rel_file, "source": source}
    sec_entry["tracks"] = [new_entry] if replace else tracks + [new_entry]
    save_config(cfg)
    print(f"Guardado en '{slug}': {final_title} ({rel_file})")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="ambient-desktop", description="Ambient Desktop audio engine")
    sub = parser.add_subparsers(dest="command")

    p_daemon = sub.add_parser("daemon", help="Run audio daemon")
    p_daemon.add_argument("--exit-on-stdin-eof", action="store_true", help="Exit when stdin closes")

    sub.add_parser("status", help="Show status")
    sub.add_parser("list", help="List configured tracks")
    sub.add_parser("next", help="Next track")
    sub.add_parser("prev", help="Previous track")
    sub.add_parser("toggle", help="Toggle mute")
    sub.add_parser("mute", help="Mute audio")
    sub.add_parser("unmute", help="Unmute audio")
    sub.add_parser("fetch-tracks", help="Download any missing tracks from config.json")

    p_vol = sub.add_parser("volume", help="Set volume (0-100)")
    p_vol.add_argument("level", type=int)

    p_add = sub.add_parser("add", help="Add track to section")
    p_add.add_argument("section")
    p_add.add_argument("source")
    p_add.add_argument("--title", default=None)

    p_set = sub.add_parser("set", help="Replace section with single track")
    p_set.add_argument("section")
    p_set.add_argument("source")
    p_set.add_argument("--title", default=None)

    args = parser.parse_args()
    cmd = args.command or "status"

    if cmd == "daemon":
        AmbientDesktopDaemon(exit_on_stdin_eof=args.exit_on_stdin_eof).run()
        return 0
    if cmd == "status":
        return cmd_status()
    if cmd == "list":
        return cmd_list()
    if cmd in ("next", "prev"):
        return cmd_skip(cmd)
    if cmd in ("toggle", "mute", "unmute"):
        return cmd_toggle(cmd)
    if cmd == "volume":
        return cmd_volume(args.level)
    if cmd == "fetch-tracks":
        return cmd_fetch_tracks()
    if cmd == "add":
        return cmd_add_or_set(args.section, args.source, args.title, replace=False)
    if cmd == "set":
        return cmd_add_or_set(args.section, args.source, args.title, replace=True)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
