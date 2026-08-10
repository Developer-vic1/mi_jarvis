import QtQuick
import QtQuick.Controls

Item {
    property var activityModel
    property var theme: ({ text: "#EAF6FF", text_dim: "#87A3BC" })
    ListView { anchors.fill: parent; model: activityModel; clip: true; spacing: 6; delegate: Column { width: ListView.view.width; Text { text: source + (target ? " → " + target : ""); color: theme.text_dim || "#87A3BC"; font.pixelSize: 10 } Text { text: label; color: theme.text || "white"; font.pixelSize: 12; elide: Text.ElideRight; width: parent.width } } }
}
