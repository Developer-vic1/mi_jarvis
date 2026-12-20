"""Local A1 review sheets and the row gate for a future training manifest."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from collections import Counter
from pathlib import Path

from .contracts import identifier
from .massive import REVISION, SHA256, SOURCE_ID, read_review_prefix
from .taxonomy import draft_mappings

LIMIT = 280
CATEGORIES = ("unsupported_request", "ambiguous_request", "non_actionable")
_MODE = {"unsupported_request": {"request", "query"}, "non_actionable": {"conversation", "query"}}
_HOLD = {"ambiguous_request", "outside_review_scope", "privacy_or_quality"}
_DECISION_FIELDS = ("candidate_id", "text_sha256", "decision", "category", "mode", "polarity", "note")
_REVIEW_POLARITY = {"positive": "affirmative", "negative": "negated", "mixed": "conditional"}
_AMBIGUOUS = re.compile(r"^(?:eso|así|sí|no|dale|ahora|para|cancela|continúa|lo de antes)[.!? ]*$"
                        r"|\b(?:lo de antes|lo mismo|eso que|la que dije|el de antes)\b")
_NON_ACTION = re.compile(r"^(?:(?:hola|saludos|buen(?:os días|as tardes|as noches)|qué tal|gracias)\b"
                         r"|(?:me encanta|me gusta|no me gusta|odio|me desagrada)\b)")
_AMBIGUOUS_LOCAL = {
    "hora de dormir", "está lloviendo", "guardar opciones", "baja el brillo", "reducir brillo",
    "baja brillo", "qué está sonando", "que está sonando",
}


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def suggest_category(normalized: str, source_intent: str) -> str:
    if _AMBIGUOUS.search(normalized) or normalized.rstrip(".!?") in _AMBIGUOUS_LOCAL:
        return "ambiguous_request"
    if _NON_ACTION.search(normalized) or source_intent in {"general_greet", "music_likeness", "music_dislikeness"}:
        return "non_actionable"
    return "unsupported_request"


def select_candidates(prefix: list[dict]) -> tuple[list[dict], dict]:
    from cognitive_core.data.samples import SENSITIVE, normalize

    labels = {row["source_numeric_id"]: row for row in draft_mappings().values()}
    seen_ids, seen_texts, grams = set(), set(), []
    candidates, excluded = [], []
    for index, row in enumerate(prefix, 1):
        source_id, original = row["id"], row["utt"]
        intent = labels.get(row["intent"])
        row_id = f"a1-{index:03d}"
        if (not identifier(source_id) or type(original) is not str or not 0 < len(original.strip()) <= 2_048
                or intent is None or row["locale"] != "es-ES" or row["partition"] != "train"):
            excluded.append({"candidate_id": row_id, "reason": "wrong_scope_or_shape"})
            continue
        normalized = normalize(original)
        if SENSITIVE.search(normalized):
            excluded.append({"candidate_id": row_id, "reason": "privacy_pattern"})
            continue
        if source_id in seen_ids or normalized in seen_texts:
            excluded.append({"candidate_id": row_id, "reason": "exact_duplicate"})
            continue
        seen_ids.add(source_id)
        seen_texts.add(normalized)
        current = {normalized[i:i + 3] for i in range(len(normalized) - 2)} if len(normalized) >= 12 else set()
        if current and any(len(current & previous) >= .85 * len(current | previous) for previous in grams):
            excluded.append({"candidate_id": row_id, "reason": "near_duplicate"})
            continue
        if current:
            grams.append(current)
        if intent["disposition"] != "out_of_scope":
            excluded.append({"candidate_id": row_id, "reason": f"source_label_{intent['disposition']}"})
            continue
        candidates.append({
            "candidate_id": row_id, "source_record_id": source_id, "source_intent": intent["source_intent"],
            "source_partition": "train", "text": original, "text_sha256": _hash(original),
            "suggested_category": suggest_category(normalized, intent["source_intent"]),
        })
    if len(candidates) > LIMIT:
        raise ValueError("a1_oos_limit")
    counts = {
        "rows_inspected": len(prefix), "pending_human_review": len(candidates),
        "excluded_before_human_review": dict(Counter(row["reason"] for row in excluded)),
        "suggested_categories": dict(Counter(row["suggested_category"] for row in candidates)),
        "approved_for_training": 0,
        "excluded_rows": excluded,
    }
    return candidates, counts


def _csv_bytes(fields, rows):
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue().encode("utf-8-sig")


def _safe_cell(value):
    # Raw text stays exact in the hashed source, not in a spreadsheet formula.
    return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value


def prepare_sheet(root: Path, receipt: str) -> dict:
    from cognitive_core.data.workspace import digest, json_bytes, write_new

    workspace, approval, rows, _, _ = read_review_prefix(root, receipt)
    candidates, counts = select_candidates(rows)
    name = f"a1-oos-v2-{approval[:12]}"
    fields = ("candidate_id", "source_record_id", "source_intent", "source_partition", "text", "suggested_category",
              *_DECISION_FIELDS[1:])
    sheet = []
    for row in candidates:
        entry = dict.fromkeys(fields, "")
        entry.update(row)
        entry["text"] = _safe_cell(entry["text"])
        sheet.append(entry)
    review = workspace.folder("review")
    sheet_raw = _csv_bytes(fields, sheet)
    write_new(review / f"{name}-revision.csv", sheet_raw)
    evidence = counts | {
        "name": name, "source_id": SOURCE_ID, "revision": REVISION, "license": "CC-BY-4.0",
        "raw_sha256": SHA256, "acquisition_receipt_sha256": approval, "review_sheet_sha256": digest(sheet_raw),
        "data_scope": "original_train_only",
    }
    write_new(review / f"{name}-pendientes.json", json_bytes(evidence))
    return evidence


def apply_human_decisions(candidates: list[dict], decisions: list[dict], *, reviewer: str,
                          review_ref: str, conditional_approval_ref: str) -> dict:
    """Validate per-row decisions. The operator supplies the human attestation."""
    if not all(identifier(value) for value in (reviewer, review_ref, conditional_approval_ref)):
        raise ValueError("a1_human_attestation_required")
    index = {row["candidate_id"]: row for row in candidates}
    if len(candidates) > LIMIT or len(index) != len(candidates) or len(decisions) != len(candidates):
        raise ValueError("a1_incomplete_human_review")
    accepted, observed, excluded = {}, set(), []
    counter = Counter()
    for choice in decisions:
        if type(choice) is not dict or not set(_DECISION_FIELDS) <= choice.keys():
            raise ValueError("a1_invalid_human_decision")
        key = choice["candidate_id"]
        original = index.get(key)
        if original is None or key in observed or choice["text_sha256"] != original["text_sha256"]:
            raise ValueError("a1_decision_mismatch")
        if any(field in choice and choice[field] != original[field]
               for field in ("source_record_id", "source_intent", "source_partition", "suggested_category")):
            raise ValueError("a1_sheet_provenance_changed")
        if "text" in choice and choice["text"] != _safe_cell(original["text"]):
            raise ValueError("a1_sheet_text_changed")
        observed.add(key)
        decision, category, mode = choice["decision"], choice["category"], choice["mode"]
        if decision not in {"approve", "reject", "hold"} or category not in set(CATEGORIES) | _HOLD:
            raise ValueError("a1_invalid_human_decision")
        reason = choice["note"].strip() or category
        if len(reason) > 500:
            raise ValueError("a1_invalid_review_note")
        if decision == "approve":
            if mode not in _MODE.get(category, set()) or choice["polarity"] not in _REVIEW_POLARITY:
                raise ValueError("a1_ambiguous_or_mode_conflict")
            source_record_id = original["source_record_id"]
            if source_record_id in accepted:
                raise ValueError("a1_duplicate_approved_source_record")
            accepted[source_record_id] = {
                "candidate_id": key, "text_sha256": original["text_sha256"],
                "source_intent": original["source_intent"], "category": category, "mode": mode, "polarity": choice["polarity"],
                "expected_disposition": "abstain" if category == "unsupported_request" else "non_action",
                "review_reason": reason,
            }
        else:
            excluded.append({"candidate_id": key, "text_sha256": original["text_sha256"], "decision": decision,
                             "category": category, "review_reason": reason})
        counter[decision] += 1
    return {
        "schema_version": 1, "source_id": SOURCE_ID, "revision": REVISION, "source_partition": "train",
        "artifact_sha256": SHA256, "license": "CC-BY-4.0", "review_method": "human_attested",
        "reviewer": reviewer, "review_ref": review_ref, "conditional_approval_ref": conditional_approval_ref,
        "scope": "out_of_scope_only", "decisions": dict(counter), "accepted": accepted, "excluded": excluded,
    }


def record_review(root: Path, receipt: str, decisions_name: str, *, reviewer: str,
                  review_ref: str, conditional_approval_ref: str) -> dict:
    from cognitive_core.data.formats import bounded_bytes
    from cognitive_core.data.workspace import digest, json_bytes, write_new

    if Path(decisions_name).name != decisions_name or not decisions_name.endswith(".csv"):
        raise ValueError("a1_local_csv_required")
    workspace, approval, rows, _, _ = read_review_prefix(root, receipt)
    path = workspace.folder("review") / decisions_name
    if not path.is_file() or path.resolve() != path:
        raise ValueError("a1_local_csv_required")
    decisions_raw = bounded_bytes(path, 1_000_000)
    choices = list(csv.DictReader(io.StringIO(decisions_raw.decode("utf-8-sig"))))
    candidates, _ = select_candidates(rows)
    ledger = apply_human_decisions(candidates, choices, reviewer=reviewer, review_ref=review_ref,
                                  conditional_approval_ref=conditional_approval_ref)
    ledger.update(acquisition_receipt_sha256=approval, decision_csv_sha256=digest(decisions_raw))
    normalized = _approved_fragment(candidates, ledger)
    fragment = "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in normalized).encode("utf-8")
    ledger["reviewed_fragment_sha256"] = digest(fragment)
    raw = json_bytes(ledger)
    name = f"a1-oos-reviewed-{digest(raw)[:12]}.json"
    write_new(workspace.folder("manifests") / name, raw)
    if fragment:
        write_new(workspace.folder("review") / name.replace(".json", ".jsonl"), fragment)
    return {"manifest": name, "sha256": digest(raw), "rows_accepted_for_oos": len(ledger["accepted"]),
            "decisions": ledger["decisions"]}


def _approved_fragment(candidates, ledger):
    from .corpus import validate_record

    rows = []
    for source in candidates:
        source_record = source["source_record_id"]
        decision = ledger["accepted"].get(source_record)
        if decision is None:
            continue
        mode = decision["mode"]
        record = {
            "schema_version": 2, "polarity": decision["polarity"], "dialog_mode": mode,
            "expected_disposition": decision["expected_disposition"], "original_intent": source["source_intent"],
            "normalized_text": None, "context_ref": None, "label_method": "human",
            "review_ref": ledger["review_ref"], "artifact_sha256": SHA256, "slot_sources": [],
            "sample": {
                "schema_version": 1, "record_id": source["candidate_id"], "source_record_id": source_record,
                "source_id": SOURCE_ID, "revision": REVISION, "license": "CC-BY-4.0", "locale": "es-ES",
                "group_id": f"massive-a1-{source['candidate_id']}", "split": "train", "original_split": "train",
                "role": "labeled", "text": source["text"], "intent": None, "slots": [],
                "negation": _REVIEW_POLARITY[decision["polarity"]], "out_of_scope": True, "risk": "none",
                "context": {"mode": {"request": "action_proposal", "query": "query", "conversation": "out_of_scope"}[mode],
                            "ambiguous": False, "annotation_origin": "human"},
                "consent": {"kind": "licensed_public", "training_allowed": True, "revoked": False},
                "review_status": "approved_human", "privacy": "public_reviewed",
            },
        }
        validate_record(record)
        require_oos_record(ledger, record, "train")
        rows.append(record)
    return rows


def require_oos_record(ledger: dict, record: dict, partition: str) -> None:
    sample = record["sample"]
    if (partition != "train" or sample["original_split"] != "train" or sample["source_id"] != SOURCE_ID
            or sample["revision"] != REVISION or sample["license"] != "CC-BY-4.0" or sample["role"] != "labeled"
            or sample["out_of_scope"] is not True or sample["intent"] is not None or sample["slots"]
            or record["label_method"] != "human" or record["artifact_sha256"] != SHA256):
        raise ValueError("a1_oos_training_scope")
    if (type(ledger) is not dict or ledger.get("schema_version") != 1 or ledger.get("source_id") != SOURCE_ID
            or ledger.get("revision") != REVISION or ledger.get("artifact_sha256") != SHA256
            or ledger.get("source_partition") != "train" or ledger.get("license") != "CC-BY-4.0"
            or ledger.get("review_method") != "human_attested" or ledger.get("scope") != "out_of_scope_only"
            or any(not identifier(ledger.get(key)) for key in ("reviewer", "review_ref", "conditional_approval_ref"))
            or not isinstance(ledger.get("accepted"), dict) or len(ledger["accepted"]) > LIMIT):
        raise ValueError("a1_no_verified_human_ledger")
    row = ledger["accepted"].get(sample["source_record_id"])
    if (type(row) is not dict or row.get("text_sha256") != _hash(sample["text"])
            or row.get("source_intent") != record["original_intent"] or row.get("mode") != record["dialog_mode"]
            or row.get("polarity") != record["polarity"]
            or row.get("expected_disposition") != record["expected_disposition"]
            or row.get("mode") not in _MODE.get(row.get("category"), set())
            or record.get("review_ref") != ledger["review_ref"]):
        raise ValueError("a1_row_not_approved_for_oos")
