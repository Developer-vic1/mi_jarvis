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
        Text { text: "Voice Activity"; color: bridge.theme.text; font.pixelSize: 30; font.bold: true }
        Text { text: "Wake detections, VAD, runtime actions and responses flow here through EventBus."; color: bridge.theme.text_dim; font.pixelSize: 13; Layout.fillWidth: true; wrapMode: Text.WordWrap }
        ActivityPanel { Layout.fillWidth: true; Layout.fillHeight: true; activityModel: bridge.activityModel; theme: bridge.theme }
    }
}
