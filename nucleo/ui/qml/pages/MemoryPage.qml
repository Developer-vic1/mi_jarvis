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
        spacing: 16
        ColumnLayout {
            Layout.preferredWidth: 280
            Layout.fillHeight: true
            Text { text: "Memory"; color: bridge.theme.text; font.pixelSize: 30; font.bold: true }
            Text { text: "Recent context and memory relationships appear as synapses when provided by MemoryEngine."; color: bridge.theme.text_dim; font.pixelSize: 13; wrapMode: Text.WordWrap; Layout.fillWidth: true }
            Rectangle { Layout.fillWidth: true; Layout.preferredHeight: 92; radius: 8; color: Qt.rgba(1,1,1,0.035); border.color: Qt.rgba(0,229/255,1,0.12); Text { anchors.centerIn: parent; width: parent.width-24; text: "Persistent memory stays local and observable."; color: bridge.theme.text_dim; wrapMode: Text.WordWrap; horizontalAlignment: Text.AlignHCenter } }
            Item { Layout.fillHeight: true }
        }
        GraphView { Layout.fillWidth: true; Layout.fillHeight: true; nodeModel: bridge.nodeModel; edgeModel: bridge.edgeModel; theme: bridge.theme; onNodeSelected: bridge.selectNode(nodeId) }
    }
}
