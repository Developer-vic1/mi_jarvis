"""F1-W contracts and Windows-only fixture checks. No physical power effects."""

import json
import os
import shutil
import subprocess
from dataclasses import replace
from contextlib import contextmanager
from pathlib import Path
from threading import Event
from unittest.mock import Mock

import pytest

from nucleo.platform_tools.filesystem import relative_parts
from nucleo.platform_tools.git_read import trusted_git, verify_config
from nucleo.platform_tools.local import proposal
from nucleo.platform_tools.registry import REGISTRY, Registry, ToolError, ToolRuntime
from nucleo.platform_tools.windows import Grant, UnsupportedBackend, WindowsBackend
from nucleo.tool_policy import Confirmation, ToolSession

windows = pytest.mark.skipif(os.name != "nt", reason="Validación de Windows nativo")


class SpyWindows:
    platform = "Windows"

    def __init__(self, status="accepted"):
        self.perform = Mock(return_value=(status, "fixture", {}))
        self.allowed = True

    def check_grant(self, grant, args):
        if not self.allowed:
            raise ToolError("scope_revoked")


def test_f1_01_strict_registry_and_input():
    items = tuple(REGISTRY.specs.values())
    with pytest.raises(ValueError, match="duplicate_tool_id"):
        Registry((*items, items[0]))
    runtime = ToolRuntime(ToolSession("fixture"), SpyWindows())
    for key, args in (("free_text", {}), ("apps.open", {"app_id": "fixture", "argv": []}),
                      ("apps.open", {}), ("system.info", {"sections": ["cpu", "invalid"]})):
        with pytest.raises(ToolError):
            runtime.prepare(key, args, "local_text")
    with pytest.raises(ToolError, match="duplicate_tool_arguments"):
        proposal('herramienta apps.open {"app_id":"a","app_id":"b"}')


def test_f1_02_auth_and_revocation_use_same_runtime_decision():
    session = ToolSession("local-op")
    backend = SpyWindows()
    runtime = ToolRuntime(session, backend)
    req = runtime.prepare("power.request_shutdown", {}, "desktop_text")
    assert runtime.run(req).status == "needs_confirmation"
    permit = Confirmation.issue(session, req.tool_id, req.bound_args, req.created_at + 4)
    assert permit.approve(session, permit.token, req.tool_id, req.bound_args)
    backend.allowed = False
    assert runtime.run(req, permit).status == "denied"
    backend.perform.assert_not_called()


@pytest.mark.parametrize("channel", ["desktop_text", "voice"])
def test_f1_02_multiturn_uses_registry_before_legacy_plugin(channel, monkeypatch):
    from nucleo.cerebro import Cerebro

    plugin_lookup = Mock()
    monkeypatch.setattr("nucleo.cerebro.plugins.obtener_plugin", plugin_lookup)
    monkeypatch.setattr("nucleo.cerebro.resolver_alias", Mock(return_value=None))
    assistant = Cerebro(salida=Mock(), platform_channel=channel)
    assistant._activar_sesion_silenciosa()
    spy = SpyWindows()
    spy.perform.return_value = ("succeeded", "fixture", {"app_id": "notepad", "observed": True})
    assistant._platform_runtime = ToolRuntime(assistant.conversacion.session, spy)

    assistant.conversacion.registrar_pregunta(
        "ABRIR_APP", "app", "¿Qué aplicación?", {}, question_type="APP", route_text="abre",
    )
    assert "Resultado verificado" in assistant.procesar("bloc de notas")
    assert spy.perform.call_args.args[:2] == ("apps.open", {"app_id": "notepad"})
    assert "denegada" in assistant.procesar("herramienta apps.open {}").lower()
    assistant.procesar("no abras bloc de notas")
    spy.perform.assert_called_once()
    plugin_lookup.assert_not_called()


@windows
def test_f1_03_windows_and_unimplemented_backends_are_distinct():
    native = ToolRuntime(ToolSession("fixture"), WindowsBackend())
    status = {entry["tool_id"]: entry["status"] for entry in native.catalog()}
    assert status["apps.list"] == "supported"
    assert status["files.read"] == "not_available"
    assert status["power.request_shutdown"] == "not_available"
    foreign = ToolRuntime(ToolSession("fixture"), UnsupportedBackend("Linux"))
    assert all(entry["status"] == "unsupported" for entry in foreign.catalog())
    with pytest.raises(ToolError, match="platform_backend_unavailable"):
        foreign.prepare("apps.list", {}, "local_text")


@windows
def test_f1_03_missing_desktop_audio_and_git_are_reported(tmp_path, monkeypatch):
    backend = WindowsBackend(repos={"fixture": Grant(tmp_path)})
    monkeypatch.setattr(backend.desktop, "available", lambda: False)

    @contextmanager
    def disconnected_output():
        raise ToolError("output_endpoint_unavailable", "not_available")
        yield

    monkeypatch.setattr(backend.audio, "endpoint", disconnected_output)
    monkeypatch.setattr("nucleo.platform_tools.windows.trusted_git", Mock(side_effect=OSError))
    catalog = {row["tool_id"]: (row["status"], row["reason"])
               for row in ToolRuntime(ToolSession("fixture"), backend).catalog()}
    assert catalog["windows.list"] == ("not_available", "interactive_desktop_unavailable")
    assert catalog["audio.get"] == ("not_available", "output_endpoint_unavailable")
    assert catalog["git.status"] == ("not_available", "git_backend_unavailable")


def test_f1_04_timeout_is_uncertain_and_never_retried():
    backend = SpyWindows("timeout")
    runtime = ToolRuntime(ToolSession("fixture"), backend)
    req = runtime.prepare("apps.open", {"app_id": "fixture"}, "renderer")
    report = runtime.run(req)
    assert (report.status, report.verification) == ("timeout", "unknown")
    assert runtime.run(req).status == "denied"
    backend.perform.assert_called_once()


def test_f1_04_deadline_does_not_admit_conflicting_effect():
    released = Event()
    backend = SpyWindows()

    def perform(*_):
        released.wait(2)
        return "accepted", "fixture", {"app_id": "fixture", "observed": False}

    backend.perform.side_effect = perform
    spec = replace(REGISTRY.specs["apps.open"], timeout_ms=20)
    runtime = ToolRuntime(ToolSession("fixture"), backend, Registry((spec,)))
    first = runtime.prepare("apps.open", {"app_id": "fixture"}, "renderer")
    try:
        assert runtime.run(first).status == "timeout"
        second = runtime.prepare("apps.open", {"app_id": "fixture"}, "renderer")
        assert runtime.run(second).code == "prior_effect_in_progress"
        assert runtime.run(first).code == "request_unknown_or_consumed"
        backend.perform.assert_called_once()
    finally:
        released.set()


@windows
def test_f1_05_f1_07_real_catalog_foreign_id_denied(monkeypatch):
    runtime = ToolRuntime(ToolSession("fixture"), WindowsBackend())
    apps = runtime.run(runtime.prepare("apps.list", {}, "local_text"))
    assert apps.status == "succeeded" and apps.data["items"]
    assert all(row["source"] == "windows_system32" and row["available"] for row in apps.data["items"])
    launch = Mock()
    monkeypatch.setattr("nucleo.platform_tools.windows.subprocess.Popen", launch)
    unknown = runtime.prepare("apps.open", {"app_id": "missing_fixture"}, "local_text")
    assert runtime.run(unknown).status == "denied"
    launch.assert_not_called()


@windows
def test_f1_08_system_metrics_measured():
    runtime = ToolRuntime(ToolSession("fixture"), WindowsBackend())
    response = runtime.run(runtime.prepare("system.info", {}, "local_text"))
    sections = response.data["sections"]
    assert response.status == "succeeded" and not response.data["unavailable"]
    assert 0 <= sections["cpu"]["percent"] <= 100
    assert sections["cpu"]["sample_interval_ms"] > 0
    assert 0 <= sections["memory"]["available_bytes"] <= sections["memory"]["total_bytes"]
    disk, = sections["disk"]
    assert 0 <= disk["free_bytes"] <= disk["total_bytes"]
    assert sections["os"]["name"] == "Windows"


@windows
def test_f1_09_missing_metric_reported(monkeypatch):
    monkeypatch.setattr("nucleo.platform_tools.windows.psutil.disk_usage", Mock(side_effect=OSError))
    runtime = ToolRuntime(ToolSession("fixture"), WindowsBackend())
    response = runtime.run(runtime.prepare("system.info", {"sections": ["disk", "os"]}, "local_text"))
    assert response.data["unavailable"] == ["disk"]
    assert set(response.data["sections"]) == {"os"}


@pytest.fixture
def windows_runtime(tmp_path):
    if os.name != "nt":
        pytest.skip("Validación de Windows nativo")
    root = tmp_path / "granted"
    root.mkdir()
    readonly = tmp_path / "readonly"
    readonly.mkdir()
    backend = WindowsBackend({"fixture": Grant(root, True), "readonly": Grant(readonly)}, {"repo": Grant(root)})
    return ToolRuntime(ToolSession("fixture"), backend), root, readonly


def call(runtime, key, **args):
    return runtime.run(runtime.prepare(key, args, "local_text"))


def test_f1_10_f1_11_file_effect_and_readback(windows_runtime):
    runtime, root, _ = windows_runtime
    made = call(runtime, "files.create", root_id="fixture", relative_path="a.txt", content="uno\ndos")
    copied = call(runtime, "files.copy", root_id="fixture", relative_path="a.txt", destination_root_id="fixture",
                  destination_relative_path="b.txt")
    assert made.status == copied.status == "succeeded"
    assert made.data["sha256"] == copied.data["sha256"]
    assert (root / "a.txt").read_bytes() == (root / "b.txt").read_bytes() == b"uno\ndos"
    assert call(runtime, "files.read", root_id="fixture", relative_path="a.txt").data["text"] == "uno\ndos"
    assert [item["name"] for item in call(runtime, "files.list", root_id="fixture", relative_path=".").data["entries"]] == ["a.txt", "b.txt"]


@pytest.mark.parametrize("name", ("../outside", "C:/outside", "\\\\server\\share", "NUL.txt", "x:stream", "folder/..", "name. ", "//./C:"))
def test_f1_12_unsafe_paths_refused(name):
    with pytest.raises(ToolError, match="unsafe_relative_path"):
        relative_parts(name)


def test_f1_12_outside_sentinel_intact(windows_runtime):
    runtime, root, _ = windows_runtime
    sentinel = root.parent / "outside.txt"
    sentinel.write_text("fijo", encoding="utf-8")
    result = call(runtime, "files.create", root_id="fixture", relative_path="../outside.txt", content="otro")
    assert result.status == "denied" and sentinel.read_text() == "fijo"


def test_f1_13_junction_refused(windows_runtime):
    runtime, root, readonly = windows_runtime
    junction = root / "junction"
    sentinel = readonly / "survivor.txt"
    sentinel.write_text("fijo", encoding="utf-8")
    executable = shutil.which("powershell.exe")
    assert executable is not None
    env = os.environ | {"JARVIS_FIXTURE_JUNCTION": str(junction), "JARVIS_FIXTURE_TARGET": str(readonly)}
    subprocess.run(
        [executable, "-NoProfile", "-NonInteractive", "-Command",
         "New-Item -ItemType Junction -Path $env:JARVIS_FIXTURE_JUNCTION -Target $env:JARVIS_FIXTURE_TARGET -ErrorAction Stop | Out-Null"],
        env=env, timeout=12, check=True, capture_output=True,
    )
    try:
        assert call(runtime, "files.read", root_id="fixture", relative_path="junction/survivor.txt").status == "denied"
        assert call(runtime, "files.create", root_id="fixture", relative_path="junction/new.txt", content="otro").status == "denied"
        assert sentinel.read_text() == "fijo" and not (readonly / "new.txt").exists()
    finally:
        junction.rmdir()


def test_f1_14_locked_parent_refuses_fixture_rename(windows_runtime, monkeypatch):
    runtime, root, _ = windows_runtime
    parent = root / "parent"
    parent.mkdir()
    replacement = root / "renamed"
    original = runtime.backend.files.file

    def observe_locked(path, **kwargs):
        with pytest.raises(PermissionError):
            parent.rename(replacement)
        return original(path, **kwargs)

    monkeypatch.setattr(runtime.backend.files, "file", observe_locked)
    assert call(runtime, "files.create", root_id="fixture", relative_path="parent/new.txt", content="fixture").status == "succeeded"
    assert not replacement.exists() and (parent / "new.txt").is_file()


def test_f1_15_no_overwrite_no_write_into_read_grant_and_bounded_read(windows_runtime):
    runtime, root, readonly = windows_runtime
    occupied = root / "a.txt"
    occupied.write_text("fijo", encoding="utf-8")
    assert call(runtime, "files.create", root_id="fixture", relative_path="a.txt", content="otro").code == "destination_exists"
    assert occupied.read_text() == "fijo"
    with pytest.raises(ToolError, match="file_root_not_granted"):
        call(runtime, "files.create", root_id="readonly", relative_path="a.txt", content="otro")
    assert not (readonly / "a.txt").exists()
    (root / "large.txt").write_bytes(b"a" * 65537)
    assert call(runtime, "files.read", root_id="fixture", relative_path="large.txt").code == "file_size_limit"
    (root / "binary.txt").write_bytes(b"a\x00")
    assert call(runtime, "files.read", root_id="fixture", relative_path="binary.txt").code == "file_requires_utf8_text"


def test_f1_16_f1_17_git_fixture_is_read_only(windows_runtime):
    runtime, root, _ = windows_runtime
    git = str(trusted_git())
    env = os.environ | {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}

    def fixture_git(*args):
        return subprocess.check_output([git, "-C", str(root), *args], env=env, timeout=10)

    fixture_git("init", "-q")
    original = root / "document.txt"
    original.write_text("primero\n", encoding="utf-8")
    fixture_git("add", "document.txt")
    fixture_git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-qm", "Fixture")
    assert not call(runtime, "git.status", repo_id="repo").data["dirty"]
    original.write_text("segundo\n", encoding="utf-8")
    assert call(runtime, "git.status", repo_id="repo").data["dirty"]
    assert "+segundo" in call(runtime, "git.diff", repo_id="repo").data["diff"]
    assert call(runtime, "git.log", repo_id="repo", limit=1).data["commits"][0]["oid"] == fixture_git("rev-parse", "HEAD").decode().strip()
    fixture_git("checkout", "--detach", "-q")
    assert call(runtime, "git.status", repo_id="repo").data["detached"]
    assert original.read_text() == "segundo\n"


@pytest.mark.parametrize("config", (
    b"[include]\npath = outside\n", b"[core]\nfsmonitor = external\n",
    b"[diff \"fixture\"]\ntextconv = driver\n", b"[filter \"fixture\"]\nclean = driver\n",
))
def test_f1_18_reject_unreviewed_git_configuration(config):
    with pytest.raises(ToolError, match="repository_configuration_unsupported"):
        verify_config(config)


def test_f1_18_git_mutations_flags_and_foreign_repo_rejected(windows_runtime):
    runtime, _, _ = windows_runtime
    with pytest.raises(ToolError, match="unknown_tool"):
        runtime.prepare("git.push", {"repo_id": "repo"}, "local_text")
    with pytest.raises(ToolError, match="unexpected_tool_arguments"):
        runtime.prepare("git.diff", {"repo_id": "repo", "flags": "--ext-diff"}, "local_text")
    with pytest.raises(ToolError, match="repository_not_granted"):
        runtime.prepare("git.status", {"repo_id": "otro"}, "local_text")


@pytest.mark.parametrize(("tool", "args"), [
    ("audio.set_volume", {"volume_percent": -1}), ("audio.set_volume", {"volume_percent": 101}),
    ("audio.set_volume", {"volume_percent": True}), ("audio.set_volume", {"volume_percent": float("nan")}),
    ("audio.set_mute", {"muted": "false"}), ("audio.get", {"output_device_id": "microphone"}),
])
def test_f1_21_audio_validation_does_not_touch_backend(tool, args):
    spy = SpyWindows()
    runtime = ToolRuntime(ToolSession("fixture"), spy)
    with pytest.raises(ToolError):
        runtime.prepare(tool, args, "local_text")
    spy.perform.assert_not_called()


@windows
def test_f1_24_invalid_window_id_no_focus():
    runtime = ToolRuntime(ToolSession("fixture"), WindowsBackend())
    assert call(runtime, "windows.focus", window_id="expired_fixture").code == "window_id_expired"


@windows
def test_f1_24_foreground_denial_has_no_success(monkeypatch):
    backend = WindowsBackend()
    identity = (11, 12, 13.0, "fixture.exe")
    window_id = backend.desktop._remember(identity)["window_id"]
    user = Mock()
    user.GetForegroundWindow.return_value = 10
    user.SetForegroundWindow.return_value = False
    monkeypatch.setattr(backend.desktop, "user", user)
    monkeypatch.setattr(backend.desktop, "_identity", Mock(return_value=identity))
    runtime = ToolRuntime(ToolSession("fixture"), backend)
    result = call(runtime, "windows.focus", window_id=window_id)
    assert (result.status, result.code, result.data) == ("denied", "focus_not_granted", {})
    user.SetForegroundWindow.assert_called_once_with(11)


@windows
def test_f1_25_power_permissions_confirmation_and_one_effect():
    power = Mock()
    power.available.return_value = True
    power.request.return_value = ("accepted", "fixture", {})
    session = ToolSession("fixture")
    runtime = ToolRuntime(session, WindowsBackend(power_enabled=True, power=power))
    request = runtime.prepare("power.request_restart", {}, "local_text")
    assert runtime.run(request).status == "needs_confirmation"
    power.request.assert_not_called()
    permit = Confirmation.issue(session, request.tool_id, request.bound_args, request.created_at + 4)
    assert permit.approve(session, permit.token, request.tool_id, request.bound_args)
    assert runtime.run(request, permit).status == "accepted"
    assert runtime.run(request, permit).status == "denied"
    power.request.assert_called_once_with(True)


@pytest.mark.parametrize("reason", ["expired", "other_session", "cancelled"])
def test_f1_25_ineligible_confirmation_never_calls_backend(reason):
    session = ToolSession("local_user")
    backend = SpyWindows()
    runtime = ToolRuntime(session, backend)
    request = runtime.prepare("power.request_shutdown", {}, "local_text")
    owner = ToolSession("other_user") if reason == "other_session" else session
    expiry = request.created_at - 1 if reason == "expired" else request.created_at + 10
    permit = Confirmation.issue(owner, request.tool_id, request.bound_args, expiry)
    if reason != "expired":
        assert permit.approve(owner, permit.token, request.tool_id, request.bound_args)
    if reason == "cancelled":
        permit.revoke()
    report = runtime.run(request, permit)
    assert report.status == ("expired" if reason == "expired" else "denied")
    backend.perform.assert_not_called()


@windows
def test_f1_26_power_probe_is_read_only():
    runtime = ToolRuntime(ToolSession("fixture"), WindowsBackend())
    report = call(runtime, "power.probe")
    assert report.status == "succeeded" and not report.data["available"]
    assert type(report.data["os_privilege_enabled"]) is bool
    with pytest.raises(ToolError, match="power_grant_missing"):
        runtime.prepare("power.request_shutdown", {}, "local_text")


@windows
def test_f1_29_portable_paths_in_user_selected_folder(tmp_path, monkeypatch):
    from nucleo.platform_tools.local import grant_path, make_runtime, record_grant

    root = tmp_path / "proyecto temporal"
    root.mkdir()
    assert grant_path().name == "platform_grants.json"
    profile = tmp_path / "perfil local" / grant_path().name
    monkeypatch.setattr("nucleo.platform_tools.local.grant_path", lambda: profile)
    record_grant("roots", "mi_proyecto", str(root), write=True)
    runtime = make_runtime(ToolSession("fixture"))
    result = call(runtime, "files.create", root_id="mi_proyecto", relative_path="datos de prueba.txt", content="texto")
    assert result.status == "succeeded" and (root / "datos de prueba.txt").read_text() == "texto"


def test_f1_30_public_event_excludes_contents():
    runtime = ToolRuntime(ToolSession("fixture"), SpyWindows("denied"))
    report = call(runtime, "git.status", repo_id="private-fixture-marker")
    serialized = json.dumps(report.public_event())
    assert "private-fixture-marker" not in serialized and "repo_id" not in serialized
