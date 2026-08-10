import QtQuick
import QtQuick.Controls
Rectangle { id: root; property string message: ""; property var theme; radius: 8; color: Qt.rgba(0.05,0.12,0.18,0.88); border.color: theme.primary || "#2DD4FF"; opacity: message ? 1 : 0; Behavior on opacity { NumberAnimation { duration: 180 } } Text { anchors.centerIn: parent; text: root.message; color: theme.text || "white"; font.pixelSize: 12 } }
