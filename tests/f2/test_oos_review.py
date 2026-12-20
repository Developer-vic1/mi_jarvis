from pathlib import Path

import pytest

from ml.experiments.f2.contracts import TOOL_IDS
from ml.experiments.f2.oos_review import (
    _approved_fragment,
    apply_human_decisions,
    require_oos_record,
    select_candidates,
)


def _fixture():
    rows = [
        {"id": "first", "locale": "es-ES", "partition": "train", "intent": 2, "utt": "Reserva un tren."},
        {"id": "duplicate", "locale": "es-ES", "partition": "train", "intent": 2, "utt": "RESERVA UN TREN."},
        {"id": "second", "locale": "es-ES", "partition": "train", "intent": 2, "utt": "Lo de antes."},
        {"id": "third", "locale": "es-ES", "partition": "train", "intent": 43, "utt": "No me gusta el tema."},
        {"id": "partial", "locale": "es-ES", "partition": "train", "intent": 29, "utt": "Ajusta el volumen."},
        {"id": "heldout", "locale": "es-ES", "partition": "test", "intent": 2, "utt": "Reserva el pasaje."},
    ]
    return select_candidates(rows)


def _decisions():
    candidates, _ = _fixture()
    choices = [
        ("approve", "unsupported_request", "request", "positive"),
        ("hold", "ambiguous_request", "", ""),
        ("approve", "non_actionable", "conversation", "negative"),
    ]
    return candidates, [
        {"candidate_id": row["candidate_id"], "text_sha256": row["text_sha256"],
         "decision": decision, "category": category, "mode": mode, "polarity": polarity, "note": ""}
        for row, (decision, category, mode, polarity) in zip(candidates, choices)
    ]


def test_f2_a1_curation_deduplicates_and_keeps_dialogue_types_distinct():
    candidates, audit = _fixture()
    assert audit["approved_for_training"] == 0
    assert audit["excluded_before_human_review"] == {
        "exact_duplicate": 1, "source_label_partial": 1, "wrong_scope_or_shape": 1,
    }
    assert [row["suggested_category"] for row in candidates] == [
        "unsupported_request", "ambiguous_request", "non_actionable",
    ]


def test_f2_a1_human_attestation_is_per_row_and_never_defines_a_tool():
    candidates, decisions = _decisions()
    scope = {"reviewer": "fixture_reviewer", "review_ref": "fixture_review",
             "conditional_approval_ref": "fixture_approval"}
    with pytest.raises(ValueError, match="a1_incomplete_human_review"):
        apply_human_decisions(candidates, decisions[:-1], **scope)
    with pytest.raises(ValueError, match="a1_ambiguous_or_mode_conflict"):
        apply_human_decisions(candidates, [decisions[0], decisions[1] | {"decision": "approve"}, decisions[2]], **scope)
    with pytest.raises(ValueError, match="a1_sheet_text_changed"):
        apply_human_decisions(candidates, [decisions[0] | {"text": "Texto alterado"}, *decisions[1:]], **scope)
    ledger = apply_human_decisions(candidates, decisions, **scope)
    fragment = _approved_fragment(candidates, ledger)
    assert ledger["decisions"] == {"approve": 2, "hold": 1}
    assert [row["expected_disposition"] for row in fragment] == ["abstain", "non_action"]
    assert fragment[1]["polarity"] == "negative"
    assert all(row["sample"]["original_split"] == "train" and row["sample"]["intent"] is None for row in fragment)
    with pytest.raises(ValueError, match="a1_oos_training_scope"):
        require_oos_record(ledger, fragment[0], "test")
    with pytest.raises(ValueError, match="a1_row_not_approved_for_oos"):
        require_oos_record(ledger, fragment[0] | {"sample": fragment[0]["sample"] | {"text": "Otros datos."}}, "train")


def test_f2_positive_drafts_cover_only_registered_intents():
    file = Path(__file__).parents[2] / "ml/experiments/f2/intent-drafts.es.txt"
    labels = {}
    for raw in file.read_text(encoding="utf-8").splitlines():
        if raw.startswith("["):
            label = raw[1:-1]
            assert label not in labels
            labels[label] = []
        elif raw and not raw.startswith("#"):
            labels[label].append(raw.casefold())
    assert labels.keys() == TOOL_IDS
    assert all(len(rows) == len(set(rows)) == 15 for rows in labels.values())
