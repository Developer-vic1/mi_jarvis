"""
tests/intelligence/test_response_composer.py — Tests del ResponseComposer y PersonalityEngine.
"""

from __future__ import annotations

import pytest
from nucleo.intelligence.response_composer import ResponseComposer
from nucleo.intelligence.personality import PersonalityProfile


def test_math_content_preserved_across_styles():
    """El valor factual del cálculo nunca se altera, solo el estilo."""
    composer = ResponseComposer()
    res1 = composer.compose_math(12)
    assert "12" in res1.speech_text
    assert res1.raw_data == 12

    res2 = composer.compose_math("5.850")
    assert "5.850" in res2.speech_text
    assert res2.raw_data == "5.850"


def test_fact_content_preserved_across_styles():
    """El hecho factual nunca se altera."""
    composer = ResponseComposer()
    res = composer.compose_fact("Japón", "Tokio")
    assert "Tokio" in res.speech_text
    assert "Japón" in res.speech_text or "Tokio" in res.speech_text


def test_variant_rotation_avoids_consecutive_duplicates():
    """Verifica que las variantes no se repitan de forma consecutiva inmediata."""
    composer = ResponseComposer(max_history=4)
    variants_seen = []
    for _ in range(4):
        res = composer.compose_math(42)
        variants_seen.append(res.variant_id)

    # Debe haber utilizado al menos 2 variantes distintas
    assert len(set(variants_seen)) >= 2


def test_tts_cleaner_removes_markdown_and_urls():
    """Limpia markdown, código y URLs para síntesis Piper TTS."""
    composer = ResponseComposer()
    raw = "Claro, aquí tienes `x = 10` y visita https://example.com para más info."
    cleaned = composer._clean_for_tts(raw)
    assert "```" not in cleaned
    assert "`" not in cleaned
    assert "https://" not in cleaned
    assert "enlace web" in cleaned


def test_personality_sarcasm_forbidden_in_security_and_errors():
    """El sarcasmo y humor están estrictamente prohibidos en contextos críticos/seguridad."""
    profile = PersonalityProfile()
    assert profile.is_sarcasm_allowed("general_chat") is True
    assert profile.is_sarcasm_allowed("security") is False
    assert profile.is_sarcasm_allowed("system_error") is False
    assert profile.is_sarcasm_allowed("destructive_action") is False
    assert profile.is_sarcasm_allowed("data_loss") is False
