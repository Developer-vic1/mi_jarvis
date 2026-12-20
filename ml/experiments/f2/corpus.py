"""Bridge to the pinned sample contract in the independent data worktree."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

from .contracts import MODES, OOS, POLARITIES, TOOL_IDS, identifier
from .massive import REVISION as A1_REVISION
from .oos_review import require_oos_record
from .rules import normalize
from .taxonomy import mappings, require_consistent_label

SAMPLE_VERSION = 2
_SHA = re.compile(r"[0-9a-f]{64}\Z")
_DISPOSITIONS = frozenset({"propose", "clarify", "abstain", "deny", "non_action"})
_MODES = {
    "request": "action_proposal", "query": "query", "confirm": "confirm",
    "cancel": "cancel", "clarify": "clarify", "correction": "unknown",
    "conversation": "unknown", "unknown": "unknown",
}
_POLARITIES = {
    "positive": "affirmative", "negative": "negated", "mixed": "conditional", "ambiguous": "conditional",
}
_RECORD_FIELDS = {
    "schema_version", "sample", "polarity", "dialog_mode", "expected_disposition", "original_intent",
    "normalized_text", "context_ref", "label_method", "review_ref", "artifact_sha256", "slot_sources",
}
_PURPOSE = {"train": "train", "validation": "evaluate", "test": "evaluate"}
_NEAR_DUPLICATE_FLOOR = 0.85
_LOCAL_SOURCE = "jarvis_f2_local"


class NearPartitionGuard:
    """Reject near-duplicate texts shared across splits. Never reassign splits."""

    def __init__(self):
        self.grams = defaultdict(set)
        self.records = []

    def add(self, text: str, split: str) -> None:
        normalized = normalize(text)
        if len(normalized) < 12:
            return
        trigrams = frozenset(normalized[i:i + 3] for i in range(len(normalized) - 2))
        candidates = set()
        for gram in trigrams:
            candidates.update(self.grams[gram])
        for index in candidates:
            other, origin = self.records[index]
            if split == origin or min(len(other), len(trigrams)) < _NEAR_DUPLICATE_FLOOR * max(len(other), len(trigrams)):
                continue
            shared = len(trigrams & other)
            if shared >= _NEAR_DUPLICATE_FLOOR * (len(trigrams) + len(other) - shared):
                raise ValueError("near_content_crosses_splits")
        index = len(self.records)
        self.records.append((trigrams, split))
        for gram in trigrams:
            self.grams[gram].add(index)


@dataclass(frozen=True)
class DatasetRow:
    record_id: str
    group_id: str
    text: str
    intent: str
    polarity: str | None
    mode: str
    disposition: str | None
    slots: tuple[tuple[str, int, int, str, str | int | bool], ...]
    role: str
    pair: tuple[str, bool] | None


@dataclass(frozen=True)
class ApprovedSplit:
    name: str
    records: tuple[DatasetRow, ...]
    artifact_sha256: str
    source_manifests: tuple[str, ...]


def validate_record(record: dict) -> dict:
    from cognitive_core.data.samples import validate_sample

    if type(record) is not dict or record.keys() != _RECORD_FIELDS or type(record["schema_version"]) is not int:
        raise ValueError("invalid_f2_record_fields")
    if record["schema_version"] != SAMPLE_VERSION:
        raise ValueError("invalid_f2_record_version")
    sample = validate_sample(record["sample"])
    if sample["locale"].split("-")[0].casefold() != "es":
        raise ValueError("locale_not_spanish")
    if type(record["artifact_sha256"]) is not str or not _SHA.fullmatch(record["artifact_sha256"]):
        raise ValueError("record_artifact_hash")
    if record["normalized_text"] is not None and record["normalized_text"] != normalize(sample["text"]):
        raise ValueError("invalid_text_normalization")
    if record["context_ref"] is not None and (
        not identifier(record["context_ref"]) or not record["context_ref"].startswith("fixture_")
    ):
        raise ValueError("non_fixture_context")
    if record["original_intent"] is not None and not identifier(record["original_intent"]):
        raise ValueError("invalid_original_intent")
    if sample["intent"] is not None and sample["intent"] not in TOOL_IDS:
        raise ValueError("unknown_canonical_intent")
    if record["label_method"] not in {"human", "rule_reviewed", "unlabeled", "pending"}:
        raise ValueError("unknown_label_method")
    if sample["review_status"] == "approved_human" and not identifier(record["review_ref"]):
        raise ValueError("review_reference_required")
    if sample["review_status"] == "approved_human" and record["label_method"] == "pending":
        raise ValueError("pending_label_method")
    sources = record["slot_sources"]
    if type(sources) is not list or len(sources) != len(sample["slots"]) or any(
        source not in {"human", "rule_reviewed", "upstream"} for source in sources
    ):
        raise ValueError("invalid_slot_provenance")
    polarity, mode, disposition = record["polarity"], record["dialog_mode"], record["expected_disposition"]
    if (polarity not in POLARITIES and polarity is not None or mode not in MODES
            or disposition not in _DISPOSITIONS and disposition is not None):
        raise ValueError("invalid_f2_labels")
    if polarity is not None and _POLARITIES[polarity] != sample["negation"]:
        raise ValueError("contradictory_polarity")
    legacy_mode = "out_of_scope" if mode == "conversation" and sample["out_of_scope"] is True else _MODES[mode]
    if legacy_mode != sample["context"]["mode"]:
        raise ValueError("contradictory_dialog_mode")
    if disposition == "propose" and (polarity != "positive" or mode not in {"request", "query"}
                                     or sample["out_of_scope"] or sample["intent"] is None
                                     or sample["intent"].startswith("power.")):
        raise ValueError("contradictory_disposition")
    return sample


def _safe_artifact(workspace, folder: str, name: str) -> Path:
    path = workspace.folder(folder) / name
    if not identifier(name) or path.resolve() != path or not path.is_file():
        raise ValueError("invalid_artifact_path")
    return path


def _jsonl(raw: bytes):
    from cognitive_core.data.formats import MAX_LINE, MAX_RECORDS, decode

    lines = raw.splitlines()
    if not 0 < len(lines) <= MAX_RECORDS:
        raise ValueError("invalid_split_size")
    for line in lines:
        if not line or len(line) > MAX_LINE:
            raise ValueError("invalid_split_line")
        yield decode(line)


def _approve_local(workspace, approval_path: Path, split: str, purpose: str):
    """Accept reviewed nonpersonal user data with a local receipt and an exact raw hash."""
    from cognitive_core.data.acquisition import ApprovedArtifact
    from cognitive_core.data.formats import MAX_ARTIFACT, bounded_bytes, decode, mapping
    from cognitive_core.data.workspace import digest

    raw = bounded_bytes(approval_path, 16_384)
    receipt = mapping(decode(raw))
    fields = {"version", "source_id", "kind", "revision", "locale", "split", "license", "review_ref",
              "approval_ref", "artifact", "bytes", "sha256", "privacy", "approved_purpose"}
    if (receipt.keys() != fields or type(receipt["version"]) is not int or receipt["version"] != 1
            or receipt["source_id"] != _LOCAL_SOURCE or receipt["kind"] != "operator_provided"
            or receipt["privacy"] != "explicit_nonpersonal" or receipt["approved_purpose"] != purpose
            or receipt["split"] != split or not identifier(receipt["locale"])
            or receipt["locale"].split("-")[0] != "es"
            or any(not identifier(receipt[name]) for name in ("review_ref", "approval_ref", "revision", "license"))
            or type(receipt["bytes"]) is not int or not 0 < receipt["bytes"] <= MAX_ARTIFACT
            or type(receipt["sha256"]) is not str or not _SHA.fullmatch(receipt["sha256"])):
        raise ValueError("invalid_local_corpus_receipt")
    artifact = _safe_artifact(workspace, "raw", receipt["artifact"])
    body = bounded_bytes(artifact, receipt["bytes"])
    if len(body) != receipt["bytes"] or digest(body) != receipt["sha256"]:
        raise ValueError("local_raw_integrity")
    return ApprovedArtifact(_LOCAL_SOURCE, "train_val_test", purpose, receipt["revision"], receipt["license"],
                            receipt["locale"], (split,), artifact.name, "sample_jsonl_v1", len(body),
                            receipt["sha256"], digest(raw))


def load_splits(root: Path, manifest_name: str, *, expected_sha256: str) -> Mapping[str, ApprovedSplit]:
    """Load one frozen manifest, checking roles, source approvals and leakage before any fit."""
    from cognitive_core.data.acquisition import SAMPLE_ROLES_BY_SOURCE, check_approval
    from cognitive_core.data.catalog import load_catalog
    from cognitive_core.data.formats import MAX_ARTIFACT, bounded_bytes, decode, mapping
    from cognitive_core.data.samples import PartitionGuard, require_use
    from cognitive_core.data.workspace import Workspace, digest

    workspace = Workspace.resolve(root)
    raw_manifest = bounded_bytes(_safe_artifact(workspace, "manifests", manifest_name), 65_536)
    if digest(raw_manifest) != expected_sha256:
        raise ValueError("manifest_hash_mismatch")
    manifest = mapping(decode(raw_manifest))
    if (not {"schema_version", "criteria_ref", "splits"} <= manifest.keys()
            or manifest.keys() - {"schema_version", "criteria_ref", "splits", "massive_mapping", "massive_oos_review"}
            or manifest["schema_version"] != 2):
        raise ValueError("invalid_f2_manifest")
    if not identifier(manifest["criteria_ref"]) or set(manifest["splits"]) != set(_PURPOSE):
        raise ValueError("missing_frozen_criteria_or_split")
    sources = load_catalog().acquisition
    table = None
    a1_ledger = None
    if "massive_oos_review" in manifest:
        declared = mapping(manifest["massive_oos_review"])
        if declared.keys() != {"artifact", "sha256"}:
            raise ValueError("invalid_a1_review_manifest")
        approved_raw = bounded_bytes(_safe_artifact(workspace, "manifests", declared["artifact"]), 1_000_000)
        if digest(approved_raw) != declared["sha256"]:
            raise ValueError("a1_review_manifest_hash_mismatch")
        a1_ledger = mapping(decode(approved_raw))
    if "massive_mapping" in manifest:
        declared = mapping(manifest["massive_mapping"])
        if declared.keys() != {"artifact", "sha256"}:
            raise ValueError("invalid_massive_mapping_manifest")
        raw_mapping = bounded_bytes(_safe_artifact(workspace, "manifests", declared["artifact"]), 65_536)
        if digest(raw_mapping) != declared["sha256"]:
            raise ValueError("massive_mapping_hash_mismatch")
        table = mappings(mapping(decode(raw_mapping)), for_training=True)
    global_guard = PartitionGuard()
    near_guard = NearPartitionGuard()
    result = {}
    for name, purpose in _PURPOSE.items():
        scope = mapping(manifest["splits"][name])
        if scope.keys() != {"artifact", "sha256", "approvals"} or not scope["approvals"]:
            raise ValueError("invalid_partition_manifest")
        artifact = _safe_artifact(workspace, name, scope["artifact"])
        raw = bounded_bytes(artifact, MAX_ARTIFACT)
        if digest(raw) != scope["sha256"]:
            raise ValueError("partition_hash_mismatch")
        provided = mapping(scope["approvals"])
        if provided.keys() - sources.keys() - {_LOCAL_SOURCE}:
            raise ValueError("unknown_manifest_source")
        approvals = {}
        for key, approval in provided.items():
            path = _safe_artifact(workspace, "manifests", approval)
            approvals[key] = (
                _approve_local(workspace, path, name, purpose) if key == _LOCAL_SOURCE
                else check_approval(sources[key], purpose, path)
            )
        rows = []
        for record in _jsonl(raw):
            sample = validate_record(record)
            approved = approvals.get(sample["source_id"])
            if approved is None or name == "train" and approved.role != "train_val_test":
                raise ValueError("source_not_approved_for_partition")
            if (sample["split"] != name or name not in approved.splits or sample["revision"] != approved.revision
                    or sample["locale"] != approved.locale or sample["license"] != approved.license_id
                    or record["artifact_sha256"] != approved.sha256
                    or sample["role"] not in SAMPLE_ROLES_BY_SOURCE[approved.role]):
                raise ValueError("sample_approval_scope_mismatch")
            require_use(sample, purpose)
            if sample["source_id"] == _LOCAL_SOURCE and sample["consent"]["kind"] != "explicit_nonpersonal":
                raise ValueError("local_nonpersonal_consent_required")
            if sample["source_id"] == "massive_es":
                if sample["revision"] == A1_REVISION:
                    require_oos_record(a1_ledger, record, name)
                elif table is None:
                    raise ValueError("massive_mapping_approval_required")
                else:
                    require_consistent_label(record, table)
            global_guard.add(sample)
            near_guard.add(sample["text"], name)
            if "paired_text" in sample:
                near_guard.add(sample["paired_text"], name)
            rows.append(DatasetRow(
                sample["record_id"], sample["group_id"], sample["text"], sample["intent"] or OOS,
                record["polarity"], record["dialog_mode"], record["expected_disposition"],
                tuple((slot["name"], slot["start"], slot["end"], slot["type"], slot["value"])
                      for slot in sample["slots"]), sample["role"],
                (sample["paired_text"], sample["pair_label"]) if sample["role"] == "pair" else None,
            ))
        result[name] = ApprovedSplit(name, tuple(rows), scope["sha256"],
                                     tuple(sorted(a.approval_sha256 for a in approvals.values())))
    return MappingProxyType(result)
