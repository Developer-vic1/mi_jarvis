"""Opt-in inspection of the exact A1 training artifact. No network or fit."""

from __future__ import annotations

from collections import Counter
from itertools import islice
from pathlib import Path

SOURCE_ID = "massive_es"
REVISION = "c3c255de64263536129348a165e680d0798c90b3"
FILENAME = "train-00000-of-00001.parquet"
URL = f"https://huggingface.co/datasets/AmazonScience/massive/resolve/{REVISION}/es-ES/{FILENAME}"
SHA256 = "d36c8a8e94abcf1c796609ccd0dba8d14c19988167ad829412baeca1b97ecb64"
MAX_BYTES = 786_173
MAX_REVIEW_ROWS = 300
_COLUMNS = ("id", "locale", "partition", "intent", "utt")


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


def inspect_a1(root: Path, receipt: str) -> dict:
    from cognitive_core.data.formats import bounded_bytes, decode, mapping
    from cognitive_core.data.workspace import Workspace, digest, json_bytes, write_new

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
        if not set(_COLUMNS) <= set(parquet.schema_arrow.names):
            raise ValueError("a1_unexpected_schema")
        expected = parquet.metadata.num_rows
        if not MAX_REVIEW_ROWS <= expected <= 20_000:
            raise ValueError("a1_unexpected_rows")
        batches = parquet.iter_batches(batch_size=20, columns=_COLUMNS, use_threads=False)
        reviewed = _screen(islice((row for batch in batches for row in batch.to_pylist()), MAX_REVIEW_ROWS))
    result = {
        "source_id": SOURCE_ID, "revision": REVISION, "url": URL, "artifact": FILENAME, "sha256": SHA256,
        "artifact_bytes": len(raw), "approved_max_bytes": MAX_BYTES, "role": "review_only",
        "approval_sha256": digest(approval_raw), "license": "CC-BY-4.0",
        "attribution": "Amazon Science, MASSIVE, FitzGerald et al.",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "parquet_metadata_rows": {"train": expected}, "review": reviewed,
        "worker_id_projected": False, "raw_utterances_published": 0, "training_rows": 0,
        "privacy_status": "automated_sample_screening_only_pending_human_review",
        "validation_downloaded": False, "test_downloaded": False,
    }
    write_new(workspace.folder("review") / f"massive-a1-{digest(approval_raw)[:16]}.json", json_bytes(result))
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
