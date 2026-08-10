import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../components"
Item {
    BridgeFallback { id: fallbackBridge; nodeModel: graphNodeModel; edgeModel: graphEdgeModel; activityModel: activityModel }
    property var bridge: fallbackBridge
    ColumnLayout { anchors.fill: parent; anchors.margins: 20; RowLayout { Layout.fillWidth: true; Text { text: "Graph"; color: bridge.theme.text; font.pixelSize: 26; font.bold: true; Layout.fillWidth: true } ComboBox { model: ["all","audio","cognition","memory","tools","output","system"]; onCurrentTextChanged: bridge.applyGraphFilter(currentText) } TextField { id: search; placeholderText: "Search graph"; onAccepted: { const r = bridge.searchGraph(text); if (r.length > 0) bridge.selectNode(r[0].id) } } } GraphView { Layout.fillWidth: true; Layout.fillHeight: true; nodeModel: bridge.nodeModel; edgeModel: bridge.edgeModel; theme: bridge.theme; onNodeSelected: bridge.selectNode(nodeId) } } }
