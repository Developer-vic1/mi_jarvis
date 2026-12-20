"""Validate the reviewed mapping between upstream labels and F1 tool IDs."""

from __future__ import annotations

import json
from pathlib import Path

from nucleo.platform_tools.registry import REGISTRY

from .contracts import identifier
from .massive import REVISION, SOURCE_ID

DRAFT_MAPPING = Path(__file__).with_name("massive_mapping.v1.json")


def mappings(value: dict, *, for_training: bool = False) -> dict:
    fields = {"version", "review_status", "reviewer", "source_id", "revision", "locale", "reference",
              "claims_authority", "mappings"}
    if (type(value) is not dict or value.keys() != fields or type(value["version"]) is not int or value["version"] != 1
            or value["source_id"] != SOURCE_ID or value["revision"] != REVISION or value["locale"] != "es-ES"
            or value["claims_authority"] is not False or type(value["mappings"]) is not list):
        raise ValueError("invalid_mapping_scope")
    status = value["review_status"]
    if status not in {"pending_human_review", "approved_human"} or (
        status == "approved_human" and not identifier(value["reviewer"])
    ):
        raise ValueError("invalid_mapping_review")
    if for_training and status != "approved_human":
        raise ValueError("unapproved_massive_mapping")
    rows = value["mappings"]
    observed = {}
    ids = set()
    for row in rows:
        if type(row) is not dict or row.keys() != {"source_numeric_id", "source_intent", "disposition",
                                                    "target_intent", "slot", "reason"}:
            raise ValueError("invalid_mapping_fields")
        key, name = row["source_numeric_id"], row["source_intent"]
        disposition, target, slot = row["disposition"], row["target_intent"], row["slot"]
        if type(key) is not int or key in ids or not identifier(name) or name in observed:
            raise ValueError("invalid_mapping_source")
        if type(row["reason"]) is not str or not row["reason"].strip():
            raise ValueError("mapping_reason_required")
        if disposition in {"out_of_scope", "reject"}:
            if target is not None or slot is not None:
                raise ValueError("mapping_denial_has_target")
        elif disposition in {"direct", "partial"}:
            spec = REGISTRY.specs.get(target)
            if spec is None or target.startswith("power.") or slot is not None and slot not in spec.params:
                raise ValueError("mapping_target_out_of_scope")
        else:
            raise ValueError("invalid_mapping_disposition")
        ids.add(key)
        observed[name] = row
    if ids != set(range(60)):
        raise ValueError("incomplete_massive_taxonomy")
    return observed


def draft_mappings() -> dict:
    return mappings(json.loads(DRAFT_MAPPING.read_text(encoding="utf-8")))


def require_consistent_label(record: dict, table: dict) -> None:
    sample = record["sample"]
    rule = table.get(record["original_intent"])
    if not rule or rule["disposition"] == "reject":
        raise ValueError("massive_label_rejected")
    if rule["disposition"] == "out_of_scope":
        if sample["intent"] is not None or sample["out_of_scope"] is not True:
            raise ValueError("massive_out_of_scope_mapped")
    elif (sample["intent"] != rule["target_intent"]
          or rule["slot"] and rule["slot"] not in {slot["name"] for slot in sample["slots"]}
          or rule["disposition"] == "partial" and record["label_method"] != "human"):
        raise ValueError("massive_mapping_mismatch")
