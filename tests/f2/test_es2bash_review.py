import json
import sys
from types import ModuleType
from unittest.mock import MagicMock

import pytest

from ml.experiments.f2 import es2bash_review as review


def receipt():
    return review._RECEIPT | {"operator_approval_ref": "Permiso de prueba sin efecto real"}


@pytest.mark.parametrize("override", [
    {"max_rows": 101}, {"columns_allowed": ["request", "command"]}, {"original_split": "test"},
    {"training_approved": True}, {"revision": "main"}, {"operator_approval_ref": " "}, {"foreign": True},
])
def test_explicit_authorization_rejects_scope_expansion(override):
    review.validate_receipt(receipt())
    with pytest.raises(ValueError, match="es2bash_receipt_scope"):
        review.validate_receipt(receipt() | override)


def test_receipt_and_integrity_gate_the_parser(tmp_path, monkeypatch):
    from cognitive_core.data.workspace import Workspace

    workspace = Workspace.resolve(tmp_path)
    workspace.create()
    local = workspace.folder("manifests") / "receipt.json"
    local.write_text(json.dumps(receipt()), encoding="utf-8")
    source = workspace.folder("raw") / review.FILENAME
    source.write_bytes(b"partial")
    inspect = MagicMock()
    monkeypatch.setattr(review, "_parquet_requests", inspect)

    with pytest.raises(ValueError, match="es2bash_artifact_integrity"):
        review.read_requests(tmp_path, "receipt.json")
    inspect.assert_not_called()


def test_arrow_projects_only_request_and_samples_exactly_100_rows(monkeypatch):
    arrow = ModuleType("pyarrow")
    parquet = ModuleType("pyarrow.parquet")
    arrow.parquet = parquet
    arrow.BufferReader = MagicMock()
    arrow.types = MagicMock()
    reader = MagicMock()
    reader.__enter__.return_value = reader
    reader.schema_arrow.names = ["request", "command"]
    reader.metadata.num_rows = 5_370
    reader.num_row_groups = 6
    reader.metadata.row_group.side_effect = [
        MagicMock(num_rows=size) for size in review.EXPECTED_GROUP_ROWS
    ]
    allocations = [17, 17, 17, 17, 16, 16]

    def batch_stream(*, batch_size, row_groups, columns, use_threads):
        assert row_groups == [batch_stream.calls]
        assert columns == ["request"] and not use_threads
        assert batch_size == allocations[batch_stream.calls]
        batch_stream.calls += 1
        batch = MagicMock(num_rows=batch_size)
        batch.to_pylist.return_value = [{"request": "Solicitud ficticia"}] * batch_size
        yield batch
        pytest.fail("Se leyó un segundo lote del mismo grupo")

    batch_stream.calls = 0
    reader.iter_batches.side_effect = batch_stream
    parquet.ParquetFile = MagicMock(return_value=reader)
    monkeypatch.setitem(sys.modules, "pyarrow", arrow)
    monkeypatch.setitem(sys.modules, "pyarrow.parquet", parquet)

    rows, sampled = review._parquet_requests(b"placeholder")
    assert sampled == allocations
    assert [index for index, _ in rows] == [
        group * 1000 + i for group, size in enumerate(allocations) for i in range(size)
    ]


def test_review_prioritizes_semantic_candidates_and_redacts_public_rows():
    fixture = [
        (4, "Lee la nota en /inventado/nota.txt"),
        (5011, "Mira qué hay en agenda.txt"),
        (2, "Lee el contenido del archivo borrador.txt"),
        (0, "Cambia al directorio de prueba"),
        (4007, "Enumera también los subdirectorios"),
    ]
    sheet, public = review.review_requests(fixture, {})
    primary, ambiguous = sheet
    assert primary["positive_candidate"] and not ambiguous["positive_candidate"]
    assert primary["missing_context"] == ["root_id"]
    assert primary["request"][primary["literally_mentioned_files"][0]["start"]:] == "borrador.txt"
    assert primary["original_split"] == "train" and primary["destination_split"] == "unassigned"
    assert not primary["training_approved"] and not primary["action_authorized"]
    assert public["dispositions"] == {"exact": 0, "partial": 2, "incompatible": 2, "out_of_domain": 1}
    assert public["rows_added_to_evaluation"] == public["rows_approved_for_training"] == 0
    assert all(text not in json.dumps(public) for _, text in fixture)
    assert public["possible_semantic_groups"]["single_text_read_frame"] == [
        primary["record_id"], ambiguous["record_id"]
    ]


def test_duplicates_and_seed_collisions_cannot_enter_worksheet():
    one = "Muestra el primer archivo ficticio.txt"
    two = "Lee el segundo archivo simulado.txt"
    sheet, public = review.review_requests([(2, one), (4004, one.upper()), (5002, two)], {"seed1": two})
    assert [row["record_id"] for row in sheet] == ["es2bash-train-0002"]
    assert public["batch_duplicate_counts"]["exact"] == 1
    assert public["seed_collision_counts"]["exact"] == 1
    assert public["candidate_by_tool"]["files.read"]["positive_candidates"] == 1


def test_review_rejects_excess_or_repeated_positions():
    for invalid in ([(i, "Texto ficticio") for i in range(101)], [(2, "Uno"), (2, "Dos")]):
        with pytest.raises(ValueError, match="es2bash_review_limit"):
            review.review_requests(invalid, {})
