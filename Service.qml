import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons as Commons

// Unified Omarchy shell service for Ambient Desktop:
// 1. Mouse-only auto-hide for the status bar (ignores keyboard typing).
// 2. Per-wallpaper ambient audio daemon (fade-out on open windows, fade-in on
//    clear desktop, automatic ducking while Slant wallpaper picker is open).
Item {
  id: root

  property int idleSeconds: 3
  property bool autoHideEnabled: true
  property bool audioEnabled: true
  property bool desiredBarHidden: false
  property bool appliedBarHidden: false
  property bool hasAppliedBar: false
  property bool pendingBarSync: false
  property string lastEvent: "init"

  readonly property string home: Quickshell.env("HOME")
  readonly property string runtimeDir: Quickshell.env("XDG_RUNTIME_DIR") || (home + "/.cache/omarchy/ambient-desktop")
  readonly property string cursorScript: decodeURIComponent(Qt.resolvedUrl("scripts/cursor_watch.py").toString().replace(/^file:\/\//, ""))
  readonly property string ambienceScript: decodeURIComponent(Qt.resolvedUrl("scripts/ambience_daemon.py").toString().replace(/^file:\/\//, ""))
  readonly property string statusOutPath: runtimeDir + "/omarchy-ambient-desktop-service.json"

  function logEvent(evt) {
    lastEvent = evt
    console.log("ambient-desktop:", evt)
    writeServiceState()
  }

  function writeServiceState() {
    const payload = JSON.stringify({
      autoHideEnabled: root.autoHideEnabled,
      idleSeconds: root.idleSeconds,
      barsHidden: root.appliedBarHidden,
      audioEnabled: root.audioEnabled,
      cursorWatcherRunning: cursorWatcher.running,
      ambienceRunning: ambienceDaemon.running,
      lastEvent: root.lastEvent
    })
    stateWriter.command = [
      "bash",
      "-c",
      'mkdir -p "$(dirname "$2")" && printf "%s\n" "$1" > "$2.tmp" && mv "$2.tmp" "$2"',
      "bash",
      payload,
      root.statusOutPath
    ]
    if (!stateWriter.running) stateWriter.running = true
  }

  function syncBars(hidden) {
    desiredBarHidden = hidden
    if (barToggleProc.running) {
      pendingBarSync = true
      return
    }
    if (hasAppliedBar && appliedBarHidden === desiredBarHidden) return

    appliedBarHidden = desiredBarHidden
    hasAppliedBar = true
    pendingBarSync = false

    barToggleProc.command = ["omarchy-toggle-bar", desiredBarHidden ? "on" : "off"]
    barToggleProc.running = true
    writeServiceState()
  }

  function runAmbienceCli(args) {
    const cmd = ["/usr/bin/python3", root.ambienceScript]
    for (let i = 0; i < args.length; i++) cmd.push(String(args[i]))
    Commons.Util.execArgv(cmd)
  }

  // --------------------------------------------------- mouse-only bar watcher

  Process {
    id: cursorWatcher
    command: ["/usr/bin/python3", root.cursorScript, String(Math.max(1, root.idleSeconds))]
    stdinEnabled: true
    running: root.autoHideEnabled && root.idleSeconds > 0
    stdout: SplitParser {
      onRead: function(line) {
        const cmd = String(line || "").trim()
        if (cmd === "hide") {
          root.logEvent("mouse-idle-hide")
          root.syncBars(true)
        } else if (cmd === "show") {
          root.logEvent("mouse-move-show")
          root.syncBars(false)
        }
      }
    }
    onExited: function(exitCode) {
      if (root.autoHideEnabled && exitCode !== 0) cursorRestart.restart()
    }
  }

  Timer {
    id: cursorRestart
    interval: 2000
    repeat: false
    onTriggered: if (root.autoHideEnabled) cursorWatcher.running = true
  }

  // ------------------------------------------------ wallpaper ambience daemon

  Process {
    id: ambienceDaemon
    command: ["/usr/bin/python3", root.ambienceScript, "daemon", "--exit-on-stdin-eof"]
    stdinEnabled: true
    running: root.audioEnabled
    onExited: function(exitCode) {
      if (root.audioEnabled && exitCode !== 0) ambienceRestart.restart()
    }
  }

  Timer {
    id: ambienceRestart
    interval: 3000
    repeat: false
    onTriggered: if (root.audioEnabled) ambienceDaemon.running = true
  }

  // ------------------------------------------------------------------ helpers

  Process {
    id: barToggleProc
    onExited: {
      if (root.pendingBarSync || root.appliedBarHidden !== root.desiredBarHidden) {
        root.pendingBarSync = false
        root.syncBars(root.desiredBarHidden)
      }
    }
  }

  Process {
    id: stateWriter
  }

  // ---------------------------------------------------------------------- IPC

  Commons.ShellIpc {
    target: "io.github.samfortachon.ambient-desktop"

    function status(): string {
      return JSON.stringify({
        autoHideEnabled: root.autoHideEnabled,
        idleSeconds: root.idleSeconds,
        barsHidden: root.appliedBarHidden,
        audioEnabled: root.audioEnabled,
        cursorWatcherRunning: cursorWatcher.running,
        ambienceRunning: ambienceDaemon.running,
        lastEvent: root.lastEvent
      })
    }

    function toggleAutoHide(): string {
      root.autoHideEnabled = !root.autoHideEnabled
      if (!root.autoHideEnabled) root.syncBars(false)
      root.logEvent(root.autoHideEnabled ? "autohide-on" : "autohide-off")
      return root.autoHideEnabled ? "enabled" : "disabled"
    }

    function setAutoHide(value: string): string {
      const next = String(value).toLowerCase() === "true" || value === "1"
      root.autoHideEnabled = next
      if (!next) root.syncBars(false)
      root.logEvent(next ? "autohide-on" : "autohide-off")
      return root.autoHideEnabled ? "enabled" : "disabled"
    }

    function toggleMute(): string {
      root.runAmbienceCli(["toggle"])
      return "ok"
    }

    function nextTrack(): string {
      root.runAmbienceCli(["next"])
      return "ok"
    }

    function prevTrack(): string {
      root.runAmbienceCli(["prev"])
      return "ok"
    }

    function setVolume(level: string): string {
      const num = parseInt(level, 10)
      if (isNaN(num)) return "invalid"
      root.runAmbienceCli(["volume", String(Math.max(0, Math.min(100, num)))])
      return "ok"
    }
  }

  Component.onCompleted: {
    logEvent("started")
    syncBars(false)
  }
}
