#!/usr/bin/env python3
"""
Mouse-only idle watcher for Omarchy's samfortachon.auto-hide-bars plugin.

Queries Hyprland's UNIX socket `cursorpos` directly (no subprocesses, no
keyboard wakeups). Emits `hide` after `idle_seconds` without mouse movement,
and `show` immediately when the pointer moves. Exits cleanly when stdin closes.
"""

from __future__ import annotations

import os
import select
import socket
import sys
import time
from pathlib import Path

RUNTIME_DIR = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))


def find_hypr_socket() -> Path | None:
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
    hypr_root = RUNTIME_DIR / "hypr"
    if sig:
        p = hypr_root / sig / ".socket.sock"
        if p.exists():
            return p
    if not hypr_root.is_dir():
        return None
    cands = [d / ".socket.sock" for d in hypr_root.iterdir() if (d / ".socket.sock").exists()]
    if not cands:
        return None
    cands.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return cands[0]


def get_cursor_pos(sock_path: Path) -> tuple[int, int] | None:
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(0.3)
            s.connect(str(sock_path))
            s.sendall(b"cursorpos")
            raw = s.recv(128).decode("utf-8", errors="ignore").strip()
        parts = raw.split(",")
        if len(parts) == 2:
            return int(parts[0].strip()), int(parts[1].strip())
    except Exception:
        return None
    return None


def main() -> int:
    idle_seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 3.0
    threshold_px = 2
    poll_s = 0.1

    sock_path = find_hypr_socket()
    last_pos: tuple[int, int] | None = None
    last_move = time.monotonic()
    hidden = False

    stdin_fd = sys.stdin.fileno()

    while True:
        # Exit immediately if omarchy-shell closes our stdin pipe.
        r, _, _ = select.select([stdin_fd], [], [], poll_s)
        if r:
            try:
                chunk = os.read(stdin_fd, 64)
                if not chunk:
                    return 0
            except OSError:
                return 0

        if sock_path is None or not sock_path.exists():
            sock_path = find_hypr_socket()
            continue

        pos = get_cursor_pos(sock_path)
        if pos is None:
            sock_path = find_hypr_socket()
            continue

        now = time.monotonic()
        if last_pos is None:
            last_pos = pos
            last_move = now
            continue

        dist = abs(pos[0] - last_pos[0]) + abs(pos[1] - last_pos[1])
        if dist >= threshold_px:
            last_pos = pos
            last_move = now
            if hidden:
                hidden = False
                print("show", flush=True)
        elif not hidden and (now - last_move) >= idle_seconds:
            hidden = True
            print("hide", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
