extends Node
class_name JarvisStateController

signal state_changed(state: String)
signal status_changed(snapshot: Dictionary)
signal activity_changed(activity: Dictionary)
signal settings_changed(settings: Dictionary)
signal command_catalog_changed(catalog: Array)
signal ui_command_received(command: String, payload: Dictionary)
signal capability_result_received(result: Dictionary)

const VALID_STATES := ["IDLE", "WAKE", "LISTENING", "UNDERSTANDING", "THINKING", "AWAITING_REPLY", "EXECUTING", "SPEAKING", "SUCCESS", "ERROR", "BACKEND_DISCONNECTED"]
const STATE_LABELS := {
    "IDLE": "EN ESPERA",
    "WAKE": "ACTIVADO",
    "LISTENING": "ESCUCHANDO",
    "UNDERSTANDING": "COMPRENDIENDO",
    "THINKING": "PENSANDO",
    "AWAITING_REPLY": "ESPERANDO RESPUESTA",
    "EXECUTING": "EJECUTANDO",
    "SPEAKING": "HABLANDO",
    "SUCCESS": "COMPLETADO",
    "ERROR": "ERROR",
    "BACKEND_DISCONNECTED": "DESCONECTADO"
}
const INTENT_LABELS := {
    "OPEN_APP": "Abrir aplicación",
    "CERRAR_APP": "Cerrar aplicación",
    "ENFOCAR_APP": "Cambiar de aplicación",
    "BUSCAR_WEB": "Buscar en la web",
    "ABRIR_ARCHIVO": "Abrir archivo",
    "REPRODUCIR_MUSICA": "Control multimedia",
    "DEFINIR": "Consultar definición",
    "RECORDAR": "Guardar recuerdo",
    "CONSULTAR_MEMORIA": "Consultar memoria"
}

var state := "BACKEND_DISCONNECTED"
var mic_muted := false
var wake_enabled := true
var latency_ms := 0.0
var active_model := "runtime"
var connection := "desconectado"
var current_activity := "Reconectando con el núcleo"
var user_text := ""
var intent_text := ""
var action_text := ""
var response_text := ""
var last_interaction_ms := 0
var settings := {}
var command_catalog: Array = []
var activity_state := {
    "listening_intensity": 0.0,
    "speech_processing": 0.0,
    "reasoning_activity": 0.0,
    "memory_activity": 0.0,
    "tool_activity": 0.0,
    "tts_activity": 0.0,
    "error_activity": 0.0,
    "last_event": ""
}

func apply_message(message: Dictionary) -> void:
    var msg_type := String(message.get("type", ""))
    var payload: Dictionary = message.get("payload", {})
    match msg_type:
        "hello", "status_snapshot":
            _apply_status(payload)
        "settings_snapshot":
            settings = payload.duplicate(true)
            mic_muted = bool(settings.get("mic_muted", mic_muted))
            wake_enabled = bool(settings.get("wake_enabled", wake_enabled))
            settings_changed.emit(settings)
        "settings_changed":
            settings[String(payload.get("key", ""))] = payload.get("value")
            settings_changed.emit(settings)
        "command_catalog":
            command_catalog = payload.get("capabilities", [])
            command_catalog_changed.emit(command_catalog)
        "activity_state":
            activity_state = payload.duplicate(true)
            activity_changed.emit(activity_state)
            return
        "ui_command":
            ui_command_received.emit(String(payload.get("command", "")), payload)
            return
        "capability_result":
            _apply_capability_result(payload)
            capability_result_received.emit(payload)
        "activity_event":
            if not _apply_activity_event(payload):
                return
        "state_changed":
            if not set_state(String(payload.get("state", state))):
                return
        "wake_detected":
            set_state("WAKE")
            current_activity = "Palabra de activación detectada"
            _touch_interaction()
        "tts_started":
            set_state("SPEAKING")
            response_text = String(payload.get("text", ""))
            action_text = "Respondiendo" if response_text == "" else response_text
            current_activity = "JARVIS está hablando"
            _touch_interaction()
        "tts_finished":
            if state != "AWAITING_REPLY":
                set_state("IDLE")
                current_activity = "Listo"
        "tool_started":
            set_state("EXECUTING")
            action_text = String(payload.get("label", payload.get("descripcion", "Ejecutando acción")))
            current_activity = action_text
            _touch_interaction()
        "tool_finished":
            _apply_capability_result(payload)
        "memory_activity":
            current_activity = "Memoria activa"
        "backend_disconnected":
            set_state("BACKEND_DISCONNECTED")
            connection = "desconectado"
            current_activity = "Núcleo desconectado"
        "error":
            set_state("ERROR")
            action_text = String(payload.get("error", "No pude completar la acción"))
            current_activity = action_text
            _touch_interaction()
    status_changed.emit(snapshot())

func set_state(value: String) -> bool:
    var next := value.to_upper()
    if not VALID_STATES.has(next):
        next = "ERROR"
    if next != state:
        state = next
        state_changed.emit(state)
        return true
    return false

func visible_state() -> String:
    return STATE_LABELS.get(state, "ERROR")

func has_recent_interaction() -> bool:
    if user_text != "" or intent_text != "" or action_text != "" or response_text != "":
        var elapsed := Time.get_ticks_msec() - last_interaction_ms
        return elapsed < 6500 or state not in ["IDLE", "SUCCESS"]
    return false

func clear_if_idle() -> void:
    if state in ["IDLE", "SUCCESS"] and last_interaction_ms > 0 and Time.get_ticks_msec() - last_interaction_ms > 6500:
        user_text = ""
        intent_text = ""
        action_text = ""
        response_text = ""
        last_interaction_ms = 0
        status_changed.emit(snapshot())

func _apply_status(payload: Dictionary) -> void:
    mic_muted = bool(payload.get("mic_muted", mic_muted))
    wake_enabled = bool(payload.get("wake_enabled", wake_enabled))
    latency_ms = float(payload.get("latency_ms", latency_ms))
    active_model = String(payload.get("active_model", active_model))
    connection = "local" if String(payload.get("connection", "local")) == "local" else "desconectado"
    set_state(String(payload.get("state", "IDLE")))

func _apply_activity_event(payload: Dictionary) -> bool:
    var event := String(payload.get("event", ""))
    var handled := true
    match event:
        "jarvis.texto_usuario", "jarvis.command.received":
            user_text = String(payload.get("texto", payload.get("text", "")))
            _touch_interaction()
        "jarvis.intencion", "intent.detected":
            var raw := String(payload.get("intencion", payload.get("intent", "")))
            intent_text = _human_intent(raw)
            _touch_interaction()
        "jarvis.esperando":
            set_state("AWAITING_REPLY")
            action_text = String(payload.get("pregunta", "Esperando respuesta"))
            current_activity = action_text
            _touch_interaction()
        "jarvis.ejecutando", "tool.started":
            action_text = String(payload.get("descripcion", payload.get("accion", payload.get("label", "Ejecutando acción"))))
            _touch_interaction()
        "jarvis.exito", "tool.finished":
            action_text = String(payload.get("label", "Resultado recibido"))
            _touch_interaction()
        "jarvis.error":
            action_text = String(payload.get("mensaje", "No pude completar la acción"))
            _touch_interaction()
        _:
            handled = false
    return handled

func _apply_capability_result(payload: Dictionary) -> void:
    match String(payload.get("status", "")):
        "succeeded":
            set_state("SUCCESS")
            action_text = "Acción verificada"
        "accepted":
            set_state("IDLE")
            action_text = "Solicitud enviada"
        "denied":
            set_state("IDLE")
            action_text = "Acción no autorizada"
        "timeout":
            set_state("ERROR")
            action_text = "Tiempo de espera agotado"
        "not_available", "unsupported":
            set_state("IDLE")
            action_text = "Capacidad no disponible"
        "needs_confirmation":
            set_state("AWAITING_REPLY")
            action_text = "Se requiere confirmación"
        "cancelled", "expired":
            set_state("IDLE")
            action_text = "Solicitud cerrada"
        "failed":
            set_state("ERROR")
            action_text = "No pude completar la acción"
        _:
            set_state("IDLE")
            action_text = "Resultado recibido"
    current_activity = action_text
    _touch_interaction()

func _human_intent(raw: String) -> String:
    if raw == "":
        return "Comprendiendo petición"
    return INTENT_LABELS.get(raw.to_upper(), raw.capitalize().replace("_", " "))

func _touch_interaction() -> void:
    last_interaction_ms = Time.get_ticks_msec()

func snapshot() -> Dictionary:
    return {
        "state": state,
        "state_label": visible_state(),
        "mic_muted": mic_muted,
        "wake_enabled": wake_enabled,
        "latency_ms": latency_ms,
        "active_model": active_model,
        "connection": connection,
        "current_activity": current_activity,
        "user_text": user_text,
        "intent_text": intent_text,
        "action_text": action_text,
        "response_text": response_text,
        "show_interaction": has_recent_interaction(),
        "settings": settings,
        "activity_state": activity_state
    }
