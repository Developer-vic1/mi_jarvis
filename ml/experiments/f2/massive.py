"""Opt-in inspection of the exact A1 training artifact. No network or fit."""

from __future__ import annotations

from collections import Counter
from itertools import islice
from pathlib import Path
import re

SOURCE_ID = "massive_es"
REVISION = "c3c255de64263536129348a165e680d0798c90b3"
FILENAME = "train-00000-of-00001.parquet"
URL = f"https://huggingface.co/datasets/AmazonScience/massive/resolve/{REVISION}/es-ES/{FILENAME}"
SHA256 = "d36c8a8e94abcf1c796609ccd0dba8d14c19988167ad829412baeca1b97ecb64"
MAX_BYTES = 786_173
MAX_REVIEW_ROWS = 300
_COLUMNS = ("id", "locale", "partition", "intent", "utt")
_PROJECTION = (*_COLUMNS, "annot_utt")
_SLOT = re.compile(r"\[([a-z][a-z0-9_]{0,63})\s*:\s*([^\[\]]+?)\s*\]")


def _authorized_receipt(value: dict) -> str:
    expected = {
        "schema_version": 1, "source_id": SOURCE_ID, "purpose": "review", "license": "CC-BY-4.0",
        "revision": REVISION, "url": URL, "filename": FILENAME, "sha256": SHA256,
        "max_bytes": MAX_BYTES, "locale": "es-ES", "split": "train",
        "max_review_rows": MAX_REVIEW_ROWS, "privacy": "raw_unreviewed_local_only", "approved": True,
    }
    if type(value) is not dict or value.keys() != expected.keys() | {"approval_ref"}:
        raise ValueError("explicit_a1_review_authorization_required")
    for key, expected_value in expected.items():
        if type(value[key]) is not type(expected_value) or value[key] != expected_value:
            raise ValueError("a1_scope_mismatch")
    if type(value["approval_ref"]) is not str or not value["approval_ref"].strip() or len(value["approval_ref"]) > 300:
        raise ValueError("a1_approval_reference_required")
    return value["approval_ref"]


def read_review_prefix(root: Path, receipt: str):
    from cognitive_core.data.formats import bounded_bytes, decode, mapping
    from cognitive_core.data.workspace import Workspace, digest

    if Path(receipt).name != receipt or not receipt.endswith(".json"):
        raise ValueError("invalid_receipt_name")
    workspace = Workspace.resolve(root)
    manifest = workspace.folder("manifests") / receipt
    if not manifest.is_file() or manifest.resolve() != manifest:
        raise ValueError("explicit_a1_review_authorization_required")
    approval_raw = bounded_bytes(manifest, 16_384)
    _authorized_receipt(mapping(decode(approval_raw)))
    path = workspace.folder("raw") / FILENAME
    if not path.is_file() or path.resolve() != path:
        raise ValueError("a1_artifact_missing_or_link")
    raw = bounded_bytes(path, MAX_BYTES)
    if len(raw) != MAX_BYTES or digest(raw) != SHA256:
        raise ValueError("a1_artifact_integrity")

    import pyarrow
    import pyarrow.parquet

    with pyarrow.parquet.ParquetFile(
        pyarrow.BufferReader(raw), arrow_extensions_enabled=False, pre_buffer=False,
        thrift_string_size_limit=2_000_000, thrift_container_size_limit=50_000,
        page_checksum_verification=True, schema_depth_limit=12,
    ) as parquet:
        if not set(_PROJECTION) <= set(parquet.schema_arrow.names):
            raise ValueError("a1_unexpected_schema")
        expected = parquet.metadata.num_rows
        if not MAX_REVIEW_ROWS <= expected <= 20_000:
            raise ValueError("a1_unexpected_rows")
        batches = parquet.iter_batches(batch_size=20, columns=_PROJECTION, use_threads=False)
        sample = list(islice((row for batch in batches for row in batch.to_pylist()), MAX_REVIEW_ROWS))
        row_groups = parquet.num_row_groups
    return workspace, digest(approval_raw), sample, expected, row_groups


def inspect_a1(root: Path, receipt: str) -> dict:
    from cognitive_core.data.workspace import json_bytes, write_new

    workspace, approval_hash, sample, expected, row_groups = read_review_prefix(root, receipt)
    reviewed = _screen(sample)
    details = _audit_annotations(sample)
    result = {
        "source_id": SOURCE_ID, "revision": REVISION, "url": URL, "artifact": FILENAME, "sha256": SHA256,
        "artifact_bytes": MAX_BYTES, "approved_max_bytes": MAX_BYTES, "role": "review_only",
        "approval_sha256": approval_hash, "license": "CC-BY-4.0",
        "attribution": "Amazon Science, MASSIVE, FitzGerald et al.",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "parquet_metadata_rows": {"train": expected}, "row_groups": row_groups, "review": reviewed,
        "sample_method": "first_300_training_rows_in_file_order",
        "projection": list(_PROJECTION), "quality_and_mapping": details,
        "source_terms": "public_CC-BY-4.0_with_attribution_and_changes_disclosed",
        "worker_id_projected": False, "raw_utterances_published": 0, "training_rows": 0,
        "privacy_status": "screening_and_assisted_local_review_pending_human_approval",
        "validation_downloaded": False, "test_downloaded": False,
    }
    write_new(workspace.folder("review") / f"massive-a1-audit-v2-{approval_hash[:16]}.json", json_bytes(result))
    return result


def _screen(rows) -> dict:
    import unicodedata
    from cognitive_core.data.samples import SENSITIVE, normalize

    ids, utterances = set(), set()
    rejected = Counter()
    intents = Counter()
    count = 0
    for row in rows:
        count += 1
        row_id, text, intent = row["id"], row["utt"], row["intent"]
        if (row["locale"] != "es-ES" or row["partition"] != "train"
                or type(row_id) not in {str, int} or type(text) is not str or not 0 < len(text.strip()) <= 2_048
                or (type(intent) is not int and (type(intent) is not str or not intent.isascii() or
                                                len(intent) > 80 or not intent.replace("_", "").isalnum()))):
            rejected["schema_or_scope"] += 1
        elif SENSITIVE.search(unicodedata.normalize("NFKC", text)):
            rejected["sensitive_pattern"] += 1
        elif row_id in ids or normalize(text) in utterances:
            rejected["duplicate"] += 1
        else:
            ids.add(row_id)
            utterances.add(normalize(text))
            intents[str(intent)] += 1
    return {"rows_screened": count, "valid_for_manual_review": sum(intents.values()),
            "rejections": dict(rejected), "upstream_intent_counts": dict(intents)}


def annotated_spans(text: str, annotated: str) -> list[tuple[str, int, int]]:
    """Project upstream markup back onto the exact original, or reject it."""
    pieces, spans = [], []
    previous = length = 0
    if type(annotated) is not str or len(annotated) > 8_192:
        raise ValueError("annotation_shape")
    for match in _SLOT.finditer(annotated):
        prefix = annotated[previous:match.start()]
        value = match[2]
        if "[" in prefix or "]" in prefix or not value.strip():
            raise ValueError("annotation_markup")
        length += len(prefix)
        spans.append((match[1], length, length + len(value)))
        pieces.extend((prefix, value))
        length += len(value)
        previous = match.end()
    suffix = annotated[previous:]
    if "[" in suffix or "]" in suffix:
        raise ValueError("annotation_markup")
    pieces.append(suffix)
    if "".join(pieces) != text:
        raise ValueError("annotation_original_mismatch")
    return spans


def _audit_annotations(rows) -> dict:
    from cognitive_core.data.samples import SENSITIVE, normalize

    from .taxonomy import draft_mappings

    source_rows = draft_mappings().values()
    labels = {row["source_numeric_id"]: row for row in source_rows}
    exclusions, disposition, slot_labels, name_counts = Counter(), Counter(), Counter(), Counter()
    matched, ids, texts, shingles = set(), set(), {}, []
    near_pairs = annotation_rows = conflicts = exact_ids = exact_texts = 0
    for row in rows:
        rule = labels.get(row["intent"])
        if rule is None or row["locale"] != "es-ES" or row["partition"] != "train":
            exclusions["unknown_label_or_scope"] += 1
            continue
        original = row["utt"]
        if type(original) is not str or not 0 < len(original.strip()) <= 2_048:
            exclusions["utterance_shape"] += 1
            continue
        if SENSITIVE.search(normalize(original)):
            exclusions["sensitive_pattern"] += 1
            continue
        row_id, normalized = row["id"], normalize(original)
        if row_id in ids or normalized in texts:
            exact_ids += int(row_id in ids)
            exact_texts += int(normalized in texts)
            conflicts += int(normalized in texts and texts[normalized] != rule["source_intent"])
            continue
        ids.add(row_id)
        texts[normalized] = rule["source_intent"]
        if len(normalized) >= 12:
            grams = {normalized[i:i + 3] for i in range(len(normalized) - 2)}
            near_pairs += sum(len(grams & other) >= 0.85 * len(grams | other) for other in shingles)
            shingles.append(grams)
        name_counts[rule["source_intent"]] += 1
        disposition[rule["disposition"]] += 1
        try:
            literal_spans = annotated_spans(original, row["annot_utt"])
        except ValueError as error:
            exclusions[str(error)] += 1
            continue
        annotation_rows += 1
        if literal_spans:
            matched.add(row_id)
            slot_labels.update(label for label, _, _ in literal_spans)
    return {
        "intent_labels": dict(name_counts), "distinct_intents": len(name_counts),
        "taxonomy_dispositions": dict(disposition), "rows_with_exact_annotated_projection": annotation_rows,
        "rows_with_exact_spans": len(matched), "exact_slot_labels": dict(slot_labels),
        "duplicate_ids": exact_ids, "duplicate_normalized_texts": exact_texts,
        "duplicates_with_label_conflict": conflicts, "near_pairs_char_trigram_jaccard_ge_085": near_pairs,
        "issues": dict(exclusions), "canonical_labels_promoted": 0,
    }
