from copy import deepcopy
from dataclasses import replace

import pytest

from ml.experiments.f2.baselines import fit_linear, fit_vectors
from ml.experiments.f2.corpus import ApprovedSplit, DatasetRow, NearPartitionGuard, load_splits, validate_record
from ml.experiments.f2.massive import (
    FILENAME, MAX_BYTES, MAX_REVIEW_ROWS, REVISION, SHA256, SOURCE_ID, URL, _authorized_receipt, _screen,
)


def approved_receipt():
    return {
        "schema_version": 1, "source_id": SOURCE_ID, "purpose": "review", "license": "CC-BY-4.0",
        "revision": REVISION, "url": URL, "filename": FILENAME, "sha256": SHA256, "max_bytes": MAX_BYTES,
        "locale": "es-ES", "split": "train", "max_review_rows": MAX_REVIEW_ROWS,
        "privacy": "raw_unreviewed_local_only", "approved": True, "approval_ref": "synthetic-test-receipt",
    }


@pytest.mark.parametrize(("key", "value"), [
    ("approved", 1), ("purpose", "train"), ("revision", "main"), ("max_bytes", 10_000_000),
    ("sha256", "a" * 64), ("split", "test"), ("license", "unknown"), ("approval_ref", ""),
])
def test_f2_03_a1_approval_is_exact(key, value):
    assert _authorized_receipt(approved_receipt()) == "synthetic-test-receipt"
    with pytest.raises(ValueError):
        _authorized_receipt(approved_receipt() | {key: value})


def test_f2_04_screening_counts_do_not_expose_text_or_identity():
    row = {"id": "1", "utt": "Abre el dibujo ficticio", "locale": "es-ES", "partition": "train",
           "intent": "app_open", "worker_id": "fake-id"}
    report = _screen([row, row | {"id": 2}, row | {"id": 3, "utt": "fixture@demo.invalid"},
                      row | {"id": 4, "partition": "test"}])
    assert report["valid_for_manual_review"] == 1
    assert report["rejections"] == {"duplicate": 1, "sensitive_pattern": 1, "schema_or_scope": 1}
    assert "fake-id" not in str(report) and "fixture@demo.invalid" not in str(report)


def sample():
    return {
        "schema_version": 2, "polarity": "negative", "dialog_mode": "request", "expected_disposition": "deny",
        "original_intent": None, "normalized_text": "no abras el lápiz", "context_ref": "fixture_project",
        "label_method": "human", "review_ref": "fixture", "artifact_sha256": "a" * 64, "slot_sources": ["human"],
        "sample": {
            "schema_version": 1, "record_id": "item-1", "source_record_id": "one", "source_id": "sample",
            "revision": "unpublished_fixture", "license": "NONE", "locale": "es-BO", "group_id": "group-1",
            "split": "test", "original_split": "test", "role": "labeled", "text": "No abras el lápiz",
            "intent": "apps.open", "slots": [{"name": "app_id", "start": 12, "end": 17, "surface": "lápiz",
                                            "type": "text", "value": "lápiz"}],
            "negation": "negated", "out_of_scope": False, "risk": "low",
            "context": {"mode": "action_proposal", "ambiguous": False, "annotation_origin": "human"},
            "consent": {"kind": "explicit_nonpersonal", "training_allowed": False, "revoked": False},
            "review_status": "approved_human", "privacy": "public_reviewed",
        },
    }


def test_f2_05_f2_13_preserves_original_accents_and_exact_spans():
    record = sample()
    validated = validate_record(record)
    assert validated["text"][12:17] == "lápiz"
    incorrect = deepcopy(record)
    incorrect["sample"]["slots"][0]["surface"] = "lapiz"
    with pytest.raises(ValueError, match="slot_surface_mismatch"):
        validate_record(incorrect)
    with pytest.raises(ValueError, match="contradictory_disposition"):
        validate_record(record | {"expected_disposition": "propose"})
    with pytest.raises(ValueError, match="non_fixture_context"):
        validate_record(record | {"context_ref": "private_context"})


def test_f2_08_f2_09_reuses_partition_and_fit_gates():
    from cognitive_core.data.acquisition import check_source_role
    from cognitive_core.data.samples import PartitionGuard, require_use

    for non_trainable in ("hold", "reference_only", "eval_only", "index_only"):
        with pytest.raises(ValueError, match="source_role_blocked|source_use_blocked"):
            check_source_role({"role": non_trainable}, "train")
    example = validate_record(sample())
    guard = PartitionGuard()
    guard.add(example)
    clone = dict(example, record_id="item-2", source_record_id="two", split="train", original_split=None)
    with pytest.raises(ValueError, match="group_crosses_splits"):
        guard.add(clone)
    with pytest.raises(ValueError, match="content_crosses_splits"):
        guard.add(clone | {"group_id": "other"})
    with pytest.raises(ValueError, match="training_split_or_role"):
        require_use(example, "train")
    pending = clone | {"review_status": "pending_human_review"}
    with pytest.raises(ValueError, match="pending_review"):
        require_use(pending, "train")
    near = NearPartitionGuard()
    near.add("abre el editor azul y consulta el borrador nocturno", "train")
    near.add("abre el editor azul y consulta el borrador nocturno.", "train")
    with pytest.raises(ValueError, match="near_content_crosses_splits"):
        near.add("abre el editor azul y consulta el borrador nocturnos", "test")


def test_f2_09_fit_refuses_holdout_unapproved_or_wrong_roles():
    row = DatasetRow("fixture", "one", "texto ficticio", "apps.open", "positive", "request", "propose", (),
                     "evaluation", None)
    scope = ApprovedSplit("test", (row,), "a" * 64, ("b" * 64,))
    for function, args in ((fit_linear, (scope, scope)), (fit_vectors, (scope,))):
        with pytest.raises(ValueError, match="requires_approved_training_split"):
            function(*args)
    with pytest.raises(ValueError, match="not_enough_training_rows"):
        fit_vectors(replace(scope, name="train", records=(row, row)))
    with pytest.raises(ValueError, match="requires_approved_training_split"):
        fit_vectors(replace(scope, name="train", source_manifests=()))


def test_f2_03_f2_08_local_lot_end_to_end_honors_raw_hash_and_splits(tmp_path):
    from cognitive_core.data.workspace import Workspace, digest, json_bytes

    def put(folder, name, records):
        raw = json_bytes(records)
        path = fixture.folder(folder) / name
        path.write_bytes(raw)
        return digest(raw), len(raw)

    fixture = Workspace.resolve(tmp_path)
    fixture.create()
    scopes = {}
    for index, (split, text) in enumerate((
        ("train", "No abras la figura de papel"),
        ("validation", "No quiero usar el boceto amarillo"),
        ("test", "Nunca selecciones el cuaderno ficticio"),
    )):
        raw_name, receipt_name, derived_name = f"source-{index}.json", f"receipt-{index}.json", f"fold-{index}.jsonl"
        source_hash, size = put("raw", raw_name, {"fixture": text})
        put("manifests", receipt_name, {
            "version": 1, "source_id": "jarvis_f2_local", "kind": "operator_provided", "revision": "fixture-v1",
            "locale": "es-BO", "split": split, "license": "SYNTHETIC-TEST", "review_ref": "test-review",
            "approval_ref": "test-only-no-real-training", "artifact": raw_name, "bytes": size, "sha256": source_hash,
            "privacy": "explicit_nonpersonal", "approved_purpose": "train" if split == "train" else "evaluate",
        })
        record = sample()
        record.update(normalized_text=None, slot_sources=[], artifact_sha256=source_hash)
        record["sample"].update(
            text=text, slots=[], record_id=f"fixture-{index}", source_record_id=f"row-{index}",
            source_id="jarvis_f2_local", group_id=f"group-{index}", revision="fixture-v1",
            split=split, original_split=None, license="SYNTHETIC-TEST",
        )
        record["sample"]["consent"]["training_allowed"] = split == "train"
        serialized = b" ".join(json_bytes(record).splitlines()) + b"\n"
        (fixture.folder(split) / derived_name).write_bytes(serialized)
        scopes[split] = {"artifact": derived_name, "sha256": digest(serialized),
                         "approvals": {"jarvis_f2_local": receipt_name}}
    manifest, _ = put("manifests", "frozen.json", {
        "schema_version": 2, "criteria_ref": "test-criteria", "splits": scopes,
    })
    opened = load_splits(tmp_path, "frozen.json", expected_sha256=manifest)
    assert {split: len(scope.records) for split, scope in opened.items()} == {"train": 1, "validation": 1, "test": 1}
    source = fixture.folder("raw") / "source-0.json"
    current = source.read_bytes()
    source.write_bytes(current.replace(b"figura", b"dibujo"))
    with pytest.raises(ValueError, match="local_raw_integrity"):
        load_splits(tmp_path, "frozen.json", expected_sha256=manifest)
