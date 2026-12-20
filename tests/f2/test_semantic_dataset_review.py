import json
from unittest.mock import Mock

import pytest

from ml.experiments.f2 import volume_review as review
from ml.experiments.f2.semantic_review import VOLUME, audio_entities, previous_semantics


def test_review_permission_is_read_only_and_local():
    receipt = review._RECEIPT | {"operator_approval_ref": "Fixture local"}
    review.validate_receipt(receipt)
    for disallowed in (
        {"training_approved": True}, {"downloads_approved": True}, {"split": "test"},
        {"max_rows": 101}, {"max_per_label": 26}, {"operator_approval_ref": ""}, {"extra": True},
    ):
        with pytest.raises(ValueError, match="massive_volume_receipt_scope"):
            review.validate_receipt(receipt | disallowed)


def test_artifact_must_verify_before_parsing(tmp_path, monkeypatch):
    from cognitive_core.data.workspace import Workspace

    workspace = Workspace.resolve(tmp_path)
    workspace.create()
    (workspace.folder("manifests") / "index.json").write_text(
        json.dumps(review._RECEIPT | {"operator_approval_ref": "Fixture local"}), encoding="utf-8"
    )
    (workspace.folder("raw") / review.massive.FILENAME).write_bytes(b"changed")
    parser = Mock()
    monkeypatch.setattr(review, "_project", parser)

    with pytest.raises(ValueError, match="massive_volume_artifact_integrity"):
        review.read_volume(tmp_path, "index.json")
    parser.assert_not_called()


def test_metadata_selection_caps_each_category_and_never_selects_held_out(monkeypatch):
    monkeypatch.setattr(review, "TOTAL_TRAIN_ROWS", 104)
    mapping = dict(zip((14, 35, 46, 29), review.LABELS, strict=True))
    data = [{"id": str(100 * label + i), "intent": label, "locale": "es-ES", "partition": "train"}
            for label in mapping for i in range(25, -1, -1)]
    totals, picked = review.select_ids(data, mapping)
    assert len(picked) == 100 and set(totals.values()) == {26}
    assert all(str(100 * label + 24) in picked and str(100 * label + 25) not in picked for label in mapping)

    for invalid in (
        [data[0] | {"partition": "test"}, *data[1:]],
        [data[1], *data[1:]],
        [data[0] | {"intent": 60}, *data[1:]],
    ):
        with pytest.raises(ValueError, match="massive_volume_metadata"):
            review.select_ids(invalid, mapping)


def test_relative_absolute_clarification_and_negation_are_distinct():
    relative = VOLUME["187"][0].record(family="up", entities=[])
    assert relative["semantic_intent"] == "audio.volume_relative_up" and relative["domain"] == "in_domain"
    assert relative["contract_fit"] == "unsupported_variant" and not relative["action_authorized"]

    sample = "Baja el volumen a diez por ciento"
    absolute = VOLUME["750"][0]
    evidence = audio_entities(sample, absolute)
    level = next(item for item in evidence if item.get("kind") == "volume_percent")
    assert level["normalized"] == 10 and sample[level["start"]:level["end"]] == "diez por ciento"
    assert absolute.fit == "shape_compatible"
    assert VOLUME["1472"][0].parameters == "incomplete"
    assert VOLUME["2068"][0].clarification and VOLUME["2068"][0].parameters == "complete_by_shape"
    assert VOLUME["1642"][0].polarity == "ambiguous"
    assert VOLUME["753"][0].polarity == "negative"
    assert VOLUME["514"][0].polarity == "mixed"


def test_file_semantics_are_independent_of_root_and_platform_permissions():
    partial = previous_semantics("Lee borrador.txt", "single_text_read_needs_root")
    assert partial["semantic_intent"] == "file.read_text" and partial["missing_parameters"] == ["root_id"]
    assert partial["domain"] == "in_domain" and partial["contract_fit"] == "missing_parameters"
    assert partial["permission_status"] == "not_evaluated" and partial["required_grant"] == "file_read"
    assert partial["execution_status"] == "blocked_review_only" and not partial["action_authorized"]
    assert previous_semantics("Lee las primeras 3 líneas", "file_slice_not_in_read_contract")[
        "contract_fit"
    ] == "unsupported_variant"
    assert previous_semantics("Abre una aplicación vía Flatpak", "app_open_has_unsupported_platform_and_no_granted_id")[
        "platform"
    ] == "incompatible_requested_platform"


def test_review_holds_duplicates_and_oos_collisions_without_leaking_text(monkeypatch):
    from ml.experiments.f2 import semantic_review

    default = VOLUME["801"]
    monkeypatch.setattr(semantic_review, "VOLUME", {"11": default, "22": default, "33": default})
    first = "Silencia los altavoces de prueba"
    third = "Silencia el sonido de los altavoces"
    rows = [{"id": rid, "label": "audio_volume_mute", "text": text}
            for rid, text in (("11", first), ("22", first.upper()), ("33", third))]
    reviewed, public = review.audit_volume(rows, [], [
        {"source_record_id": "33", "source_partition": "train", "text": "Ejemplo solo de prueba"},
    ])
    assert [row["queue_status"] for row in reviewed] == ["priority_candidate", "hold_collision", "hold_collision"]
    assert reviewed[1]["duplicate_of"] == "massive-volume-11"
    assert public["semantics"]["collisions"] == {"batch_exact": 1, "oos_queue_same_source_id": 1}
    assert all(not row["training_approved"] for row in reviewed)
    assert all(row["text"] not in json.dumps(public) for row in reviewed)
