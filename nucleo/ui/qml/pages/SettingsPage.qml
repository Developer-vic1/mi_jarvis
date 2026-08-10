import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../components"

Item {
    BridgeFallback { id: fallbackBridge; nodeModel: graphNodeModel; edgeModel: graphEdgeModel; activityModel: activityModel }
    property var bridge: fallbackBridge
    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 22
        spacing: 14
        Text { text: "Settings"; color: bridge.theme.text; font.pixelSize: 30; font.bold: true }
        RowLayout { Layout.fillWidth: true; Text { text: "Theme"; color: bridge.theme.text_dim; Layout.preferredWidth: 160 } ComboBox { model: ["NEURAL BLUE","OBSIDIAN VOID","AURORA","NEON CYAN","DEEP SPACE","VIOLET CORE","TITANIUM","CARBON","EMERALD","SOLAR","ICE","MIDNIGHT","LIGHT GLASS"]; onCurrentTextChanged: bridge.setTheme(currentText); Layout.preferredWidth: 260 } }
        RowLayout { Layout.fillWidth: true; Text { text: "Quality"; color: bridge.theme.text_dim; Layout.preferredWidth: 160 } ComboBox { model: ["Auto","Performance","Balanced","Cinematic","Minimal"]; onCurrentTextChanged: bridge.setQualityPreset(currentText); Layout.preferredWidth: 260 } }
        RowLayout { Layout.fillWidth: true; Text { text: "Effects intensity"; color: bridge.theme.text_dim; Layout.preferredWidth: 160 } Slider { from: 0; to: 1; value: bridge.effectsIntensity; onMoved: bridge.setEffectsIntensity(value); Layout.preferredWidth: 260 } Text { text: bridge.effectsIntensity.toFixed(2); color: bridge.theme.accent; Layout.preferredWidth: 50 } }
        CheckBox { text: "Reduced motion"; checked: bridge.reducedMotion; onToggled: bridge.setReducedMotion(checked); palette.windowText: bridge.theme.text }
        RowLayout { spacing: 8; GlassButton { text: "COL"; theme: bridge.theme; tip: "Collapsed widget"; onClicked: bridge.setWidgetMode("collapsed") } GlassButton { text: "CMP"; theme: bridge.theme; tip: "Compact widget"; onClicked: bridge.setWidgetMode("compact") } GlassButton { text: "EXP"; theme: bridge.theme; tip: "Expanded widget"; onClicked: bridge.setWidgetMode("expanded") } }
        Rectangle { Layout.fillWidth: true; Layout.fillHeight: true; radius: 8; color: Qt.rgba(1,1,1,0.025); border.color: Qt.rgba(0,229/255,1,0.10); NeuralField { anchors.centerIn: parent; width: Math.min(parent.width, parent.height) * 0.78; height: width; audioIntensity: .48; state: "reasoning"; theme: bridge.theme; reducedMotion: bridge.reducedMotion; effectsIntensity: bridge.effectsIntensity; particleDensity: 0.9 } }
    }
}
