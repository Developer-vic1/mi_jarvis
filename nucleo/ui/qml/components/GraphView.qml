import QtQuick
import QtQuick.Controls

Item {
    id: root
    property var nodeModel
    property var edgeModel
    property var theme: ({ text: "#EAF6FF", primary: "#2DD4FF", accent: "#7CFFCB", surface: "#0B1724" })
    property real zoom: 1.0
    property real panX: 0
    property real panY: 0
    signal nodeSelected(string nodeId)

    Rectangle { anchors.fill: parent; color: "transparent"; border.color: Qt.rgba(1,1,1,0.08); radius: 8 }
    Item {
        id: scene
        anchors.fill: parent
        transform: [Translate { x: root.panX; y: root.panY }, Scale { xScale: root.zoom; yScale: root.zoom; origin.x: root.width/2; origin.y: root.height/2 }]
        Repeater { model: root.edgeModel; delegate: Item { anchors.fill: parent; Canvas { anchors.fill: parent; onPaint: { const ctx=getContext("2d"); ctx.clearRect(0,0,width,height); ctx.strokeStyle = model.active ? (root.theme.accent || "#7CFFCB") : "rgba(140,190,255,0.22)"; ctx.lineWidth = model.active ? 2.2 : 1.0; ctx.beginPath(); ctx.moveTo(model.source_x, model.source_y); ctx.lineTo(model.target_x, model.target_y); ctx.stroke(); if(model.active){ const p=(Date.now()%1200)/1200; ctx.fillStyle=root.theme.accent || "#7CFFCB"; ctx.beginPath(); ctx.arc(model.source_x+(model.target_x-model.source_x)*p, model.source_y+(model.target_y-model.source_y)*p, 3.5, 0, Math.PI*2); ctx.fill(); } } Timer{interval:50; running:true; repeat:true; onTriggered: parent.requestPaint()} } } }
        Repeater { model: root.nodeModel; delegate: Rectangle { id: node; width: model.selected ? 112 : 96; height: 34; radius: 8; x: model.x - width/2; y: model.y - height/2; color: model.selected ? Qt.rgba(0.3,0.95,1,0.25) : Qt.rgba(0.05,0.12,0.18,0.72); border.color: model.state === "error" ? "#FF3D71" : (model.state === "active" ? (root.theme.accent || "#7CFFCB") : (root.theme.primary || "#2DD4FF")); border.width: model.state === "active" || model.selected ? 2 : 1; Text { anchors.centerIn: parent; width: parent.width-10; text: model.show_label ? model.label : model.cluster; color: root.theme.text || "white"; font.pixelSize: 11; elide: Text.ElideRight; horizontalAlignment: Text.AlignHCenter } MouseArea { anchors.fill: parent; hoverEnabled: true; drag.target: parent; onClicked: root.nodeSelected(model.node_id); ToolTip.visible: containsMouse; ToolTip.text: model.label + "\n" + model.node_id + "\n" + model.kind + " / " + model.cluster } } }
    }
    MouseArea { anchors.fill: parent; acceptedButtons: Qt.MiddleButton | Qt.RightButton; property real lx: 0; property real ly: 0; onPressed: { lx=mouse.x; ly=mouse.y } onPositionChanged: { if (pressedButtons) { root.panX += mouse.x-lx; root.panY += mouse.y-ly; lx=mouse.x; ly=mouse.y } } onWheel: root.zoom = Math.max(0.45, Math.min(2.2, root.zoom + wheel.angleDelta.y/1200)) }
}
