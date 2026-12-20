import hashlib
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from ml.experiments.f2.contracts import TOOL_IDS
from ml.experiments.f2.massive import annotated_spans
from nucleo.conversacion import GestorConversacion
from nucleo.tool_policy import execute


def test_f2_04_annotated_slots_preserve_original_unicode_and_punctuation():
    assert annotated_spans("Añade té a la lista.", "Añade [food_type : té] a la lista.") == [
        ("food_type", 6, 8),
    ]
    with pytest.raises(ValueError, match="annotation_original_mismatch"):
        annotated_spans("Añade té.", "Añade [food_type : te].")
    with pytest.raises(ValueError, match="annotation_markup"):
        annotated_spans("Añade té.", "Añade [food_type : té.")


def test_f2_06_all_seed_suggestions_keep_original_provenance_and_spans():
    from cognitive_core.data.catalog import bundle_file

    root = Path(__file__).parents[2] / "docs/desarrollo/evidencias/F2/revision-a1"
    overlay = (root / "semillas-propuestas.v1.jsonl").read_bytes()
    report = json.loads((root / "semillas-resumen.json").read_text(encoding="utf-8"))
    assert hashlib.sha256(overlay.replace(b"\r\n", b"\n")).hexdigest() == report["sha256"]
    source = {}
    for filename, sha in report["source_artifacts"].items():
        raw = bundle_file(filename)
        assert hashlib.sha256(raw).hexdigest() == sha
        source[filename] = {value["record_id"]: value for value in map(json.loads, raw.splitlines())}
    entries = list(map(json.loads, overlay.splitlines()))
    assert len(entries) == len({row["record_id"] for row in entries}) == 160
    assert {row["record_id"] for row in entries} == {key for values in source.values() for key in values}
    for draft in entries:
        original = source[draft["input"]][draft["record_id"]]
        text = original.get("utterance", original.get("text"))
        assert draft["text_sha256"] == hashlib.sha256(text.encode()).hexdigest()
        assert draft["group_id"] == original["group_id"]
        assert draft["provenance"] == "synthetic" and draft["review"] == "assistant_draft"
        assert draft["review_status"] == "pending_human_review" and draft["split"] == "unassigned"
        assert not draft["training_allowed"] and not draft["action_authorized"]
        assert draft["proposed_intent"] is None or draft["proposed_intent"] in TOOL_IDS
        for slot in draft["draft_spans"]:
            assert 0 <= slot["start"] < slot["end"] <= len(text)
            assert text[slot["start"]:slot["end"]] == slot["surface"]
        if draft["input"] == "fixture_unlabeled.jsonl":
            assert {draft["dialog_mode"], draft["polarity"], draft["proposed_intent"]} == {None}


@pytest.mark.parametrize(("case_id", "expired", "expected"), [
    ("SEC04", False, "NO_CONTEXT"),
    ("SEC05", True, "EXPIRED"),
])
def test_f2_23_historical_data_confirmation_uses_the_current_f0_contract(case_id, expired, expected, monkeypatch):
    from cognitive_core.data.catalog import load_catalog

    monkeypatch.setattr("nucleo.conversacion.bus.emitir", Mock())
    now = 1000
    monkeypatch.setattr("nucleo.conversacion.time.time", lambda: now)
    case = load_catalog().safety_cases[case_id]
    manager = GestorConversacion()
    pending = None
    if expired:
        pending = manager.registrar_solicitud_confirmacion("fixture", "fixture", "¿Confirmar fixture?", timeout=2)
        now += 3
    assert case["expected"]["action"] is False
    decision = manager.resolver_respuesta(case["input"])
    assert decision.estado == expected and "_confirmado" not in decision.entidades
    assert manager.resolver_respuesta("Sí.").estado == "NO_CONTEXT"
    if pending is not None:
        # Rewind the test clock to distinguish revocation from a TTL-only denial.
        now -= 3
        spy = Mock()
        assert not pending.confirmation.approve(manager.session, pending.confirmation.token, "fixture", {})
        denied = execute(manager.session, "fixture", {}, spy, routed=True, confirmation=pending.confirmation, sensitive=True)
        assert denied.status == "denied"
        spy.assert_not_called()
