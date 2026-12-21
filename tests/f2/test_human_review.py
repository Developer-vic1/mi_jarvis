from pathlib import Path
import json

import pytest

from ml.experiments.f2 import human_review as review
from ml.experiments.f2.review_overlap import overlaps
from ml.experiments.f2.teaching_session import guided


@pytest.fixture
def rows(monkeypatch):
    original = [
        {
            "id": f"fixture-{i}", "original": f"Lee nota{i}.txt", "procedencia": "corpus_externo",
            "fuente": "fixture", "revision_fuente": "fixture-v1", "id_original": f"id-{i}",
            "contrato_f1": "files.read", "alcance": "revision_semantica", "intencion_propuesta": "file.read_text",
            "entidades": "[]", "licencia_fuente": "fixture", "faltantes": '["root_id"]',
            "familia": "lectura_fixture", "motivo_previo": "raiz_faltante", "modo": "request",
            "polaridad": "positive", "contexto": "", "ajuste_f1": "missing_parameters", "particion_original": "train",
        }
        for i in range(1, 5)
    ]
    monkeypatch.setattr(review, "pool", lambda folder, queue: original)
    return original


def _decisions(tmp_path, rows, updates):
    output = review.prepare(tmp_path, "massive", 1)
    table = review._table(rows)
    for row, change in zip(table, updates):
        row.update(change)
    raw = review._csv_bytes(tuple(table[0]), table)
    path = Path(output["path"]).with_name("decisiones-fixture.csv")
    path.write_bytes(raw)
    return path.name, raw


def test_prepare_and_apply_four_explicit_decisions_with_evidence(tmp_path, rows):
    path, raw = _decisions(tmp_path, rows, [
        {"decision": "aprobar", "motivo": "La lectura queda reconocida."},
        {"decision": "corregir", "motivo": "Se identifica el fichero.",
         "correccion_json": '{"entidades":[{"type":"archivo","start":4,"end":13,"literal":"nota2.txt"}]}'},
        {"decision": "rechazar", "motivo": "No representa el supuesto contextual."},
        {"decision": "aplazar", "motivo": "Validación adicional pendiente."},
    ])
    receipt = review.record(tmp_path, "massive", 1, path, reviewer="persona-fixture",
                            reference="sesion-fixture", attests=True)
    status = review.status(tmp_path)
    assert receipt["decisions"] == status["decisions"] == dict.fromkeys(
        ["aprobar", "corregir", "rechazar", "aplazar"], 1
    )
    assert status["receipts"] == 1 and status["training_eligible"] == 0
    assert status["semantic_approvals_by_contract"] == {"files.read": 1}
    file = tmp_path / "review" / "human-decisions-v1" / "receipts" / receipt["receipt"]
    stored = json.loads(file.read_bytes())
    assert stored["decision_sheet_sha256"] == review.digest(raw)
    assert all(not row["training_authorized"] and not row["action_authorized"] for row in stored["decisions"])
    assert stored["decisions"][1]["correction"]["entidades"][0]["literal"] == "nota2.txt"
    assert "Lee nota" not in file.read_text(encoding="utf-8")


def test_blank_sheet_and_missing_attestation_do_not_generate_decisions(tmp_path, rows):
    sheet = review.prepare(tmp_path, "massive", 1)
    with pytest.raises(ValueError, match="human_review_attestation_required"):
        review.record(tmp_path, "massive", 1, sheet["worksheet"], reviewer="fixture",
                      reference="fixture-1", attests=False)
    with pytest.raises(ValueError, match="human_review_sheet_incomplete_or_no_decisions"):
        review.record(tmp_path, "massive", 1, sheet["worksheet"], reviewer="fixture",
                      reference="fixture-1", attests=True)
    assert review.status(tmp_path)["receipts"] == 0


@pytest.mark.parametrize(("fields", "error"), [
    ({"original": "Otro texto", "decision": "aprobar", "motivo": "Fixture"}, "human_review_frozen_fields_changed"),
    ({"sha256_fila": "cambiada", "decision": "aprobar", "motivo": "Fixture"}, "human_review_frozen_fields_changed"),
    ({"decision": "aprobar", "motivo": ""}, "human_review_note_required"),
    ({"decision": "corregir", "motivo": "Fixture", "correccion_json": '{"grant":"true"}'}, "human_review_correction_fields"),
    ({"decision": "rechazar", "motivo": "Fixture", "correccion_json": '{"intencion":"archivo"}'}, "human_review_correction_required"),
])
def test_sheet_tampering_or_unscoped_decision_is_rejected(tmp_path, rows, fields, error):
    _, edited = _decisions(tmp_path, rows, [fields])
    with pytest.raises(ValueError, match=error):
        review.validate_decisions(rows, edited)


def test_partial_attested_batch_can_approve_explicit_replacement_and_detect_edits(tmp_path, rows):
    path, _ = _decisions(tmp_path, rows, [{"decision": "aprobar", "motivo": "Aprobación de fixture",
                                          "correccion_json": '{"familia":"lectura_corregida","modo":"query"}'}])
    receipt = review.record(tmp_path, "massive", 1, path, reviewer="fixture",
                            reference="fixture-1", attests=True)
    assert review.status(tmp_path)["records_with_decision"] == 1
    file = tmp_path / "review" / "human-decisions-v1" / "receipts" / receipt["receipt"]
    record = json.loads(file.read_bytes())
    assert record["decisions"][0]["correction"]["modo"] == "query"
    record["decisions"][0]["decision"] = "rechazar"
    file.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(ValueError, match="human_review_receipt_digest"):
        review.status(tmp_path)


def test_guided_review_does_not_write_without_final_confirmation(tmp_path, rows):
    answers = iter(["aplazar", "Falta contexto", "finalizar", "NO"])
    result = review.guided_review(tmp_path, "massive", 1, reviewer="fixture", reference="fixture-1",
                                  ask=lambda _: next(answers), show=lambda _: None)
    assert result == {"recorded": False}
    assert review.status(tmp_path)["receipts"] == 0


def test_guided_teaching_initially_stays_pending(tmp_path):
    answers = iter(["negada", "No leas el documento de prueba", "es-BO",
                    "El hablante interrumpe la petición.", "root_id", "", "", "REVISAR", "request"])
    result = guided(tmp_path, "files.read", ask=lambda _: next(answers))
    assert result["saved"] and result["review_status"] == "pending_human_review"
    assert not result["action_authorized"] and not result["training_approved"]
    candidate = review.pool(tmp_path / "review", "ensenanzas")
    assert len(candidate) == 1 and candidate[0]["polaridad"] == "negative"
    assert candidate[0]["contrato_f1"] == "files.read"


def test_guided_teaching_refused_consent_creates_no_record(tmp_path):
    answers = iter(["ambigua", "Quiero hacer eso", "", "", "", "", "", "NO"])
    assert not guided(tmp_path, "apps.open", ask=lambda _: next(answers))["saved"]
    assert not (tmp_path / "review").exists()


def test_leakage_audit_links_aliases_and_shared_human_groups():
    candidate = [
        {"id": "draft-1", "text": "Abre el editor de texto local"},
        {"id": "draft-2", "text": "Veo el escritorio", "family": "shared-scenario"},
    ]
    held = [
        {"id": "eval-1", "text": "Inicia un editor de texto local"},
        {"id": "eval-2", "text": "Dime qué ventana está delante", "family": "shared-scenario"},
    ]
    result = overlaps(candidate, held)
    assert [(r["candidate_id"], r["evaluation_id"], r["reason"]) for r in result] == [
        ("draft-1", "eval-1", "paraphrase_candidate"), ("draft-2", "eval-2", "annotated_family"),
    ]
    assert "editor" not in json.dumps(result)
