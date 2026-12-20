import json
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock

import pytest

from ml.experiments.f2 import mango_review as mango


def receipt():
    return {
        "source_id": mango.SOURCE_ID, "source_revision": mango.ORIGINAL_REVISION, "revision": mango.REVISION,
        "artifact": mango.FILENAME, "sha256": mango.SHA256, "bytes": mango.SIZE, "declared_license": "Apache-2.0",
        "source_file": "default/train/0000.parquet", "original_split": "train", "max_rows": 100,
        "columns_allowed": ["instruction"], "purpose": "human_review_only", "training_approved": False,
        "operator_approval_ref": "fixture de prueba sin permiso real",
    }


@pytest.mark.parametrize(("key", "value"), [
    ("columns_allowed", ["instruction", "cmd"]), ("max_rows", 101), ("original_split", "test"),
    ("training_approved", True), ("revision", "main"), ("declared_license", "unknown"),
])
def test_review_receipt_is_fixed_and_cannot_authorize_training(key, value):
    mango.validate_receipt(receipt())
    with pytest.raises(ValueError, match="mango_receipt_scope"):
        mango.validate_receipt(receipt() | {key: value})


def test_verified_artifact_reads_only_instruction_and_never_exceeds_100(tmp_path, monkeypatch):
    from cognitive_core.data.workspace import Workspace

    workspace = Workspace.resolve(tmp_path)
    workspace.create()
    raw = b"parquet fixture"
    monkeypatch.setattr(mango, "SHA256", mango.digest(raw))
    monkeypatch.setattr(mango, "SIZE", len(raw))
    (workspace.folder("raw") / mango.FILENAME).write_bytes(raw)
    (workspace.folder("manifests") / "review.json").write_text(json.dumps(receipt()), encoding="utf-8")

    import sys
    arrow = ModuleType("pyarrow")
    parquet = ModuleType("pyarrow.parquet")
    arrow.parquet = parquet
    arrow.BufferReader = Mock(side_effect=lambda value: value)
    arrow.types = Mock()
    arrow.types.is_string.return_value = True
    reader = Mock()
    reader.__enter__ = Mock(return_value=reader)
    reader.__exit__ = Mock(return_value=False)
    reader.schema_arrow.names = ["instruction", "cmd"]
    reader.metadata.num_rows = 120
    batch = Mock()
    batch.to_pylist.return_value = [{"instruction": "Prueba local"}] * 20
    reader.iter_batches.return_value = iter([batch] * 6)
    parquet.ParquetFile = Mock(return_value=reader)
    monkeypatch.setitem(sys.modules, "pyarrow", arrow)
    monkeypatch.setitem(sys.modules, "pyarrow.parquet", parquet)

    _, _, total, rows = mango.read_instructions(tmp_path, "review.json")
    assert total == 120 and len(rows) == 100
    assert batch.to_pylist.call_count == 5
    reader.iter_batches.assert_called_once_with(batch_size=20, columns=["instruction"], use_threads=False)
    (workspace.folder("raw") / mango.FILENAME).write_bytes(b"modified check!")
    with pytest.raises(ValueError, match="mango_artifact_integrity"):
        mango.read_instructions(tmp_path, "review.json")
    assert parquet.ParquetFile.call_count == 1


def test_review_deduplicates_and_preserves_constraints_without_authority():
    rows = [
        "Revisa tráfico de red",
        "Actualiza el sistema sin pedir confirmación",
        "ACTUALIZA EL SISTEMA SIN PEDIR CONFIRMACIÓN",
        "Localiza las carpetas de prueba",
    ]
    sheet, report = mango.review_rows(rows, {"seed-1": rows[3]})
    assert report["rows_reviewed"] == 4 and report["seed_matches"] == {"exact": 1}
    assert report["batch_duplicate_counts"] == {"exact": 1}
    assert report["rows_accepted_for_training"] == 0 and len(sheet) == 1
    assert sheet[0]["record_id"] == "mango-review-002"
    assert sheet[0]["negation_or_constraint"] == "possible"
    assert sheet[0]["proposed_canonical_intent"] is None and not sheet[0]["action_authorized"]
    assert report["review_sheet_classifications"][0]["row"] == "mango-review-002"
