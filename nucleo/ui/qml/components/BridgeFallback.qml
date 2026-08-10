import QtQml

QtObject {
    property string widgetMode: "compact"
    property var theme: ({text: "#EAF6FF", text_dim: "#89A6C6", background: "#05070B", surface: "#0A0F17", primary: "#00B7FF", accent: "#00E5FF", core: "#FFB800", graph: "#8A5CFF", warning: "#FF8A00", error: "#FF4D67", success: "#00E38C"})
    property bool quick3dAvailable: false
    property real audioIntensity: 0
    property string state: "idle"
    property string statusText: "READY"
    property string responseText: "Voice runtime ready."
    property string selectedNode: ""
    property bool reducedMotion: false
    property bool autoExpand: true
    property bool micMuted: false
    property bool wakeWordEnabled: true
    property bool pushToTalk: false
    property real voiceSensitivity: 0.52
    property int autoStopSilenceMs: 900
    property real responseVolume: 0.76
    property real voiceSpeed: 1.0
    property real voiceTone: 0.0
    property real effectsIntensity: 0.85
    property string inputDeviceName: "AudioEngine default"
    property string voiceProfile: "owner"
    property string activeModel: "hey_jarvis_v0.1"
    property string inferenceProvider: "local runtime"
    property real runtimeLatencyMs: 0
    property string connectionStatus: "local"
    property var nodeModel: null
    property var edgeModel: null
    property var activityModel: null
    property var commandModel: null
    property var statusModel: null
    function openCommandCenter() {}
    function setTheme(value) {}
    function setQualityPreset(value) {}
    function setReducedMotion(value) {}
    function setWidgetMode(value) {}
    function setAutoExpand(value) {}
    function setMicMuted(value) { micMuted = value }
    function toggleMicMuted() { micMuted = !micMuted }
    function setWakeWordEnabled(value) { wakeWordEnabled = value }
    function setPushToTalk(value) { pushToTalk = value }
    function setVoiceSensitivity(value) { voiceSensitivity = value }
    function setAutoStopSilenceMs(value) { autoStopSilenceMs = value }
    function setResponseVolume(value) { responseVolume = value }
    function setVoiceSpeed(value) { voiceSpeed = value }
    function setVoiceTone(value) { voiceTone = value }
    function setEffectsIntensity(value) { effectsIntensity = value }
    function applyGraphFilter(value) {}
    function selectNode(value) {}
    function searchGraph(value) { return [] }
    function simulateWake() {}
    function simulateListening() {}
    function simulateThinking() {}
    function simulateSpeaking() {}
}
