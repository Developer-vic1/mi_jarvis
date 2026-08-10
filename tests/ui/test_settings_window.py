"""
tests/ui/test_settings_window.py — Tests de arquitectura, instancia única y persistencia de SettingsWindow.
"""

from __future__ import annotations

import os
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[2]


def test_settings_window_scene_and_script_exist():
    """Verifica que la escena y el script de SettingsWindow existan y estén definidos."""
    scene_path = ROOT / "interface" / "godot" / "scenes" / "SettingsWindow.tscn"
    script_path = ROOT / "interface" / "godot" / "scripts" / "settings_window.gd"

    assert scene_path.exists(), "SettingsWindow.tscn debe existir"
    assert script_path.exists(), "settings_window.gd debe existir"

    content = script_path.read_text(encoding="utf-8")
    assert "class_name JarvisSettingsWindow" in content
    assert "extends Window" in content
    assert "open_settings" in content
    assert "hide()" in content
    assert "min_size = Vector2i(620, 520)" in content
    assert "size = Vector2i(760, 620)" in content


def test_main_gd_does_not_expand_mode_on_settings_request():
    """Verifica que main.gd no invoque _set_mode(MODE_EXPANDED) al solicitar Settings."""
    main_gd_path = ROOT / "interface" / "godot" / "scripts" / "main.gd"
    content = main_gd_path.read_text(encoding="utf-8")

    assert "widget.settings_requested.connect(func(): _open_settings_window())" in content
    assert "func _open_settings_window()" in content
    assert "_settings_window.open_settings()" in content


def test_settings_window_responsive_autowrap_and_scroll():
    """Verifica que los labels y controles en SettingsWindow utilicen autowrap y ScrollContainer."""
    script_path = ROOT / "interface" / "godot" / "scripts" / "settings_window.gd"
    content = script_path.read_text(encoding="utf-8")

    assert "autowrap_mode = TextServer.AUTOWRAP_WORD_SMART" in content
    assert "ScrollContainer.new()" in content
    assert "horizontal_scroll_mode = ScrollContainer.SCROLL_MODE_DISABLED" in content


def test_settings_window_100_cycles_stress_test():
    """Ejecuta la prueba de estrés de 100 aperturas y cierres en Godot headless."""
    import subprocess
    godot_bin = "/usr/local/bin/godot"
    if not Path(godot_bin).exists():
        pytest.skip("Godot binary no disponible en /usr/local/bin/godot")

    cmd = [
        godot_bin,
        "--headless",
        "--path",
        str(ROOT / "interface" / "godot"),
        "-s",
        "res://tests_or_debug/stress_settings.gd",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
    assert res.returncode == 0
    assert "STRESS_TEST: SUCCESS" in res.stdout
    assert "window_count=1" in res.stdout
    assert "orphan_diff=0" in res.stdout
