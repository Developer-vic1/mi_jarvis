import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../components"
Item {
    BridgeFallback { id: fallbackBridge; nodeModel: graphNodeModel; edgeModel: graphEdgeModel; activityModel: activityModel }
    property var bridge: fallbackBridge
    ColumnLayout { anchors.fill: parent; anchors.margins: 20; spacing: 16; Text { text: "Home"; color: bridge.theme.text; font.pixelSize: 26; font.bold: true } Loader { Layout.fillWidth: true; Layout.fillHeight: true; source: bridge.quick3dAvailable ? "../components/JarvisCore3D.qml" : "../components/Core2DFallback.qml"; onLoaded: { item.audioIntensity = Qt.binding(function(){ return bridge.audioIntensity }); item.state = Qt.binding(function(){ return bridge.state }); item.theme = Qt.binding(function(){ return bridge.theme }) } } InputBar { Layout.fillWidth: true; theme: bridge.theme } } }
