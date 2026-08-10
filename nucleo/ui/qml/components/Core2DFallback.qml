import QtQuick

Item {
    id: root
    property real audioIntensity: 0
    property string state: "idle"
    property var theme: ({ primary: "#2DD4FF", accent: "#7CFFCB", core: "#4CC9FF" })
    Canvas {
        id: canvas
        anchors.fill: parent
        onPaint: {
            const ctx = getContext("2d")
            const w = width, h = height, cx = w/2, cy = h/2
            ctx.clearRect(0,0,w,h)
            const r = Math.min(w,h) * (0.22 + root.audioIntensity * 0.04)
            let g = ctx.createRadialGradient(cx, cy, 2, cx, cy, r*2.8)
            g.addColorStop(0, root.theme.core || "#4CC9FF")
            g.addColorStop(0.45, root.theme.primary || "#2DD4FF")
            g.addColorStop(1, "rgba(0,0,0,0)")
            ctx.fillStyle = g
            ctx.beginPath(); ctx.arc(cx, cy, r*2.8, 0, Math.PI*2); ctx.fill()
            ctx.strokeStyle = root.theme.accent || "#7CFFCB"
            ctx.lineWidth = 1.5 + root.audioIntensity * 3
            for (let i=0; i<3; ++i) { ctx.beginPath(); ctx.arc(cx, cy, r*(1.35+i*0.55)+Math.sin(Date.now()/600+i)*8, 0, Math.PI*2); ctx.stroke() }
        }
        Timer { interval: 33; running: true; repeat: true; onTriggered: canvas.requestPaint() }
    }
}
