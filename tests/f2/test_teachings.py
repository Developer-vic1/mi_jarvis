import ast
import io
import json
from pathlib import Path
import subprocess
import sys

import pytest

from ml.experiments.f2 import consolidate_review, teachings
from ml.experiments.f2.semantic_contract import Judgment, validate_annotation
from nucleo.platform_tools.registry import REGISTRY, ToolError


TEXT = "Lee nota.txt de carpeta solar"


def _input():
    return {
        "original_text": TEXT, "locale": "es-BO", "expected_intent": "file.read_text", "domain": "in_domain",
        "mode": "request", "polarity": "positive", "f1_reference": "files.read", "entities": [
            {"type": "file_mention", "start": 4, "end": 12, "literal": "nota.txt"},
            {"type": "root_mention", "start": 16, "end": 29, "literal": "carpeta solar"},
        ],
        "relations": [{"kind": "located_in", "from": 0, "to": 1}],
        "missing_parameters": ["root_id"], "clarification": ["identify_granted_root"],
        "context": {"summary": "Raíz ficticia por resolver.", "platform": "Windows"},
        "consent": {"scope": "private_local_review", "acknowledged": True, "version": 1},
    }


def test_annotation_valid_but_f1_rejects_it_as_operational_args():
    annotation = Judgment("file.read_text", "in_domain", "missing_parameters", "incomplete",
                          related_contract="files.read", missing=("root_id",)).record(family="test", entities=[])
    validate_annotation(annotation)
    assert annotation["action_authorized"] is False and annotation["required_grant"] == "file_read"
    with pytest.raises(ToolError, match="unexpected_tool_arguments"):
        REGISTRY.specs["files.read"].validate(annotation)
    for change in ({"permission_status": "granted"}, {"action_authorized": True},
                   {"execution_status": "ready"}, {"training_approved": True}, {"confirmation": "yes"}):
        with pytest.raises(ValueError):
            validate_annotation(annotation | change)


def test_negation_and_compatibility_cannot_indicate_a_ready_action():
    with pytest.raises(ValueError, match="semantic_shape_inconsistent"):
        Judgment("audio.mute_output", "in_domain", "shape_compatible", "complete_by_shape",
                 polarity="negative", related_contract="audio.set_mute").record(family="test", entities=[])
    with pytest.raises(ValueError, match="semantic_shape_inconsistent"):
        Judgment("file.read_text", "in_domain", "shape_compatible", "complete_by_shape",
                 related_contract="files.read", platform="incompatible_requested_platform").record(
            family="test", entities=[]
        )


def test_teaching_and_correction_are_local_append_only(tmp_path):
    data = _input()
    original = teachings.save_teaching(tmp_path, data)
    folder = tmp_path / "review" / "teachings-v1"
    path = folder / f"{original['record_id']}.json"
    before = path.read_bytes()
    record = json.loads(before)
    assert record["original_text"] == TEXT and record["relationships"] == data["relations"]
    assert record["context"] == data["context"] and record["provenance"]["recorded_at_utc"].endswith("+00:00")
    assert record["semantics"]["permission_status"] == "not_evaluated"
    assert original["action_authorized"] is False and original["training_approved"] is False

    del data["original_text"]
    correction = teachings.save_teaching(
        tmp_path, data | {"correction_note": "La mención es un alias, no un permiso."},
        correction_of=original["record_id"],
    )
    assert path.read_bytes() == before and correction["record_id"] != original["record_id"]
    revision = json.loads((folder / f"{correction['record_id']}.json").read_bytes())
    assert revision["correction_of"] == original["record_id"]
    assert revision["destination_split"] == "unassigned"
    assert revision["original_text_sha256"] == record["original_text_sha256"]
    assert set(item.name for item in tmp_path.iterdir()) == {"review"}


@pytest.mark.parametrize("change", [
    {"action_authorized": True}, {"consent": {"scope": "private_local_review", "acknowledged": True, "version": True}},
    {"context": {"summary": "invalida", "platform": "Linux", "permission": "file_read"}},
    {"entities": [{"type": "path", "start": 0, "end": 3, "literal": "Mal"}]},
    {"relations": [{"kind": "located_in", "from": 0, "to": 6}]},
    {"original_text": "Dato de ejemplo private@example.invalid"},
    {"missing_parameters": ["grant"]},
])
def test_invalid_teaching_cannot_write_review_records(tmp_path, change):
    with pytest.raises(ValueError):
        teachings.save_teaching(tmp_path, _input() | change)
    assert not list(tmp_path.iterdir())


def test_input_bound_and_git_tree_are_enforced(tmp_path):
    with pytest.raises(ValueError, match="teaching_input_size"):
        teachings.capture_stdin(tmp_path, io.BytesIO(b" " * (teachings.MAX_INPUT_BYTES + 1)))
    (tmp_path / ".git").mkdir()
    with pytest.raises(ValueError, match="workspace_inside_git_tree"):
        teachings.save_teaching(tmp_path / "external", _input())


def test_cli_accepts_json_and_never_echoes_text(tmp_path):
    proc = subprocess.run(
        [sys.executable, "-m", "ml.experiments.f2", "teach-local", "--root", str(tmp_path)],
        input=json.dumps(_input()).encode(), capture_output=True, check=True,
    )
    result = json.loads(proc.stdout)
    assert result["review_status"] == "pending_human_review" and result["action_authorized"] is False
    assert TEXT.encode() not in proc.stdout
    assert (tmp_path / "review" / "teachings-v1" / f"{result['record_id']}.json").is_file()


def test_teaching_module_has_no_executor_network_or_learning_import():
    tree = ast.parse(Path(teachings.__file__).read_text(encoding="utf-8"))
    names = [node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module]
    forbidden = ("executor", "platform_tools", "tool_policy", "baselines", "neural", "socket", "subprocess")
    assert not any(term in name for term in forbidden for name in names)


def test_consolidation_reports_conflict_and_holdout_without_text_or_merge():
    sample = {
        "record_id": "original-a", "text": "Lee las notas locales", "reference_f1": "files.read",
        "proposed_label": "files.read", "polarity_proposed": "positive", "source": "positive_draft",
    }
    contrast = sample | {"record_id": "duplicate-b", "text": " LEE las notas locales. ",
                         "reference_f1": "files.list", "proposed_label": "files.list"}
    held = [{"record_id": "evaluation-private", "text": "Lee las notas locales"}]
    result = consolidate_review.compare([sample, contrast], held)
    assert result["candidate_links"] == [
        {"left": "original-a", "right": "duplicate-b", "match": "exact", "potential_conflict": True},
    ]
    assert len(result["evaluation_overlap_links"]) == 2
    assert "Lee las notas" not in json.dumps(result)
