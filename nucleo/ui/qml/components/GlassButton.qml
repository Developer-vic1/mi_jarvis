import QtQuick
import QtQuick.Controls

ToolButton {
    id: root
    property var theme: ({ text: "#EAF6FF", primary: "#00B7FF", accent: "#00E5FF" })
    property bool active: false
    property string tip: ""
    width: 36
    height: 32
    padding: 0
    hoverEnabled: true
    ToolTip.visible: hovered && tip.length > 0
    ToolTip.text: tip
    background: Rectangle {
        radius: 8
        color: root.active ? Qt.rgba(0, 229/255, 1, 0.18) : (root.hovered ? Qt.rgba(0, 183/255, 1, 0.14) : Qt.rgba(1, 1, 1, 0.045))
        border.width: 1
        border.color: root.active ? (root.theme.accent || "#00E5FF") : Qt.rgba(1, 1, 1, 0.10)
    }
    contentItem: Text {
        text: root.text
        color: root.active ? (root.theme.accent || "#00E5FF") : (root.theme.text || "#EAF6FF")
        font.pixelSize: 11
        font.bold: true
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }
}
