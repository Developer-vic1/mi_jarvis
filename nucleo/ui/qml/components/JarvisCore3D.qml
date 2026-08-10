import QtQuick
import QtQuick3D

Item {
    id: root
    property real audioIntensity: 0
    property string state: "idle"
    property var theme: ({ primary: "#2DD4FF", accent: "#7CFFCB", core: "#4CC9FF" })
    property bool compactMode: false
    property real particleDensity: 0.5
    property bool interactionEnabled: false
    property real yaw: 0
    property real distance: 420
    signal recenterRequested()

    View3D {
        anchors.fill: parent
        environment: SceneEnvironment { clearColor: "transparent"; backgroundMode: SceneEnvironment.Transparent }
        camera: camera

        PerspectiveCamera { id: camera; z: root.distance; y: 0; clipFar: 2000 }
        DirectionalLight { eulerRotation.x: -35; eulerRotation.y: 35; brightness: 1.8 }
        PointLight { y: 120; z: 180; brightness: 1.2 + root.audioIntensity * 2.2; color: root.theme.core || "#4CC9FF" }

        Node {
            id: rig
            eulerRotation.y: root.yaw + frameAnimation.elapsedTime * (18 + root.audioIntensity * 70)
            eulerRotation.x: Math.sin(frameAnimation.elapsedTime * 0.7) * 6

            Model {
                id: innerCore
                source: "#Sphere"
                scale: Qt.vector3d(0.82 + root.audioIntensity * 0.16, 0.82 + root.audioIntensity * 0.16, 0.82 + root.audioIntensity * 0.16)
                materials: PrincipledMaterial {
                    baseColor: root.theme.core || "#4CC9FF"
                    emissiveFactor: Qt.vector3d(0.1 + root.audioIntensity * 0.8, 0.55 + root.audioIntensity * 0.4, 0.95)
                    roughness: 0.22
                    metalness: 0.15
                    opacity: 0.86
                }
            }

            Model {
                source: "#Sphere"
                scale: Qt.vector3d(1.22 + root.audioIntensity * 0.22, 1.22 + root.audioIntensity * 0.22, 1.22 + root.audioIntensity * 0.22)
                materials: PrincipledMaterial {
                    baseColor: "transparent"
                    emissiveFactor: Qt.vector3d(0.0, 0.25 + root.audioIntensity, 1.0)
                    opacity: 0.18 + root.audioIntensity * 0.22
                    alphaMode: PrincipledMaterial.Blend
                    roughness: 0.75
                }
            }

            Model { source: "#Cylinder"; scale: Qt.vector3d(1.9, 0.015, 1.9); eulerRotation.x: 76; eulerRotation.z: frameAnimation.elapsedTime * 45; materials: ringMat }
            Model { source: "#Cylinder"; scale: Qt.vector3d(1.55, 0.012, 1.55); eulerRotation.y: 65; eulerRotation.z: -frameAnimation.elapsedTime * 64; materials: ringMat }
            Model { source: "#Cylinder"; scale: Qt.vector3d(2.2 + root.audioIntensity * 0.3, 0.01, 2.2 + root.audioIntensity * 0.3); eulerRotation.x: 22; eulerRotation.y: frameAnimation.elapsedTime * 32; materials: haloMat }
        }

        PrincipledMaterial { id: ringMat; baseColor: root.theme.primary || "#2DD4FF"; emissiveFactor: Qt.vector3d(0.1, 0.8, 1.0); opacity: 0.44 + root.audioIntensity * 0.35; alphaMode: PrincipledMaterial.Blend }
        PrincipledMaterial { id: haloMat; baseColor: root.theme.accent || "#7CFFCB"; emissiveFactor: Qt.vector3d(0.1, 0.9, 0.7); opacity: 0.18 + root.audioIntensity * 0.28; alphaMode: PrincipledMaterial.Blend }
    }

    FrameAnimation { id: frameAnimation; running: true }
    MouseArea { anchors.fill: parent; enabled: root.interactionEnabled; property real lastX: 0; onPressed: lastX = mouse.x; onPositionChanged: { root.yaw += (mouse.x - lastX) * 0.4; lastX = mouse.x } onWheel: root.distance = Math.max(280, Math.min(680, root.distance - wheel.angleDelta.y * 0.25)); onDoubleClicked: { root.yaw = 0; root.distance = 420; root.recenterRequested() } }
}
