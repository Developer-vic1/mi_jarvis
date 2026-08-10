import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Rectangle {
    id: root
    property var bridge
    property var theme: bridge ? bridge.theme : ({ text: "#EAF6FF", text_dim: "#89A6C6", surface: "#0A0F17", primary: "#00B7FF", accent: "#00E5FF", core: "#FFB800" })
    radius: 8
    color: Qt.rgba(10/255, 15/255, 23/255, 0.68)
    border.width: 1
    border.color: Qt.rgba(0, 229/255, 1, 0.14)

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 14
        spacing: 12

        RowLayout {
            Layout.fillWidth: true
            Text { text: "Voice Control"; color: root.theme.text; font.pixelSize: 18; font.bold: true; Layout.fillWidth: true }
            StatusIndicator { state: root.bridge ? root.bridge.state : "idle"; text: root.bridge ? root.bridge.statusText : "READY"; theme: root.theme; Layout.preferredHeight: 22; Layout.preferredWidth: 160 }
        }

        GridLayout {
            Layout.fillWidth: true
            columns: 2
            columnSpacing: 18
            rowSpacing: 10

            CheckBox { text: "Wake word"; checked: root.bridge ? root.bridge.wakeWordEnabled : true; onToggled: if(root.bridge) root.bridge.setWakeWordEnabled(checked); palette.windowText: root.theme.text }
            CheckBox { text: "Mic muted"; checked: root.bridge ? root.bridge.micMuted : false; onToggled: if(root.bridge) root.bridge.setMicMuted(checked); palette.windowText: root.theme.text }
            CheckBox { text: "Push to talk"; checked: root.bridge ? root.bridge.pushToTalk : false; onToggled: if(root.bridge) root.bridge.setPushToTalk(checked); palette.windowText: root.theme.text }
            CheckBox { text: "Auto expand"; checked: root.bridge ? root.bridge.autoExpand : true; onToggled: if(root.bridge) root.bridge.setAutoExpand(checked); palette.windowText: root.theme.text }
        }

        ColumnLayout {
            Layout.fillWidth: true
            Text { text: "Wake sensitivity"; color: root.theme.text_dim; font.pixelSize: 12 }
            Slider { Layout.fillWidth: true; from: 0.1; to: 1.0; value: root.bridge ? root.bridge.voiceSensitivity : 0.5; onMoved: if(root.bridge) root.bridge.setVoiceSensitivity(value) }
            Text { text: root.bridge ? root.bridge.voiceSensitivity.toFixed(2) : "0.50"; color: root.theme.accent; font.pixelSize: 12 }
        }

        ColumnLayout {
            Layout.fillWidth: true
            Text { text: "Response volume"; color: root.theme.text_dim; font.pixelSize: 12 }
            Slider { Layout.fillWidth: true; from: 0.0; to: 1.0; value: root.bridge ? root.bridge.responseVolume : 0.75; onMoved: if(root.bridge) root.bridge.setResponseVolume(value) }
        }

        RowLayout {
            Layout.fillWidth: true
            Text { text: "Input"; color: root.theme.text_dim; font.pixelSize: 12; Layout.preferredWidth: 90 }
            Text { text: root.bridge ? root.bridge.inputDeviceName : "AudioEngine default"; color: root.theme.text; font.pixelSize: 12; elide: Text.ElideRight; Layout.fillWidth: true }
        }
    }
}
