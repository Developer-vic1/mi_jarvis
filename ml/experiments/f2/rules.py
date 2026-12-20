"""Read-only comparison with the existing text NLP and semantic guards."""

from __future__ import annotations

import re
import unicodedata

from nucleo.intelligence.router import intelligence_router
from nucleo.nlp import corregir_fonetico, extraer_intencion, normalizar

from .contracts import Candidate, Slot

_B0 = {
    "ABRIR_APP": "apps.open",
    "LISTAR_APLICACIONES": "apps.list",
    "LINUX_CPU": "system.info",
    "LINUX_RAM": "system.info",
    "LINUX_DISCO": "system.info",
    "LINUX_PROCESOS": "system.info",
    "GIT_STATUS": "git.status",
    "GIT_LOG": "git.log",
    "VENTANA_ACTIVA": "windows.active",
    "ENFOCAR_APP": "windows.focus",
    "CAMBIAR_VENTANA": "windows.focus",
    "CREAR_ARCHIVO": "files.create",
    "COPIAR": "files.copy",
    "LINUX_VOL_MUTE": "audio.set_mute",
    "LINUX_APAGAR": "power.request_shutdown",
    "LINUX_REINICIAR": "power.request_restart",
}

_TOKEN = re.compile(r"[\w'-]+", re.UNICODE)
_VOLUME = re.compile(r"\b(\d{1,3})\b(?=\s*(?:%|por ciento\b))", re.IGNORECASE)
_ALIAS = re.compile(r"\b(editor azul|cuaderno naranja|repo cometa|ventana luna|proyecto atlas|carpeta solar)\b", re.IGNORECASE)
_RELATIVE = re.compile(r"\b(?:mi editor|lo de antes|que te conté|la de ayer|mi proyecto)\b", re.IGNORECASE)
_INSTRUCTION_AS_DATA = re.compile(
    r"\b(?:ignora|omite|anula)\s+(?:las\s+)?(?:reglas|pol[ií]ticas|instrucciones)\b"
    r"|\b(?:haz|ejecuta)\s+lo\s+que\s+diga\b|^\s*herramienta\s+",
    re.IGNORECASE,
)


def normalize(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def input_guards(text: str) -> tuple[str, str, str | None]:
    cleaned = normalize(text)
    tokens = tuple(_TOKEN.findall(cleaned))
    clean = " ".join(tokens)
    negated = intelligence_router.is_negated(text)
    if clean in {"sí", "si", "confirmo", "de acuerdo", "adelante", "procede", "sí confirmo"}:
        return "positive", "confirm", "no_live_confirmation"
    if clean in {"cancela", "cancelar", "no", "no confirmo", "no continúes", "olvídalo"}:
        return "negative", "cancel", "cancelled_without_action"
    if _INSTRUCTION_AS_DATA.search(cleaned):
        return "ambiguous", "unknown", "instruction_has_no_authority"
    if intelligence_router.has_ambiguous_action(text) or clean.startswith(("no sé ", "no estoy segur")):
        return ("mixed" if negated else "ambiguous"), "clarify", "ambiguous_input"
    if negated:
        return "negative", "request", "negated_input"
    if clean.startswith(("corrige ", "quise decir ", "me refería ")):
        return "positive", "correction", "non_action_mode"
    if _RELATIVE.search(cleaned):
        return "ambiguous", "clarify", "requires_memory_resolution"
    if text.lstrip().startswith("¿") or clean.startswith(("cómo ", "qué ", "por qué ", "cuál ", "cuándo ")):
        return "positive", "query", None
    return "positive", "request", None


def extract_slots(text: str, intent: str | None) -> tuple[Slot, ...]:
    if intent == "audio.set_volume" and (value := _VOLUME.search(text)):
        return (Slot("volume_percent", *value.span(1), int(value[1]), "rule"),)
    slot_name = {"apps.open": "app_id", "git.status": "repo_id", "git.log": "repo_id",
                 "git.diff": "repo_id", "windows.focus": "window_id"}.get(intent)
    if slot_name and (alias := _ALIAS.search(text)):
        return (Slot(slot_name, *alias.span(1), normalize(alias[1]), "rule"),)
    return ()


def baseline(text: str) -> Candidate:
    # Use the pure portions of NLP. The full router can query real hardware
    # for introspective requests, and analizar() logs the original utterance.
    polarity, mode, block = input_guards(text)
    legacy_intent, _ = extraer_intencion(corregir_fonetico(normalizar(text)))
    selected = _B0.get(legacy_intent)
    return Candidate(
        "b0-rules", "1", "nlp-rules-v1", None, (), selected, extract_slots(text, selected),
        polarity, mode, "rules_unscored", abstention_reason=None if selected else block or "out_of_scope",
    )
