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
        Text { text: "Voice Commands"; color: bridge.theme.text; font.pixelSize: 30; font.bold: true }
        Text { text: "Frequent voice actions and prepared intents. The UI emits control events; the runtime owns execution."; color: bridge.theme.text_dim; font.pixelSize: 13; Layout.fillWidth: true; wrapMode: Text.WordWrap }
        Repeater {
            model: bridge.commandModel
            delegate: Rectangle {
                Layout.fillWidth: true
                height: 72
                radius: 8
                color: Qt.rgba(10/255, 15/255, 23/255, 0.70)
                border.width: 1
                border.color: model.enabled ? Qt.rgba(0, 229/255, 1, 0.15) : Qt.rgba(255/255, 138/255, 0, 0.18)
                RowLayout { anchors.fill: parent; anchors.margins: 14; ColumnLayout { Layout.fillWidth: true; spacing: 3; Text { text: model.label; color: bridge.theme.text; font.pixelSize: 15; font.bold: true } Text { text: model.phrase; color: bridge.theme.text_dim; font.pixelSize: 12; elide: Text.ElideRight; Layout.fillWidth: true } } Text { text: model.category.toUpperCase(); color: bridge.theme.core || "#FFB800"; font.pixelSize: 11; font.bold: true } }
            }
        }
        Item { Layout.fillHeight: true }
    }
}
