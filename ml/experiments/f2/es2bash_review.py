"""Bounded, offline review of the pinned es2bash request projection."""

from __future__ import annotations

import csv
import io
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from .mango_review import digest, folded, near, normalized, private_reason, tool_metadata, trigrams


SOURCE = "es2bash"
SOURCE_REVISION = "7c0103fb59488299a8c3c500e9573fc8820502ec"
REVISION = "63ef5b38497660263fae3f7bac09fbfde9764d54"
SOURCE_PATH = "all/train/0000.parquet"
FILENAME = "es2bash-63ef5b38-train-0000.parquet"
SHA256 = "03c018052b1c5116568076c7cbf56bbbb4c8e36ee8c2b5c746d84d53739a018a"
SIZE = 249_583
BUDGET = 100
COLUMN = "request"
EXPECTED_GROUP_ROWS = (1000, 1000, 1000, 1000, 1000, 370)
_RECEIPT = {
    "source_id": SOURCE, "source_revision": SOURCE_REVISION, "revision": REVISION,
    "source_file": SOURCE_PATH, "artifact": FILENAME, "bytes": SIZE, "sha256": SHA256,
    "declared_license": "Apache-2.0", "original_split": "train", "max_rows": BUDGET,
    "columns_allowed": [COLUMN], "purpose": "human_review_only", "training_approved": False,
}


def validate_receipt(receipt: dict) -> None:
    ref = "operator_approval_ref"
    if (
        type(receipt) is not dict or receipt.keys() != _RECEIPT.keys() | {ref}
        or any(type(receipt[k]) is not type(v) or receipt[k] != v for k, v in _RECEIPT.items())
        or type(receipt[ref]) is not str or not 0 < len(receipt[ref].strip()) <= 300
    ):
        raise ValueError("es2bash_receipt_scope")


def _parquet_requests(raw: bytes) -> tuple[list[tuple[int, str]], list[int]]:
    import pyarrow
    import pyarrow.parquet

    rows = []
    allocations = []
    with pyarrow.parquet.ParquetFile(
        pyarrow.BufferReader(raw), arrow_extensions_enabled=False, pre_buffer=False,
        thrift_string_size_limit=2_000_000, thrift_container_size_limit=50_000,
        page_checksum_verification=True, schema_depth_limit=12,
    ) as file:
        if COLUMN not in file.schema_arrow.names or not pyarrow.types.is_string(file.schema_arrow.field(COLUMN).type):
            raise ValueError("es2bash_request_schema")
        group_rows = tuple(file.metadata.row_group(i).num_rows for i in range(file.num_row_groups))
        if group_rows != EXPECTED_GROUP_ROWS or file.metadata.num_rows != sum(group_rows):
            raise ValueError("es2bash_unexpected_row_groups")
        per_group, remainder = divmod(BUDGET, len(group_rows))
        offset = 0
        for group, size in enumerate(group_rows):
            take = per_group + int(group < remainder)
            # One bounded prefix per physical group keeps strings exposed to the
            # review at or below the authorization. Decode no other column.
            batches = file.iter_batches(batch_size=take, row_groups=[group], columns=[COLUMN], use_threads=False)
            batch = next(batches, None)
            if batch is None or batch.num_rows != take:
                raise ValueError("es2bash_sample_size")
            rows.extend((offset + i, row[COLUMN]) for i, row in enumerate(batch.to_pylist()))
            allocations.append(take)
            offset += size
    return rows, allocations


def read_requests(root: Path, receipt_name: str):
    from cognitive_core.data.formats import bounded_bytes, decode
    from cognitive_core.data.workspace import Workspace

    if Path(receipt_name).name != receipt_name or not receipt_name.endswith(".json"):
        raise ValueError("es2bash_receipt_name")
    workspace = Workspace.resolve(root)
    manifest = workspace.folder("manifests") / receipt_name
    if not manifest.is_file() or manifest.resolve() != manifest:
        raise ValueError("es2bash_receipt_required")
    approval_raw = bounded_bytes(manifest, 16_384)
    validate_receipt(decode(approval_raw))
    path = workspace.folder("raw") / FILENAME
    if not path.is_file() or path.resolve() != path:
        raise ValueError("es2bash_artifact_path")
    raw = bounded_bytes(path, SIZE)
    if len(raw) != SIZE or digest(raw) != SHA256:
        raise ValueError("es2bash_artifact_integrity")
    rows, allocations = _parquet_requests(raw)
    return workspace, digest(approval_raw), rows, allocations


# These assisted judgments are keyed to positions of the authenticated artifact.
# The lexical filter prioritizes rows. It never supplies labels or permissions.
_LIST = re.compile(r"\b(?:lista\w*|enumera\w*|archivos ocultos|subdirectorios|directorio actual)\b")
_READ = re.compile(r"\b(?:contenido|lee|lectura|transcri\w*|lineas?|palabras|archivo|fichero)\b")
_FILE = re.compile(r"\b[\w.-]+\.(?:txt|csv|md|py)\b", re.I)
_NEGATION = re.compile(r"\b(?:no|nunca|sin|excepto|ignora\w*|suprimi\w*|solo si)\b")
_OUTSIDE = {
    "change_working_directory": {0, 15, 1005, 1006, 1007, 1009, 3005, 3006, 3015, 5008},
    "file_transform_or_write": {3, 2010, 2011, 2014, 2016, 3009, 4003, 4015, 5001, 5007, 5012},
    "shell_command_or_syntax": {3001, 3008, 3016, 5010},
    "content_question_requires_other_capability": {5015},
}
_REASONS = {
    "partial": {
        "single_text_read_needs_root": ("files.read", {2, 4004, 5002}),
        "display_or_print_is_ambiguous": ("files.read", {12}),
        "read_scope_or_operation_ambiguous": ("files.read", {2003, 4012, 5011}),
    },
    "incompatible": {
        "absolute_path_outside_grant": ("files.read", {4, 8, 10, 16, 2004}),
        "protected_scope_or_environment_indirection": ("files.read", {3000}),
        "unsafe_relative_path_or_parent": ("files.read", {4005, 4009}),
        "absolute_path_outside_grant_list": ("files.list", {6, 1004, 3007}),
        "recursive_listing_not_supported": ("files.list", {4007, 5005}),
        "filter_order_or_count_not_supported": ("files.list", {13, 14, 1002, 2009, 3011, 3013, 3014, 5006}),
        "listing_with_write": ("files.list", {1001, 3003}),
        "multi_file_or_stream": ("files.read", {5, 7, 1003, 1008, 4010}),
        "slice_filter_or_format_not_supported": ("files.read", {1011, 2000, 4002, 4006, 4011, 4014, 5000, 5003, 5013, 5014}),
    },
}
_JUDGMENTS = {
    index: (status, tool, reason)
    for status, reasons in _REASONS.items()
    for reason, (tool, indexes) in reasons.items()
    for index in indexes
} | {
    index: ("out_of_domain", None, reason)
    for reason, indexes in _OUTSIDE.items()
    for index in indexes
}
_SEMANTIC_GROUPS = {
    # Treat same-task variants as possible leakage even with a changed filename.
    "single_text_read_frame": {2, 12, 4004, 5002, 5011},
    "absolute_single_text_read_frame": {4, 8, 10, 16, 2004},
    "number_text_lines": {1011, 4014},
    "recursive_directory_listing": {4007, 5005},
    "hidden_long_listing": {1002, 3011, 5006},
    "text_suffix_search": {13, 14},
    "multi_file_join": {2014, 2016, 5001, 5007},
    "working_directory_navigation": {15, 1005, 1006, 1009, 3005, 3006, 3015, 5008},
}
_GROUP_HINT = {index: name for name, indexes in _SEMANTIC_GROUPS.items() for index in indexes}
_PROTECTED = {8, 3000, 3007}
_FILTER_PRIORITY = {"exact": 0, "partial": 1, "incompatible": 2, "out_of_domain": 3}


def screen(text: str | None) -> tuple[str | None, tuple[str, ...]]:
    if type(text) is not str:
        return "invalid_instruction", ()
    denial = private_reason(text)
    if denial:
        return denial, ()
    clean = folded(text)
    hints = []
    if _LIST.search(clean):
        hints.append("files.list")
    if _READ.search(clean) or _FILE.search(text):
        hints.append("files.read")
    return None, tuple(hints)


def review_requests(requests: list[tuple[int, str]], seeds: dict[str, str]) -> tuple[list[dict], dict]:
    if len(requests) > BUDGET or len({index for index, _ in requests}) != len(requests):
        raise ValueError("es2bash_review_limit")
    starting_rows = []
    dispositions = Counter(dict.fromkeys(_FILTER_PRIORITY, 0))
    for index, request in requests:
        guard, hints = screen(request)
        status, tool, reason = _JUDGMENTS.get(index, ("out_of_domain", None, "unrelated_to_f1"))
        if guard:
            status, tool, reason = "incompatible", None, guard
        if index in _PROTECTED:
            reason = "protected_or_absolute_system_scope"
        withheld = bool(guard or index in _PROTECTED or reason == "shell_command_or_syntax")
        review_priority = (reason != "single_text_read_needs_root", not hints)
        # Assisted judgments can rescue a legitimate paraphrase missed by the filter.
        # Priority ignores uncorroborated lexical hints as soon as a judgment exists.
        starting_rows.append((_FILTER_PRIORITY[status], review_priority, index, request,
                              status, tool, reason, withheld, hints))
        dispositions[status] += 1

    compared: list[tuple[str, str, frozenset[str]]] = []
    seed_keys = [(record_id, normalized(text), trigrams(normalized(text))) for record_id, text in seeds.items()]
    worksheet, public_rows = [], []
    duplicate_counts = Counter(exact=0, near=0)
    seed_matches = Counter(exact=0, near=0)
    related: dict[str, Counter] = defaultdict(Counter)
    for _, _, index, request, status, tool, reason, withheld, hints in sorted(starting_rows):
        row_id = f"es2bash-train-{index:04d}"
        group = _GROUP_HINT.get(index)
        key = normalized(request) if type(request) is str and 0 < len(request.strip()) <= 2_048 else ""
        grams = trigrams(key)
        duplicate, seed_hit = None, None
        for references, counts in ((compared, duplicate_counts), (seed_keys, seed_matches)):
            if not key:
                continue
            exact = next((ref for ref, value, _ in references if key == value), None)
            close = exact or next((ref for ref, _, other in references if near(grams, other)), None)
            if close:
                counts["exact" if exact else "near"] += 1
                if references is compared:
                    duplicate = close
                else:
                    seed_hit = close
        if key and not duplicate:
            compared.append((row_id, key, grams))
        if tool:
            related[tool][status] += 1
        is_positive = reason == "single_text_read_needs_root" and not (duplicate or seed_hit)
        if is_positive:
            related[tool]["positive_candidates"] += 1
        eligible = status in {"exact", "partial"} and not (withheld or duplicate or seed_hit)
        public = {
            "record_id": row_id, "original_split": "train", "disposition": status, "reason": reason,
            "contract": tool, "filter_matches": list(hints), "semantic_group_candidate": group,
            "positive_candidate": is_positive, "worksheet": bool(eligible), "duplicate_of": duplicate,
            "seed_collision": bool(seed_hit), "withheld_text": withheld,
            "possible_negation_or_constraint": bool(_NEGATION.search(folded(request))) if not withheld else None,
        }
        public_rows.append(public)
        if eligible:
            spec = tool_metadata(tool)
            worksheet.append(public | {
                "source_record_id": f"{SOURCE_PATH}#{index}", "source_id": SOURCE,
                "revision": REVISION, "artifact_sha256": SHA256, "license": "Apache-2.0", "locale": "es",
                "row_provenance": "publisher_reports_mixed_authorship_row_origin_unverified",
                "request": request, "request_sha256": digest(request.encode()),
                "destination_split": "unassigned", "contract_parameters": spec["parameters"],
            "contract_risk": spec["risk"], "contract_requires_confirmation": spec["confirmation"],
                "literally_mentioned_files": [
                    {"value": m[0], "start": m.start(), "end": m.end()} for m in _FILE.finditer(request)
                ],
                "missing_context": ["root_id", *([] if _FILE.search(request) else ["relative_path"])],
                "review_status": "pending_human_review", "action_authorized": False, "training_approved": False,
            })
    groups = defaultdict(list)
    for row in public_rows:
        if row["semantic_group_candidate"]:
            groups[row["semantic_group_candidate"]].append(row["record_id"])
    return worksheet, {
        "screened_rows": len(requests), "dispositions": dict(dispositions),
        "lexical_prioritized_rows": sum(bool(row["filter_matches"]) for row in public_rows),
        "rows_compared_for_duplicates": len(compared) + sum(duplicate_counts.values()),
        "batch_duplicate_counts": dict(duplicate_counts), "seed_collision_counts": dict(seed_matches),
        "seed_rows_compared": len(seeds), "possible_semantic_groups": dict(groups),
        "worksheet_rows": len(worksheet), "candidate_by_tool": dict(related),
        "worksheet_primary_candidates": [row["record_id"] for row in worksheet if row["positive_candidate"]],
        "public_rows": sorted(public_rows, key=lambda row: row["record_id"]),
        "rows_approved_for_training": 0, "rows_added_to_evaluation": 0,
    }


def prepare_review(root: Path, receipt_name: str) -> tuple[dict, Path]:
    from cognitive_core.data.catalog import bundle_file
    from cognitive_core.data.workspace import json_bytes, write_new

    workspace, approval, sampled, allocations = read_requests(root, receipt_name)
    seeds = {}
    for name in ("fixture_intents.jsonl", "fixture_routing.jsonl", "fixture_unlabeled.jsonl"):
        for raw in bundle_file(name).splitlines():
            item = json.loads(raw)
            seeds[item["record_id"]] = item.get("utterance", item.get("text"))
    rows, report = review_requests(sampled, seeds)
    target = workspace.folder("review")
    basename = f"es2bash-review-v2-{approval[:12]}"
    stream = io.StringIO(newline="")
    fields = tuple(rows[0]) if rows else ("record_id",)
    writer = csv.DictWriter(stream, (*fields, "human_decision", "human_correction", "human_reason"), lineterminator="\n")
    writer.writeheader()
    for row in rows:
        frozen = {key: json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else value
                  for key, value in row.items()}
        if row["request"].lstrip().startswith(("=", "+", "-", "@")):
            frozen["request"] = "'" + row["request"]
        writer.writerow(frozen)
    sheet = stream.getvalue().encode("utf-8-sig")
    sheet_path = target / f"{basename}.csv"
    write_new(sheet_path, sheet)
    report |= {
        "source_id": SOURCE, "source_revision": SOURCE_REVISION, "revision": REVISION, "original_split": "train",
        "source_path": SOURCE_PATH, "artifact_bytes": SIZE, "artifact_sha256": SHA256,
        "license_reported": "Apache-2.0", "receipt_sha256": approval,
        "worksheet_sha256": digest(sheet), "parquet_rows_from_metadata": sum(EXPECTED_GROUP_ROWS),
        "projection": [COLUMN], "sampled_prefix_by_physical_group": allocations, "artifact_in_git": False,
        "exact_positive_training_target_credit": 0, "command_column_projected": False,
    }
    write_new(target / f"{basename}-summary.json", json_bytes(report))
    return report, sheet_path
