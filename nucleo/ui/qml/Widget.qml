import QtQuick
import QtQuick.Controls
import "components"

Window {
    id: root
    BridgeFallback { id: fallbackBridge; nodeModel: graphNodeModel; edgeModel: graphEdgeModel; activityModel: activityModel; commandModel: commandModel; statusModel: statusModel }
    property var bridge: fallbackBridge
    width: bridge.widgetMode === "collapsed" ? 300 : (bridge.widgetMode === "expanded" ? 520 : 390)
    height: bridge.widgetMode === "collapsed" ? 132 : (bridge.widgetMode === "expanded" ? 330 : 220)
    minimumWidth: 280
    minimumHeight: 120
    visible: true
    color: "transparent"
    title: "JARVIS Voice Core"
    flags: Qt.FramelessWindowHint | Qt.Window

    Rectangle {
        id: shell
        anchors.fill: parent
        anchors.margins: 8
        radius: 10
        color: Qt.rgba(5/255, 7/255, 11/255, 0.86)
        border.width: 1
        border.color: bridge.state === "error" ? Qt.rgba(1, 77/255, 103/255, 0.58) : Qt.rgba(0, 229/255, 1, 0.22)

        Rectangle {
            anchors.fill: parent
            radius: parent.radius
            color: "transparent"
            border.width: 1
            border.color: Qt.rgba(255/255, 184/255, 0, bridge.state === "reasoning" || bridge.state === "understanding" ? 0.26 : 0.05)
        }

        MouseArea {
            anchors.fill: parent
            property real ox: 0
            property real oy: 0
            onPressed: { ox = mouse.x; oy = mouse.y }
            onPositionChanged: { root.x += mouse.x - ox; root.y += mouse.y - oy }
            onDoubleClicked: bridge.openCommandCenter()
        }

        Row {
            anchors.fill: parent
            anchors.margins: 12
            spacing: 12

            Item {
                width: bridge.widgetMode === "collapsed" ? 104 : 148
                height: parent.height
                NeuralField {
                    anchors.centerIn: parent
                    width: Math.min(parent.width, parent.height) * 1.05
                    height: width
                    audioIntensity: bridge.audioIntensity
                    state: bridge.micMuted ? "error" : bridge.state
                    theme: bridge.theme
                    compactMode: true
                    reducedMotion: bridge.reducedMotion
                    effectsIntensity: bridge.effectsIntensity
                    particleDensity: bridge.widgetMode === "collapsed" ? 0.50 : 0.72
                }
            }

            Column {
                width: parent.width - 170
                anchors.verticalCenter: parent.verticalCenter
                spacing: bridge.widgetMode === "collapsed" ? 7 : 10

                Row {
                    width: parent.width
                    spacing: 8
                    Text {
                        text: "JARVIS"
                        color: bridge.theme.text || "#EAF6FF"
                        font.pixelSize: bridge.widgetMode === "collapsed" ? 19 : 24
                        font.bold: true
                        width: parent.width - 106
                        elide: Text.ElideRight
                    }
                    Rectangle {
                        width: 10
                        height: 10
                        radius: 5
                        anchors.verticalCenter: parent.verticalCenter
                        color: bridge.micMuted ? (bridge.theme.warning || "#FF8A00") : (bridge.theme.success || "#00E38C")
                        border.color: Qt.rgba(1,1,1,0.25)
                    }
                    Text {
                        text: bridge.connectionStatus.toUpperCase()
                        color: bridge.theme.text_dim || "#89A6C6"
                        font.pixelSize: 10
                        anchors.verticalCenter: parent.verticalCenter
                    }
                }

                StatusIndicator { state: bridge.micMuted ? "error" : bridge.state; text: bridge.micMuted ? "MIC MUTED" : bridge.statusText; theme: bridge.theme; height: 22; width: parent.width }
                VoiceWaveform { visible: bridge.widgetMode !== "collapsed"; width: parent.width; height: 36; intensity: bridge.audioIntensity; mode: bridge.state; theme: bridge.theme }

                Row {
                    width: parent.width
                    spacing: 8
                    GlassButton { text: bridge.micMuted ? "ON" : "MIC"; active: !bridge.micMuted; theme: bridge.theme; tip: bridge.micMuted ? "Unmute microphone intent" : "Mute microphone intent"; onClicked: bridge.toggleMicMuted() }
                    GlassButton { text: "CFG"; theme: bridge.theme; tip: "Open voice settings"; onClicked: bridge.openCommandCenter() }
                    GlassButton { text: bridge.widgetMode === "expanded" ? "MIN" : "MAX"; theme: bridge.theme; tip: "Toggle expanded widget"; onClicked: bridge.setWidgetMode(bridge.widgetMode === "expanded" ? "compact" : "expanded") }
                    GlassButton { text: bridge.wakeWordEnabled ? "WK" : "OFF"; active: bridge.wakeWordEnabled; theme: bridge.theme; tip: "Wake word listening intent"; onClicked: bridge.setWakeWordEnabled(!bridge.wakeWordEnabled) }
                }

                Text {
                    visible: bridge.widgetMode === "expanded"
                    width: parent.width
                    text: bridge.responseText
                    color: bridge.theme.text_dim || "#89A6C6"
                    font.pixelSize: 12
                    maximumLineCount: 2
                    elide: Text.ElideRight
                    wrapMode: Text.WordWrap
                }
            }
        }
    }
}
