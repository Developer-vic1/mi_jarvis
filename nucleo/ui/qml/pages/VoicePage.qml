import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../components"

Item {
    BridgeFallback { id: fallbackBridge; nodeModel: graphNodeModel; edgeModel: graphEdgeModel; activityModel: activityModel }
    property var bridge: fallbackBridge
    RowLayout {
        anchors.fill: parent
        anchors.margins: 22
        spacing: 18
        Item {
            Layout.preferredWidth: Math.min(parent.width * 0.42, 420)
            Layout.fillHeight: true
            NeuralField { anchors.centerIn: parent; width: Math.min(parent.width, parent.height) * 0.92; height: width; audioIntensity: bridge.audioIntensity; state: bridge.micMuted ? "error" : bridge.state; theme: bridge.theme; reducedMotion: bridge.reducedMotion; effectsIntensity: bridge.effectsIntensity; particleDensity: 0.92 }
        }
        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 14
            Text { text: "Voice Core"; color: bridge.theme.text; font.pixelSize: 30; font.bold: true }
            Text { text: "Wake word, microphone intent, VAD timing and response voice are controlled here."; color: bridge.theme.text_dim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
            VoiceControlPanel { Layout.fillWidth: true; Layout.preferredHeight: 330; bridge: parent.parent.bridge }
            RowLayout { Layout.fillWidth: true; Text { text: "Auto stop silence"; color: bridge.theme.text_dim; Layout.fillWidth: true } Slider { from: 250; to: 3000; value: bridge.autoStopSilenceMs; onMoved: bridge.setAutoStopSilenceMs(value); Layout.preferredWidth: 220 } Text { text: bridge.autoStopSilenceMs + " ms"; color: bridge.theme.accent; Layout.preferredWidth: 70 } }
            RowLayout { Layout.fillWidth: true; Text { text: "Voice speed"; color: bridge.theme.text_dim; Layout.fillWidth: true } Slider { from: 0.6; to: 1.4; value: bridge.voiceSpeed; onMoved: bridge.setVoiceSpeed(value); Layout.preferredWidth: 220 } Text { text: bridge.voiceSpeed.toFixed(2); color: bridge.theme.accent; Layout.preferredWidth: 70 } }
            RowLayout { Layout.fillWidth: true; Text { text: "Voice tone"; color: bridge.theme.text_dim; Layout.fillWidth: true } Slider { from: -1; to: 1; value: bridge.voiceTone; onMoved: bridge.setVoiceTone(value); Layout.preferredWidth: 220 } Text { text: bridge.voiceTone.toFixed(2); color: bridge.theme.accent; Layout.preferredWidth: 70 } }
            Item { Layout.fillHeight: true }
        }
    }
}
