"""Opt-in local teaching capture. Writes only append-only review records."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from .contracts import MAX_TEXT, identifier
from .mango_review import normalized
from .semantic_contract import Judgment


MAX_INPUT_BYTES = 32_768
_KIND = "operator_teaching_review"
_INPUT_FIELDS = {
    "locale", "expected_intent", "domain", "mode", "polarity", "f1_reference", "entities",
    "relations", "missing_parameters", "clarification", "context", "consent",
}
_LOCALES = {"es", "es-419", "es-AR", "es-BO", "es-CL", "es-CO", "es-CR", "es-CU", "es-DO",
            "es-EC", "es-GT", "es-HN", "es-MX", "es-NI", "es-PA", "es-PE", "es-PR", "es-PY",
            "es-SV", "es-US", "es-UY", "es-VE"}


def _safe_text(value, limit, *, optional=False):
    from cognitive_core.data.samples import SENSITIVE

    if optional and value == "":
        return value
    if (type(value) is not str or not 0 < len(value.strip()) <= limit
            or len(value) > limit or any(ord(ch) < 32 and ch not in "\t\n\r" for ch in value)):
        raise ValueError("teaching_text_invalid")
    if SENSITIVE.search(normalized(value)):
        raise ValueError("teaching_sensitive_text")
    return value


def _context(value: dict) -> dict:
    if type(value) is not dict or value.keys() != {"summary", "platform"}:
        raise ValueError("teaching_context_fields")
    if not isinstance(value["platform"], str) or value["platform"] not in {"unknown", "Windows", "Linux"}:
        raise ValueError("teaching_platform_value")
    return {"summary": _safe_text(value["summary"], 512, optional=True), "platform": value["platform"]}


def _relations(items, entities):
    if type(items) is not list or len(items) > 32:
        raise ValueError("teaching_relations_shape")
    observed = set()
    for relation in items:
        if type(relation) is not dict or relation.keys() != {"kind", "from", "to"}:
            raise ValueError("teaching_relation_fields")
        kind, origin, target = relation["kind"], relation["from"], relation["to"]
        if (not identifier(kind) or type(origin) is not int or type(target) is not int
                or not 0 <= origin < len(entities) or not 0 <= target < len(entities)
                or origin == target or (kind, origin, target) in observed):
            raise ValueError("teaching_relation_reference")
        observed.add((kind, origin, target))
    return items


def _teaching_directory(root):
    from cognitive_core.data.workspace import Workspace

    workspace = Workspace.resolve(root)
    path = workspace.folder("review") / "teachings-v1"
    if path.resolve() != path:
        raise ValueError("teaching_directory_is_link")
    return path


def _original(directory, record_id):
    from cognitive_core.data.formats import bounded_bytes, decode

    if type(record_id) is not str or len(record_id) != 32 or any(ch not in "0123456789abcdef" for ch in record_id):
        raise ValueError("teaching_original_id")
    path = directory / f"{record_id}.json"
    if not path.is_file() or path.resolve() != path:
        raise ValueError("teaching_original_missing")
    record = decode(bounded_bytes(path, MAX_INPUT_BYTES * 2))
    if (type(record) is not dict or record.get("record_id") != record_id or record.get("kind") != _KIND
            or record.get("event") != "original" or record.get("consent") != {"scope": "private_local_review", "version": 1}):
        raise ValueError("teaching_original_invalid")
    return record


def save_teaching(root: Path, payload: dict, *, correction_of: str | None = None) -> dict:
    from cognitive_core.data.workspace import digest, json_bytes, write_new

    extra_field = "original_text" if correction_of is None else "correction_note"
    if type(payload) is not dict or payload.keys() != _INPUT_FIELDS | {extra_field}:
        raise ValueError("teaching_input_fields")
    consent = payload["consent"]
    if type(consent) is not dict or consent.keys() != {"scope", "acknowledged", "version"} or (
        consent["scope"] != "private_local_review" or consent["acknowledged"] is not True
        or type(consent["version"]) is not int or consent["version"] != 1
    ):
        raise ValueError("teaching_consent_required")
    if type(payload["locale"]) is not str or payload["locale"] not in _LOCALES:
        raise ValueError("teaching_locale")
    directory = _teaching_directory(root)
    note = None
    if correction_of is None:
        text = _safe_text(payload["original_text"], MAX_TEXT)
    else:
        original = _original(directory, correction_of)
        text = _safe_text(original["original_text"], MAX_TEXT)
        note = _safe_text(payload["correction_note"], 512)
    context = _context(payload["context"])
    record_id = uuid4().hex
    if not correction_of:
        original_id = record_id
    else:
        original_id = correction_of
    missing = payload["missing_parameters"]
    clarification = payload["clarification"]
    if type(missing) is not list or type(clarification) is not list:
        raise ValueError("teaching_annotations_shape")
    semantics = Judgment(
        payload["expected_intent"], payload["domain"], "unassessed",
        "incomplete" if missing else "unassessed", mode=payload["mode"], polarity=payload["polarity"],
        related_contract=payload["f1_reference"], missing=tuple(missing), clarification=tuple(clarification),
    ).record(family=f"teaching-{original_id}", entities=payload["entities"], text=text)
    for entity in semantics["entities"]:
        if type(entity.get("normalized")) is str:
            _safe_text(entity["normalized"], 256)
    relations = _relations(payload["relations"], semantics["entities"])
    record = {
        "schema_version": 1, "kind": _KIND, "record_id": record_id,
        "event": "original" if correction_of is None else "human_correction",
        "correction_of": correction_of, "correction_note": note,
        "original_text": text, "original_text_sha256": digest(text.encode("utf-8")),
        "locale": payload["locale"], "context": context, "semantics": semantics,
        "relationships": relations, "consent": {"scope": "private_local_review", "version": 1},
        "provenance": {"origin": "operator_declared_user_teaching", "channel": "manual_offline_input",
                       "recorded_at_utc": datetime.now(timezone.utc).isoformat()},
        "destination_split": "unassigned",
    }
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    write_new(directory / f"{record_id}.json", json_bytes(record))
    return {"record_id": record_id, "event": record["event"], "review_status": "pending_human_review",
            "training_approved": False, "action_authorized": False}


def capture_stdin(root: Path, stream, *, correction_of: str | None = None) -> dict:
    from cognitive_core.data.formats import decode

    data = stream.read(MAX_INPUT_BYTES + 1)
    if not data or len(data) > MAX_INPUT_BYTES:
        raise ValueError("teaching_input_size")
    return save_teaching(root, decode(data), correction_of=correction_of)
