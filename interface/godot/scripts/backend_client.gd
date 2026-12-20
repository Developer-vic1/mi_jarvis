extends Node
class_name JarvisBackendClient

signal connected_to_backend()
signal disconnected_from_backend()
signal message_received(message: Dictionary)
signal command_sent(command: String, payload: Dictionary)

const VERSION := 1
const ALLOWED_COMMANDS := [
    "activar_escucha", "toggle_mic", "toggle_wake", "open_settings", "set_setting",
    "expand_widget", "collapse_widget", "hide_widget", "show_widget",
    "restart_ui", "exit_jarvis", "invoke_capability", "request_status",
    "agent_attach", "agent_listen", "agent_stop", "agent_input", "agent_decide"
]

var host := "127.0.0.1"
var port := 8765
var reconnect_interval := 0.65
var peer := StreamPeerTCP.new()
const MAX_LINE_BYTES := 64 * 1024
var offline_demo := false
var _buffer := PackedByteArray()
var _reconnect_timer := 0.0
var _connected := false

func configure(ipc_host: String, ipc_port: int) -> void:
    host = ipc_host
    port = ipc_port

func _ready() -> void:
    if offline_demo:
        set_process(false)
    else:
        connect_to_backend()

func connect_to_backend() -> void:
    if host != "127.0.0.1" and host != "localhost":
        push_error("Refusing non-local backend host: " + host)
        return
    _buffer.clear()
    peer = StreamPeerTCP.new()
    peer.connect_to_host(host, port)

func _process(delta: float) -> void:
    peer.poll()
    var status := peer.get_status()
    if status == StreamPeerTCP.STATUS_CONNECTED:
        if not _connected:
            _connected = true
            peer.set_no_delay(true)
            connected_to_backend.emit()
            var token := OS.get_environment("JARVIS_AGENT_TOKEN")
            if not token.is_empty():
                send_command("agent_attach", {"token": token})
            send_command("request_status", {})
        _read_available()
    elif status == StreamPeerTCP.STATUS_ERROR or status == StreamPeerTCP.STATUS_NONE:
        if _connected:
            _connected = false
            disconnected_from_backend.emit()
        _reconnect_timer += delta
        if _reconnect_timer >= reconnect_interval:
            _reconnect_timer = 0.0
            connect_to_backend()

func is_backend_connected() -> bool:
    return _connected

func send_command(command: String, payload: Dictionary = {}) -> bool:
    if not ALLOWED_COMMANDS.has(command):
        push_error("Unsupported JARVIS UI command: " + command)
        return false
    var message := {"version": VERSION, "type": command, "timestamp": Time.get_unix_time_from_system(), "payload": payload}
    var line := JSON.stringify(message) + "\n"
    if _connected:
        if peer.put_data(line.to_utf8_buffer()) != OK:
            return false
        if command != "agent_attach":
            command_sent.emit(command, payload)
        return true
    return false

func _read_available() -> void:
    var available := mini(peer.get_available_bytes(), 16384)
    if available <= 0:
        return
    var result := peer.get_data(available)
    if result[0] != OK:
        return
    _buffer.append_array(result[1])
    var newline := _buffer.find(10)
    while newline >= 0 and newline <= MAX_LINE_BYTES:
        var line := _buffer.slice(0, newline).get_string_from_utf8().strip_edges()
        _buffer = _buffer.slice(newline + 1)
        if not line.is_empty():
            _handle_line(line)
        newline = _buffer.find(10)
    if _buffer.size() > MAX_LINE_BYTES:
        _buffer.clear()
        peer.disconnect_from_host()

func _handle_line(line: String) -> void:
    var parsed: Variant = JSON.parse_string(line)
    if typeof(parsed) != TYPE_DICTIONARY:
        return
    if parsed.get("version") != VERSION or typeof(parsed.get("type")) != TYPE_STRING:
        return
    if typeof(parsed.get("payload")) != TYPE_DICTIONARY:
        return
    message_received.emit(parsed)
