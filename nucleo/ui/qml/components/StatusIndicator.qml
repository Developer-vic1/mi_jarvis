import QtQuick
import QtQuick.Controls

Item {
    id: root
    property string state: "idle"
    property string text: "READY"
    property var theme: ({ text: "#EAF6FF", primary: "#2DD4FF", warning: "#FFB800", error: "#FF3D71", success: "#00FF9D" })
    implicitWidth: row.implicitWidth
    implicitHeight: row.implicitHeight
    Row {
        id: row
        spacing: 8
        anchors.centerIn: parent
        Rectangle { width: 10; height: 10; radius: 5; color: colorForState(); border.width: 1; border.color: root.theme.text || "white" }
        Text { text: iconForState() + " " + root.text; color: root.theme.text || "white"; font.pixelSize: 12; font.bold: true }
    }
    function iconForState() { if (state === "error") return "!"; if (state === "speaking") return "◉"; if (state === "listening") return "◍"; if (state === "wake") return "◆"; if (state === "executing") return "▶"; return "●" }
    function colorForState() { if (state === "error") return root.theme.error || "#FF3D71"; if (state === "speaking") return root.theme.accent || "#7CFFCB"; if (state === "executing") return root.theme.warning || "#FFB800"; if (state === "idle") return root.theme.success || "#00FF9D"; return root.theme.primary || "#2DD4FF" }
}
