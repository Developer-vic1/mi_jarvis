import QtQuick

Item {
    id: root
    property real intensity: 0
    property string mode: "idle"
    property var theme: ({ primary: "#2DD4FF", accent: "#7CFFCB" })
    Canvas {
        id: canvas
        anchors.fill: parent
        onPaint: {
            const ctx = getContext("2d")
            ctx.clearRect(0,0,width,height)
            const bars = 34
            const gap = 3
            const bw = Math.max(2, (width - gap*(bars-1))/bars)
            const t = Date.now()/180
            ctx.fillStyle = root.mode === "speaking" ? (root.theme.accent || "#7CFFCB") : (root.theme.primary || "#2DD4FF")
            for (let i=0; i<bars; ++i) {
                const phase = Math.sin(t + i*0.42) * 0.5 + 0.5
                const env = 0.12 + root.intensity * (0.22 + phase*0.78)
                const bh = Math.max(3, height * env)
                ctx.globalAlpha = 0.35 + phase * 0.45
                ctx.fillRect(i*(bw+gap), (height-bh)/2, bw, bh)
            }
            ctx.globalAlpha = 1
        }
        Timer { interval: 33; running: true; repeat: true; onTriggered: canvas.requestPaint() }
    }
}
