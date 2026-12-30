import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui

BarWidget {
  id: root
  moduleName: "samfortachon.ambient-desktop"
  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  property bool popupOpen: false
  property bool audioPlaying: false
  property bool audioMuted: false
  property string audioReason: ""
  property string sectionName: ""
  property string trackTitle: ""
  property int trackVolume: 55
  property bool autoHideOn: true
  property int idleSec: 3

  readonly property string runtimeDir: Quickshell.env("XDG_RUNTIME_DIR") || "/tmp"

  function close() { popupOpen = false }

  function callService(method, args) {
    if (Commons.IpcRegistry) Commons.IpcRegistry.call("samfortachon.ambient-desktop", method, args || [])
  }

  function parseAudioState(raw) {
    var data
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
    var data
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

  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: root.audioMuted ? "\u{F075B}" : "\u{F075A}"
    active: root.audioPlaying && !root.audioMuted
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

  PopupCard {
    id: popup
    anchorItem: root
    bar: root.bar
    owner: root
    open: root.popupOpen
    contentWidth: popup.fittedContentWidth(Style.space(280))
    contentHeight: popup.fittedContentHeight(column.implicitHeight)

    Column {
      id: column
      width: parent.width
      spacing: Style.space(8)

      Row {
        width: parent.width
        spacing: Style.space(8)

        Text {
          textFormat: Text.PlainText
          text: strings.t("title")
          color: Commons.Color.popups.text
          font.family: Style.font.family
          font.pixelSize: Style.font.subtitle
          font.bold: true
        }

        Item { width: Style.space(4); height: 1 }

        Text {
          textFormat: Text.PlainText
          text: root.audioMuted
            ? strings.t("muted")
            : (root.audioReason === "picker_ducked"
              ? strings.t("ducked")
              : (root.audioPlaying ? strings.t("playing") : strings.t("silenced")))
          color: root.audioPlaying && !root.audioMuted ? Commons.Color.accent : Util.alpha(Commons.Color.popups.text, 0.65)
          font.family: Style.font.family
          font.pixelSize: Style.font.body
        }
      }

      Text {
        width: parent.width
        textFormat: Text.PlainText
        text: root.trackTitle || strings.t("noTrack")
        elide: Text.ElideRight
        color: Commons.Color.popups.text
        font.family: Style.font.family
        font.pixelSize: Style.font.body
      }

      Row {
        width: parent.width
        spacing: Style.space(6)

        Button {
          text: "\u{F04AE}"
          onClicked: root.callService("prevTrack", [])
        }

        Button {
          text: root.audioMuted ? strings.t("unmute") : strings.t("mute")
          onClicked: root.callService("toggleMute", [])
        }

        Button {
          text: "\u{F04AD}"
          onClicked: root.callService("nextTrack", [])
        }
      }

      Row {
        width: parent.width
        spacing: Style.space(6)

        Text {
          anchors.verticalCenter: parent.verticalCenter
          textFormat: Text.PlainText
          text: strings.t("volume") + ": " + Commons.I18n.formatNumber(root.trackVolume) + "%"
          color: Commons.Color.popups.text
          font.family: Style.font.family
          font.pixelSize: Style.font.body
        }

        Button {
          text: "-"
          onClicked: root.callService("setVolume", [String(Math.max(0, root.trackVolume - 5))])
        }

        Button {
          text: "+"
          onClicked: root.callService("setVolume", [String(Math.min(100, root.trackVolume + 5))])
        }
      }

      Row {
        width: parent.width
        spacing: Style.space(8)

        Text {
          anchors.verticalCenter: parent.verticalCenter
          textFormat: Text.PlainText
          text: strings.t("autoHide") + " (" + strings.t("autoHideDetail").arg(Commons.I18n.formatNumber(root.idleSec)) + ")"
          color: Commons.Color.popups.text
          font.family: Style.font.family
          font.pixelSize: Style.font.body
        }

        Button {
          text: root.autoHideOn ? "ON" : "OFF"
          onClicked: root.callService("toggleAutoHide", [])
        }
      }
    }
  }
}
