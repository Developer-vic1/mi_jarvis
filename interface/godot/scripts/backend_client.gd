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
    "restart_ui", "exit_jarvis", "invoke_capability", "request_status"
]

var host := "127.0.0.1"
var port := 8765
var reconnect_interval := 0.65
var peer := StreamPeerTCP.new()
var _buffer := ""
var _reconnect_timer := 0.0
var _connected := false

func configure(ipc_host: String, ipc_port: int) -> void:
    host = ipc_host
    port = ipc_port

func _ready() -> void:
    connect_to_backend()

func connect_to_backend() -> void:
    if host != "127.0.0.1" and host != "localhost":
        push_error("Refusing non-local backend host: " + host)
        return
    peer = StreamPeerTCP.new()
    peer.connect_to_host(host, port)

func _process(delta: float) -> void:
    peer.poll()
    var status := peer.get_status()
    if status == StreamPeerTCP.STATUS_CONNECTED:
        if not _connected:
            _connected = true
            connected_to_backend.emit()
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
        peer.put_data(line.to_utf8_buffer())
        command_sent.emit(command, payload)
        return true
    return false

func _read_available() -> void:
    var available := peer.get_available_bytes()
    if available <= 0:
        return
    _buffer += peer.get_utf8_string(available)
    while _buffer.contains("\n"):
        var idx := _buffer.find("\n")
        var line := _buffer.substr(0, idx).strip_edges()
        _buffer = _buffer.substr(idx + 1)
        if line.length() > 0:
            _handle_line(line)

func _handle_line(line: String) -> void:
    var parsed = JSON.parse_string(line)
    if typeof(parsed) != TYPE_DICTIONARY:
        return
    if int(parsed.get("version", -1)) != VERSION:
        return
    if typeof(parsed.get("payload", {})) != TYPE_DICTIONARY:
        return
    message_received.emit(parsed)
