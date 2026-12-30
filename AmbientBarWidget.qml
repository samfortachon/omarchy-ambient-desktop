import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons as Commons
import qs.Ui as Ui

Ui.BarWidget {
  id: root
  moduleName: "io.github.samfortachon.ambient-desktop"

  // Support both horizontal and vertical bars cleanly via BarWidget + PluginBarApi.
  implicitWidth: root.vertical ? root.barSize : button.implicitWidth
  implicitHeight: root.vertical ? button.implicitHeight : root.barSize

  property bool popupOpen: false
  property bool audioPlaying: false
  property bool audioMuted: false
  property string audioReason: ""
  property string sectionName: ""
  property string trackTitle: ""
  property int trackVolume: 55
  property bool autoHideOn: true
  property int idleSec: 3

  readonly property string home: Quickshell.env("HOME")
  readonly property string runtimeDir: Quickshell.env("XDG_RUNTIME_DIR") || (home + "/.cache/omarchy/ambient-desktop")
  readonly property color barForeground: root.bar ? root.bar.barForeground : Commons.Color.foreground
  readonly property color mutedPopupText: Commons.Util.alpha(Commons.Color.popups.text, 0.65)

  function close() { popupOpen = false }

  onUnderFullscreenChanged: {
    if (root.underFullscreen && root.popupOpen) root.popupOpen = false
  }

  function callService(method, args) {
    if (Commons.IpcRegistry) {
      Commons.IpcRegistry.call("io.github.samfortachon.ambient-desktop", method, args || [])
    }
  }

  function parseAudioState(raw) {
    let data = null
    try { data = JSON.parse(raw || "{}") } catch (e) { return }
    if (!data || typeof data !== "object") return
    audioPlaying = data.playing === true
    audioMuted = data.muted === true
    audioReason = String(data.reason || "")
    sectionName = String(data.section || "")
    trackTitle = String(data.title || "")
    if (typeof data.base_volume === "number") trackVolume = Math.round(data.base_volume)
    else if (typeof data.volume === "number") trackVolume = Math.round(data.volume)
  }

  function parseServiceState(raw) {
    let data = null
    try { data = JSON.parse(raw || "{}") } catch (e) { return }
    if (!data || typeof data !== "object") return
    if (typeof data.autoHideEnabled === "boolean") autoHideOn = data.autoHideEnabled
    if (typeof data.idleSeconds === "number") idleSec = Math.round(data.idleSeconds)
  }

  Commons.Translations {
    id: strings
    directory: Qt.resolvedUrl("i18n")
  }

  FileView {
    id: audioStateFile
    path: root.runtimeDir + "/wallpaper-ambience-state.json"
    watchChanges: true
    printErrors: false
    onLoaded: root.parseAudioState(text())
    onFileChanged: reload()
  }

  FileView {
    id: serviceStateFile
    path: root.runtimeDir + "/omarchy-ambient-desktop-service.json"
    watchChanges: true
    printErrors: false
    onLoaded: root.parseServiceState(text())
    onFileChanged: reload()
  }

  Ui.WidgetButton {
    id: button
    width: root.vertical ? root.barSize : implicitWidth
    height: root.vertical ? implicitHeight : root.barSize
    x: root.vertical ? 0 : (root.fixedEdge === "end" ? root.width - width : (root.fixedEdge === "start" ? 0 : (root.width - width) / 2))
    y: root.vertical ? (root.fixedEdge === "end" ? root.height - height : (root.fixedEdge === "start" ? 0 : (root.height - height) / 2)) : 0
    bar: root.bar
    foreground: root.barForeground
    text: root.audioMuted ? "\u{F075B}" : "\u{F075A}"
    active: root.audioPlaying && !root.audioMuted
    concealed: root.underFullscreen
    interactive: !root.underFullscreen
    tooltipText: root.trackTitle ? (root.trackTitle + " (" + root.trackVolume + "%)") : strings.t("tooltip")
    onPressed: function(mouseButton) {
      if (mouseButton === Qt.RightButton) {
        root.callService("toggleMute", [])
      } else if (mouseButton === Qt.MiddleButton) {
        root.callService("nextTrack", [])
      } else {
        root.popupOpen = !root.popupOpen
      }
    }
  }

  Ui.PopupCard {
    id: popup
    anchorItem: button
    bar: root.bar
    owner: root
    open: root.popupOpen && !root.underFullscreen
    contentWidth: popup.fittedContentWidth(Commons.Style.space(280))
    contentHeight: popup.fittedContentHeight(column.implicitHeight)

    Column {
      id: column
      width: parent.width
      spacing: Commons.Style.space(8)

      Row {
        width: parent.width
        spacing: Commons.Style.space(8)

        Text {
          textFormat: Text.PlainText
          text: strings.t("title")
          color: Commons.Color.popups.text
          font.family: Commons.Style.font.family
          font.pixelSize: Commons.Style.font.subtitle
          font.bold: true
        }

        Item { width: Commons.Style.space(4); height: 1 }

        Text {
          textFormat: Text.PlainText
          text: root.audioMuted
            ? strings.t("muted")
            : (root.audioReason === "picker_ducked"
              ? strings.t("ducked")
              : (root.audioPlaying ? strings.t("playing") : strings.t("silenced")))
          color: root.audioPlaying && !root.audioMuted ? Commons.Color.accent : root.mutedPopupText
          font.family: Commons.Style.font.family
          font.pixelSize: Commons.Style.font.body
        }
      }

      Text {
        width: parent.width
        textFormat: Text.PlainText
        text: root.trackTitle || strings.t("noTrack")
        elide: Text.ElideRight
        color: Commons.Color.popups.text
        font.family: Commons.Style.font.family
        font.pixelSize: Commons.Style.font.body
      }

      Row {
        width: parent.width
        spacing: Commons.Style.space(6)

        Ui.Button {
          text: "\u{F04AE}"
          onClicked: root.callService("prevTrack", [])
        }

        Ui.Button {
          text: root.audioMuted ? strings.t("unmute") : strings.t("mute")
          onClicked: root.callService("toggleMute", [])
        }

        Ui.Button {
          text: "\u{F04AD}"
          onClicked: root.callService("nextTrack", [])
        }
      }

      Row {
        width: parent.width
        spacing: Commons.Style.space(6)

        Text {
          anchors.verticalCenter: parent.verticalCenter
          textFormat: Text.PlainText
          text: strings.t("volume") + ": " + Commons.I18n.formatNumber(root.trackVolume) + "%"
          color: Commons.Color.popups.text
          font.family: Commons.Style.font.family
          font.pixelSize: Commons.Style.font.body
        }

        Ui.Button {
          text: "-"
          onClicked: root.callService("setVolume", [String(Math.max(0, root.trackVolume - 5))])
        }

        Ui.Button {
          text: "+"
          onClicked: root.callService("setVolume", [String(Math.min(100, root.trackVolume + 5))])
        }
      }

      Row {
        width: parent.width
        spacing: Commons.Style.space(8)

        Text {
          anchors.verticalCenter: parent.verticalCenter
          textFormat: Text.PlainText
          text: strings.t("autoHide") + " (" + strings.t("autoHideDetail").arg(Commons.I18n.formatNumber(root.idleSec)) + ")"
          color: Commons.Color.popups.text
          font.family: Commons.Style.font.family
          font.pixelSize: Commons.Style.font.body
        }

        Ui.Button {
          text: root.autoHideOn ? "ON" : "OFF"
          onClicked: root.callService("toggleAutoHide", [])
        }
      }
    }
  }
}
