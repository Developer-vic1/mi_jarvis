import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../components"

Item {
    BridgeFallback { id: fallbackBridge; nodeModel: graphNodeModel; edgeModel: graphEdgeModel; activityModel: activityModel }
    property var bridge: fallbackBridge
    CommandsPage { anchors.fill: parent }
}
