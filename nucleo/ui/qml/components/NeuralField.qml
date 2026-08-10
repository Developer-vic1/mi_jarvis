import QtQuick

Item {
    id: root
    property real audioIntensity: 0
    property string state: "idle"
    property var theme: ({ text: "#EAF6FF", text_dim: "#89A6C6", background: "#05070B", surface: "#0A0F17", primary: "#00B7FF", accent: "#00E5FF", core: "#FFB800", graph: "#8A5CFF", warning: "#FF8A00", error: "#FF4D67", success: "#00E38C" })
    property bool compactMode: false
    property bool reducedMotion: false
    property real particleDensity: 0.72
    property real effectsIntensity: 0.85
    property real t: 0

    Canvas {
        id: canvas
        anchors.fill: parent
        antialiasing: true
        onPaint: {
            const ctx = getContext("2d")
            const w = width
            const h = height
            const cx = w * 0.5
            const cy = h * 0.5
            const minDim = Math.min(w, h)
            const pulse = root.reducedMotion ? 0 : root.audioIntensity
            const stateEnergy = energyForState(root.state)
            const primary = colorForState(root.state)
            const secondary = secondaryForState(root.state)
            const nodeCount = Math.max(18, Math.floor((root.compactMode ? 24 : 46) * root.particleDensity))
            ctx.clearRect(0, 0, w, h)

            const bg = ctx.createRadialGradient(cx, cy, 4, cx, cy, minDim * 0.72)
            bg.addColorStop(0, rgba(secondary, 0.18 * root.effectsIntensity))
            bg.addColorStop(0.48, rgba(primary, 0.06 * root.effectsIntensity))
            bg.addColorStop(1, "rgba(5,7,11,0)")
            ctx.fillStyle = bg
            ctx.fillRect(0, 0, w, h)

            drawRing(ctx, cx, cy, minDim * (0.32 + pulse * 0.025), root.t * 0.7, primary, 0.30 + stateEnergy * 0.20)
            drawRing(ctx, cx, cy, minDim * (0.43 + pulse * 0.035), -root.t * 0.48, secondary, 0.18 + stateEnergy * 0.18)
            drawRing(ctx, cx, cy, minDim * (0.52 + pulse * 0.040), root.t * 0.31, root.theme.graph || "#8A5CFF", 0.12 + stateEnergy * 0.14)

            let nodes = []
            for (let i = 0; i < nodeCount; i++) {
                const band = i % 3
                const baseR = minDim * (0.14 + band * 0.105)
                const angle = i * 2.399963 + root.t * (0.08 + band * 0.025) * (root.reducedMotion ? 0.15 : 1)
                const wobble = Math.sin(root.t * 1.35 + i * 0.83) * minDim * 0.018 * (1 + pulse)
                const r = baseR + wobble + Math.sin(i * 1.7) * minDim * 0.018
                nodes.push({x: cx + Math.cos(angle) * r, y: cy + Math.sin(angle) * r, a: angle, band: band, hot: ((i + Math.floor(root.t * 5)) % 9) === 0})
            }

            for (let i = 0; i < nodes.length; i++) {
                for (let j = i + 1; j < nodes.length; j++) {
                    if ((j - i) % 7 !== 0 && Math.abs(nodes[i].band - nodes[j].band) > 1) continue
                    const dx = nodes[i].x - nodes[j].x
                    const dy = nodes[i].y - nodes[j].y
                    const d = Math.sqrt(dx * dx + dy * dy)
                    if (d > minDim * 0.29) continue
                    const active = ((i * 3 + j + Math.floor(root.t * 4)) % 13) === 0
                    ctx.strokeStyle = rgba(active ? secondary : primary, (active ? 0.40 : 0.12) * root.effectsIntensity * (0.75 + stateEnergy))
                    ctx.lineWidth = active ? 1.35 : 0.65
                    ctx.beginPath()
                    ctx.moveTo(nodes[i].x, nodes[i].y)
                    ctx.lineTo(nodes[j].x, nodes[j].y)
                    ctx.stroke()
                    if (active) {
                        const q = (root.t * 0.9 + i * 0.11) % 1
                        const px = nodes[i].x + (nodes[j].x - nodes[i].x) * q
                        const py = nodes[i].y + (nodes[j].y - nodes[i].y) * q
                        ctx.fillStyle = rgba(secondary, 0.80 * root.effectsIntensity)
                        ctx.beginPath()
                        ctx.arc(px, py, 2.4 + pulse * 2.5, 0, Math.PI * 2)
                        ctx.fill()
                    }
                }
            }

            for (let n = 0; n < nodes.length; n++) {
                const node = nodes[n]
                const hot = node.hot || root.state === "wake" || root.state === "thinking"
                const radius = (hot ? 2.6 : 1.8) + pulse * (hot ? 4.2 : 2.2)
                const glow = ctx.createRadialGradient(node.x, node.y, 0, node.x, node.y, radius * 4.6)
                glow.addColorStop(0, rgba(hot ? secondary : primary, 0.72 * root.effectsIntensity))
                glow.addColorStop(1, rgba(primary, 0))
                ctx.fillStyle = glow
                ctx.beginPath()
                ctx.arc(node.x, node.y, radius * 4.6, 0, Math.PI * 2)
                ctx.fill()
                ctx.fillStyle = rgba(hot ? "#FFB800" : primary, hot ? 0.95 : 0.72)
                ctx.beginPath()
                ctx.arc(node.x, node.y, radius, 0, Math.PI * 2)
                ctx.fill()
            }

            const coreRadius = minDim * (0.055 + stateEnergy * 0.025 + pulse * 0.030)
            const core = ctx.createRadialGradient(cx, cy, 0, cx, cy, coreRadius * 5)
            core.addColorStop(0, rgba("#FFFFFF", 0.88))
            core.addColorStop(0.22, rgba(root.theme.core || "#FFB800", 0.82))
            core.addColorStop(0.64, rgba(secondary, 0.22))
            core.addColorStop(1, rgba(primary, 0))
            ctx.fillStyle = core
            ctx.beginPath()
            ctx.arc(cx, cy, coreRadius * 5, 0, Math.PI * 2)
            ctx.fill()
        }
    }

    Timer {
        interval: root.reducedMotion ? 80 : 33
        repeat: true
        running: true
        onTriggered: {
            root.t += root.reducedMotion ? 0.018 : 0.036
            canvas.requestPaint()
        }
    }

    function energyForState(s) {
        if (s === "wake") return 0.85
        if (s === "listening") return 0.75
        if (s === "understanding" || s === "reasoning" || s === "executing" || s === "thinking") return 0.95
        if (s === "speaking") return 0.90
        if (s === "error") return 0.45
        return 0.28
    }

    function colorForState(s) {
        if (s === "error") return root.theme.error || "#FF4D67"
        if (s === "speaking") return "#2D7CFF"
        if (s === "understanding" || s === "reasoning" || s === "executing" || s === "thinking") return root.theme.core || "#FFB800"
        if (s === "listening") return root.theme.accent || "#00E5FF"
        if (s === "wake") return "#00E5FF"
        return root.theme.primary || "#00B7FF"
    }

    function secondaryForState(s) {
        if (s === "error") return root.theme.warning || "#FF8A00"
        if (s === "speaking") return root.theme.graph || "#8A5CFF"
        if (s === "understanding" || s === "reasoning" || s === "executing" || s === "thinking") return root.theme.graph || "#8A5CFF"
        if (s === "listening") return root.theme.primary || "#00B7FF"
        if (s === "wake") return root.theme.core || "#FFB800"
        return root.theme.accent || "#00E5FF"
    }

    function drawRing(ctx, cx, cy, r, rot, color, alpha) {
        ctx.save()
        ctx.translate(cx, cy)
        ctx.rotate(rot)
        ctx.scale(1, 0.34)
        ctx.strokeStyle = rgba(color, alpha * root.effectsIntensity)
        ctx.lineWidth = Math.max(1, Math.min(width, height) * 0.006)
        ctx.beginPath()
        ctx.arc(0, 0, r, Math.PI * 0.08, Math.PI * 1.58)
        ctx.stroke()
        ctx.restore()
    }

    function rgba(hex, alpha) {
        if (!hex || hex[0] !== "#") return hex
        const r = parseInt(hex.slice(1, 3), 16)
        const g = parseInt(hex.slice(3, 5), 16)
        const b = parseInt(hex.slice(5, 7), 16)
        return "rgba(" + r + "," + g + "," + b + "," + Math.max(0, Math.min(1, alpha)) + ")"
    }
}
