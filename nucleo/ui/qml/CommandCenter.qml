import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "components"
import "pages"

Window {
    id: root
    BridgeFallback { id: fallbackBridge; nodeModel: graphNodeModel; edgeModel: graphEdgeModel; activityModel: activityModel }
    property var bridge: fallbackBridge
    width: 1180
    height: 760
    minimumWidth: 980
    minimumHeight: 620
    title: "JARVIS Voice Console"
    visible: true
    color: bridge.theme.background || "#05070B"

    Rectangle {
        anchors.fill: parent
        color: bridge.theme.background || "#05070B"

        RowLayout {
            anchors.fill: parent
            anchors.margins: 14
            spacing: 14

            Rectangle {
                Layout.preferredWidth: 178
                Layout.fillHeight: true
                radius: 8
                color: Qt.rgba(10/255, 15/255, 23/255, 0.78)
                border.width: 1
                border.color: Qt.rgba(0, 229/255, 1, 0.12)

                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 12
                    spacing: 12

                    NeuralField { Layout.alignment: Qt.AlignHCenter; Layout.preferredWidth: 132; Layout.preferredHeight: 132; compactMode: true; audioIntensity: bridge.audioIntensity; state: bridge.state; theme: bridge.theme; reducedMotion: bridge.reducedMotion; effectsIntensity: bridge.effectsIntensity; particleDensity: 0.62 }
                    Text { text: "JARVIS"; color: bridge.theme.text; font.pixelSize: 24; font.bold: true; Layout.alignment: Qt.AlignHCenter }
                    StatusIndicator { state: bridge.micMuted ? "error" : bridge.state; text: bridge.micMuted ? "MIC MUTED" : bridge.statusText; theme: bridge.theme; Layout.fillWidth: true; Layout.preferredHeight: 24 }

                    Repeater {
                        model: ["Voice", "Commands", "Memory", "Activity", "Status", "Settings"]
                        delegate: GlassButton {
                            Layout.fillWidth: true
                            width: parent.width
                            height: 36
                            text: modelData
                            active: stack.currentIndex === index
                            theme: bridge.theme
                            tip: "Open " + modelData
                            onClicked: stack.currentIndex = index
                        }
                    }
                    Item { Layout.fillHeight: true }
                    VoiceWaveform { Layout.fillWidth: true; Layout.preferredHeight: 48; intensity: bridge.audioIntensity; mode: bridge.state; theme: bridge.theme }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                Layout.fillHeight: true
                radius: 8
                color: Qt.rgba(7/255, 11/255, 17/255, 0.74)
                border.width: 1
                border.color: Qt.rgba(45/255, 124/255, 1, 0.13)

                StackLayout {
                    id: stack
                    anchors.fill: parent
                    VoicePage { }
                    CommandsPage { }
                    MemoryPage { }
                    ActivityPage { }
                    SystemPage { }
                    SettingsPage { }
                }
            }

            Rectangle {
                Layout.preferredWidth: 286
                Layout.fillHeight: true
                radius: 8
                color: Qt.rgba(10/255, 15/255, 23/255, 0.72)
                border.width: 1
                border.color: Qt.rgba(255/255, 184/255, 0, 0.10)
                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 12
                    spacing: 10
                    Text { text: "Runtime Pulse"; color: bridge.theme.text; font.pixelSize: 16; font.bold: true }
                    Repeater {
                        model: bridge.statusModel
                        delegate: Rectangle {
                            Layout.fillWidth: true
                            height: 34
                            radius: 7
                            color: Qt.rgba(1,1,1,0.035)
                            border.width: 1
                            border.color: model.state === "ok" ? Qt.rgba(0, 227/255, 140/255, 0.18) : Qt.rgba(255/255, 138/255, 0, 0.24)
                            RowLayout { anchors.fill: parent; anchors.margins: 8; Text { text: model.label; color: bridge.theme.text_dim; font.pixelSize: 11; Layout.fillWidth: true } Text { text: model.value; color: model.state === "ok" ? (bridge.theme.success || "#00E38C") : (bridge.theme.warning || "#FF8A00"); font.pixelSize: 11; font.bold: true; elide: Text.ElideRight; Layout.maximumWidth: 132 } }
                        }
                    }
                    Text { text: "Recent voice activity"; color: bridge.theme.text; font.pixelSize: 14; font.bold: true; Layout.topMargin: 8 }
                    ActivityPanel { Layout.fillWidth: true; Layout.fillHeight: true; activityModel: bridge.activityModel; theme: bridge.theme }
                }
            }
        }
    }
}
