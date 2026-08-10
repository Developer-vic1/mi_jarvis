import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../components"

Item {
    BridgeFallback { id: fallbackBridge; nodeModel: graphNodeModel; edgeModel: graphEdgeModel; activityModel: activityModel }
    property var bridge: fallbackBridge
    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 22
        spacing: 14
        Text { text: "Assistant Status"; color: bridge.theme.text; font.pixelSize: 30; font.bold: true }
        Text { text: "Runtime identity, local model, provider, latency and microphone state."; color: bridge.theme.text_dim; font.pixelSize: 13; Layout.fillWidth: true; wrapMode: Text.WordWrap }
        GridLayout { Layout.fillWidth: true; columns: 2; columnSpacing: 12; rowSpacing: 12; Repeater { model: bridge.statusModel; delegate: Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 84; radius: 8; color: Qt.rgba(10/255,15/255,23/255,0.72); border.width: 1; border.color: model.state === "ok" ? Qt.rgba(0,227/255,140/255,0.18) : Qt.rgba(255/255,138/255,0,0.24); ColumnLayout { anchors.fill: parent; anchors.margins: 12; Text { text: model.label; color: bridge.theme.text_dim; font.pixelSize: 12 } Text { text: model.value; color: bridge.theme.text; font.pixelSize: 18; font.bold: true; elide: Text.ElideRight; Layout.fillWidth: true } } } } }
        Item { Layout.fillHeight: true }
    }
}
