"""Offline, bounded inspection of volume rows from the verified MASSIVE A1 file."""

from __future__ import annotations

import csv
import io
import json
from collections import Counter, defaultdict
from pathlib import Path

from . import massive
from .mango_review import digest, near, normalized, trigrams
from .taxonomy import draft_mappings


LABELS = ("audio_volume_up", "audio_volume_down", "audio_volume_mute", "audio_volume_other")
METADATA = ("id", "intent", "locale", "partition")
MAX_PER_LABEL = 25
MAX_ROWS = 100
TOTAL_TRAIN_ROWS = 11_514
PURPOSE = "local_audio_semantic_review_only"
_RECEIPT = {
    "base": "3bdb10c", "source_id": massive.SOURCE_ID, "revision": massive.REVISION,
    "file": massive.FILENAME, "bytes": massive.MAX_BYTES, "sha256": massive.SHA256,
    "license": "CC-BY-4.0", "locale": "es-ES", "split": "train",
    "max_rows": MAX_ROWS, "max_per_label": MAX_PER_LABEL, "purpose": PURPOSE,
    "downloads_approved": False, "training_approved": False,
}


def validate_receipt(receipt: dict) -> None:
    ref = "operator_approval_ref"
    if (
        type(receipt) is not dict or receipt.keys() != _RECEIPT.keys() | {ref}
        or any(type(receipt[k]) is not type(v) or receipt[k] != v for k, v in _RECEIPT.items())
        or type(receipt[ref]) is not str or not 0 < len(receipt[ref].strip()) <= 300
    ):
        raise ValueError("massive_volume_receipt_scope")


def select_ids(rows, labels: dict[int, str]) -> tuple[dict[str, int], dict[str, str]]:
    observed = set()
    by_label = defaultdict(list)
    for row in rows:
        record_id = row["id"]
        if (type(record_id) is not str or not record_id.isascii() or not record_id.isdecimal()
                or record_id in observed or row["locale"] != "es-ES" or row["partition"] != "train"
                or type(row["intent"]) is not int or not 0 <= row["intent"] < 60):
            raise ValueError("massive_volume_metadata")
        observed.add(record_id)
        if row["intent"] in labels:
            by_label[labels[row["intent"]]].append(record_id)
    if len(observed) != TOTAL_TRAIN_ROWS:
        raise ValueError("massive_volume_metadata_count")
    counts = {label: len(by_label[label]) for label in LABELS}
    selected = {record_id: label for label in LABELS
                for record_id in sorted(by_label[label], key=lambda value: (int(value), value))[:MAX_PER_LABEL]}
    if len(selected) > MAX_ROWS:
        raise ValueError("massive_volume_limit")
    return counts, selected


def _project(raw: bytes) -> tuple[dict, list[dict]]:
    import pyarrow as pa
    import pyarrow.dataset as ds
    import pyarrow.parquet as pq

    labels = {rule["source_numeric_id"]: name for name, rule in draft_mappings().items() if name in LABELS}
    with pq.ParquetFile(
        pa.BufferReader(raw), arrow_extensions_enabled=False, pre_buffer=False,
        thrift_string_size_limit=2_000_000, thrift_container_size_limit=50_000,
        page_checksum_verification=True, schema_depth_limit=12,
    ) as parquet:
        schema = parquet.schema_arrow
        if not {*METADATA, "utt"} <= set(schema.names) or parquet.metadata.num_rows != TOTAL_TRAIN_ROWS:
            raise ValueError("massive_volume_schema")
        if not all(pa.types.is_string(schema.field(name).type) for name in ("id", "locale", "partition", "utt")):
            raise ValueError("massive_volume_types")
        batches = parquet.iter_batches(batch_size=512, columns=list(METADATA), use_threads=False)
        counts, selected = select_ids((row for batch in batches for row in batch.to_pylist()), labels)

    # Only selected rows emerge from the scanner. Parquet may decode pages containing other rows.
    fragment = ds.ParquetFileFormat().make_fragment(pa.BufferReader(raw))
    projected = fragment.to_table(
        schema=schema, columns=["id", "utt"], filter=ds.field("id").isin(list(selected)), use_threads=False,
    )
    if projected.num_rows != len(selected):
        raise ValueError("massive_volume_projection_size")
    texts = {row["id"]: row["utt"] for row in projected.to_pylist()}
    if texts.keys() != selected.keys():
        raise ValueError("massive_volume_projection_ids")
    return counts, [{"id": record_id, "label": label, "text": texts[record_id]}
                    for record_id, label in selected.items()]


def read_volume(root: Path, receipt_name: str):
    from cognitive_core.data.formats import bounded_bytes, decode
    from cognitive_core.data.workspace import Workspace

    if Path(receipt_name).name != receipt_name or not receipt_name.endswith(".json"):
        raise ValueError("massive_volume_receipt_name")
    workspace = Workspace.resolve(root)
    receipt_path = workspace.folder("manifests") / receipt_name
    source = workspace.folder("raw") / massive.FILENAME
    if not receipt_path.is_file() or receipt_path.resolve() != receipt_path:
        raise ValueError("massive_volume_receipt_required")
    if not source.is_file() or source.resolve() != source:
        raise ValueError("massive_volume_artifact_path")
    approval = bounded_bytes(receipt_path, 16_384)
    validate_receipt(decode(approval))
    raw = bounded_bytes(source, massive.MAX_BYTES)
    if len(raw) != massive.MAX_BYTES or digest(raw) != massive.SHA256:
        raise ValueError("massive_volume_artifact_integrity")
    totals, rows = _project(raw)
    return workspace, digest(approval), totals, rows


# Frozen local references from previous reviews. Their contents never enter Git.
_PREVIOUS = {
    "mango": ("mango-review-v3-c7269a04dcce.csv", "006ec419f0dc739559fdd976968d33dc458f1a384267c344d75ae56d5067341f",
              "text", 55),
    "es2bash": ("es2bash-review-v2-1d7ae9acf555.csv", "1753a4b20eb14464bd521751c9f296a2d25aaa8ebaacb331301f851e873770e5",
                "request", 7),
}
_OOS = ("a1-oos-v2-bbc6a48049f5-revision.csv", "fe6a6a1257ae89329a7cf89baa1ae1f32fad41937359aa6196cd20c972e1fd64",
        "text", 279)


def _reference(folder: Path, definition) -> list[dict]:
    from cognitive_core.data.formats import bounded_bytes

    filename, sha256, _, count = definition
    path = folder / filename
    if not path.is_file() or path.resolve() != path:
        raise ValueError("semantic_reference_required")
    raw = bounded_bytes(path, 128_000)
    if digest(raw) != sha256:
        raise ValueError("semantic_reference_integrity")
    rows = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline="")))
    if len(rows) != count:
        raise ValueError("semantic_reference_count")
    return rows


def _fingerprint(text: str):
    key = normalized(text)
    return key, trigrams(key)


def _collision(finger, refs) -> str | None:
    key, grams = finger
    if any(key == other for other, _ in refs):
        return "exact"
    if any(near(grams, candidate) for _, candidate in refs):
        return "near"
    return None


def audit_volume(sampled, seeds: list[str], oos: list[dict]) -> tuple[list[dict], dict]:
    from cognitive_core.data.samples import SENSITIVE

    from .semantic_review import VOLUME, audio_entities

    sampled_ids = {row["id"] for row in sampled}
    if not 0 < len(sampled) <= MAX_ROWS or sampled_ids != VOLUME.keys() or len(sampled_ids) != len(sampled):
        raise ValueError("unchecked_massive_volume_review_rows")
    if (any(row["source_partition"] != "train" for row in oos)
            or len({row["source_record_id"] for row in oos}) != len(oos)):
        raise ValueError("semantic_oos_reference_scope")
    oos_ids = {row["source_record_id"] for row in oos}
    seed_refs = [_fingerprint(text) for text in seeds]
    oos_refs = [_fingerprint(row["text"]) for row in oos]
    batch_refs = []
    seen = {}
    stats: dict[str, Counter] = defaultdict(Counter)
    families = defaultdict(list)
    public_rows, worksheet = [], []
    for row in sampled:
        record_id, text, source_label = row["id"], row["text"], row["label"]
        if type(text) is not str or not 0 < len(text.strip()) <= 2_048 or SENSITIVE.search(normalized(text)):
            raise ValueError("invalid_massive_volume_review_text")
        judgment, reason, family = VOLUME[record_id]
        evidence = judgment.record(family=family, entities=audio_entities(text, judgment), text=text)
        finger = _fingerprint(text)
        duplicate = _collision(finger, batch_refs)
        seed_hit = _collision(finger, seed_refs)
        queue_hit = "same_source_id" if record_id in oos_ids else _collision(finger, oos_refs)
        collision = {"batch": duplicate, "seed": seed_hit, "oos_queue": queue_hit}
        for scope, kind in collision.items():
            if kind is not None:
                stats["collisions"][f"{scope}_{kind}"] += 1
        public_id = f"massive-volume-{record_id}"
        duplicate_of = seen.get(finger[0])
        if duplicate != "exact":
            batch_refs.append(finger)
            seen[finger[0]] = public_id
        # Keep contrasts available for human review while avoiding double-credit.
        priority = (
            judgment.fit == "shape_compatible" and judgment.polarity == "positive"
            and judgment.mode in {"request", "query"} and not judgment.clarification
            and not any(collision.values())
        )
        queue_status = ("hold_collision" if any(collision.values()) else
                        "priority_candidate" if priority else "pending_human_review")
        record = {
            "record_id": public_id, "source_record_id": record_id, "original_intent": source_label,
            "reason": reason, **evidence, "queue_status": queue_status, "duplicate_of": duplicate_of,
            "collision": collision, "original_split": "train", "destination_split": "unassigned",
        }
        public_rows.append(_redact(record))
        worksheet.append(record | {
            "text": text, "text_sha256": digest(text.encode()), "source_id": massive.SOURCE_ID,
            "locale": "es-ES", "source_revision": massive.REVISION, "license": "CC-BY-4.0",
            "artifact_sha256": massive.SHA256,
        })
        families[family].append(public_id)
        stats["sample"][source_label] += 1
        stats["domain"][evidence["domain"]] += 1
        stats["contract_fit"][evidence["contract_fit"]] += 1
        stats["polarity"][evidence["polarity"]] += 1
        stats["queue"][queue_status] += 1
        stats["clarification"]["required"] += bool(evidence["clarification"])
        stats["parameters"][evidence["parameter_status"]] += 1

    return worksheet, {
        "screened_rows": len(sampled), "seed_reference_count": len(seeds), "oos_reference_count": len(oos),
        "semantics": {axis: dict(counts) for axis, counts in stats.items()},
        "families": {family: ids for family, ids in families.items() if len(ids) > 1},
        "public_rows": public_rows, "approved_for_training": 0, "added_to_evaluation": 0,
    }


def _redact(record):
    return record | {"entities": [dict(type=item["type"], start=item["start"], end=item["end"])
                                  for item in record["entities"]]}


def review_previous(folder: Path) -> tuple[list[dict], dict]:
    from .semantic_review import previous_semantics

    worksheet, stats = [], Counter()
    for source, reference in _PREVIOUS.items():
        for row in _reference(folder, reference):
            if source == "mango" and not row["nearest_contract"]:
                continue
            if row["original_split"] != "train" or row["destination_split"] != "unassigned":
                raise ValueError("previous_semantic_split")
            text = row[reference[2]]
            record = previous_semantics(text, row["reason"])
            worksheet.append({
                "record_id": row["record_id"], "source_record_id": row["source_record_id"],
                "source_id": row["source_id"], "source_revision": row["revision"],
                "artifact_sha256": row["artifact_sha256"], "license": row["license"], "locale": row["locale"],
                "text": text, "original_split": "train", "destination_split": "unassigned",
                "reason": row["reason"], **record,
            })
            stats[f"{source}_{record['contract_fit']}"] += 1
    if len(worksheet) != 10:
        raise ValueError("previous_semantic_review_count")
    return worksheet, {"counts": dict(stats), "public_rows": [_redact({k: v for k, v in row.items() if k != "text"})
                                                          for row in worksheet]}


def _write_sheet(path, rows):
    from cognitive_core.data.workspace import write_new

    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, (*rows[0], "human_decision", "human_correction", "human_reason"), lineterminator="\n")
    writer.writeheader()
    for row in rows:
        framed = {key: json.dumps(value, ensure_ascii=False) if isinstance(value, (list, dict)) else value
                  for key, value in row.items()}
        if framed["text"].lstrip().startswith(("=", "+", "-", "@")):
            framed["text"] = "'" + framed["text"]
        writer.writerow(framed)
    raw = stream.getvalue().encode("utf-8-sig")
    write_new(path, raw)
    return digest(raw)


def prepare_review(root: Path, receipt: str) -> dict:
    from cognitive_core.data.catalog import bundle_file
    from cognitive_core.data.workspace import json_bytes, write_new

    workspace, approval, counts, sampled = read_volume(root, receipt)
    folder = workspace.folder("review")
    seeds = []
    for name in ("fixture_intents.jsonl", "fixture_routing.jsonl", "fixture_unlabeled.jsonl"):
        for raw in bundle_file(name).splitlines():
            seed = json.loads(raw)
            seeds.append(seed.get("utterance", seed.get("text")))
    rows, report = audit_volume(sampled, seeds, _reference(folder, _OOS))
    old_rows, previous = review_previous(folder)
    suffix = approval[:12]
    sheet = f"massive-volume-review-v2-{suffix}.csv"
    retro = f"retro-semantic-review-v2-{suffix}.csv"
    priority = {"priority_candidate": 0, "pending_human_review": 1, "hold_collision": 2}
    report |= {
        "source_id": massive.SOURCE_ID, "revision": massive.REVISION, "sha256": massive.SHA256,
        "artifact_bytes": massive.MAX_BYTES, "approval_sha256": approval, "metadata_rows": TOTAL_TRAIN_ROWS,
        "available_label_counts": counts, "max_rows": MAX_ROWS, "max_per_label": MAX_PER_LABEL,
        "metadata_projection": list(METADATA), "selected_projection": ["id", "utt"], "original_split": "train",
        "new_download_bytes": 0, "training_approved": False, "frozen_evaluation_touched": False,
        "previous_partial_review": previous,
        "worksheet_sha256": _write_sheet(folder / sheet, sorted(rows, key=lambda row: priority[row["queue_status"]])),
        "previous_worksheet_sha256": _write_sheet(folder / retro, old_rows),
    }
    write_new(folder / f"massive-volume-summary-v2-{suffix}.json", json_bytes(report))
    return report | {"local_sheet": sheet, "local_previous_sheet": retro}
