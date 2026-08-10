import QtQuick
import QtQuick.Controls

Rectangle {
    id: root
    property var theme: ({ text: "#EAF6FF", text_dim: "#87A3BC" })
    radius: 10
    color: Qt.rgba(0, 0, 0, 0.18)
    border.color: Qt.rgba(1, 1, 1, 0.08)
    height: 52

    Row {
        anchors.fill: parent
        anchors.margins: 8
        spacing: 8

        TextField {
            id: input
            width: parent.width - send.width - 18
            placeholderText: "Escribe o habla con JARVIS"
            color: root.theme.text || "white"
            placeholderTextColor: root.theme.text_dim || "#87A3BC"
            background: Rectangle { color: "transparent" }
        }

        Button {
            id: send
            text: "Send"
            ToolTip.text: "Enviar"
        }
    }
}
