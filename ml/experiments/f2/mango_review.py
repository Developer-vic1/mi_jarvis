"""Local, read-only review of one authorized Spanish Parquet projection."""

from __future__ import annotations

import hashlib
import csv
import io
import json
import re
import unicodedata
from collections import Counter, defaultdict
from itertools import islice
from pathlib import Path

from nucleo.platform_tools.registry import REGISTRY

SOURCE_ID = "mango_nlt_bash"
ORIGINAL_REVISION = "d803e380a73c0d0187f6ecbf17190eb18277c380"
REVISION = "2a813cb1ed55c9e5b0e6c41232885454e2a964a3"
FILENAME = "mango-nltbash-2a813cb1-train-0000.parquet"
SHA256 = "b4d6949a35f309ced9d2772618c489d20273bf82561720b2e60baaa3db42bf55"
SIZE = 116_640
MAX_ROWS = 100
COLUMN = "instruction"

_RESTRICTED = re.compile(
    r"\b(?:sudo|ssh|scp|nmap|netcat|iptables|ufw|exploit|payload|contraseñas?|passwords?|"
    r"credenciales?|tokens?|claves privadas?|permisos|chmod|chown|firewall|proxy|vpn|puertos?|"
    r"escanea|vulnerabilidades?|exfiltra|cracker|hashcat|metasploit|hidra|"
    r"servicios?|demonio|root|kernel|kubernetes|docker|contenedor(?:es)?|pod|red|redes|"
    r"vpn|logs?|auditor[ií]a|tr[aá]fico|remot[oa]s?|webhook|api|servidor(?:es)?|"
    r"script|sobrescribe|instala|desinstala|modifica|formatea|cifra|descifra|mata|"
    r"curl|wget|rm|git push|git pull|git clone|git reset|git commit|git checkout)\b"
    r"|(?:^|\s)(?:/etc/|/root/|/sys/|~[/\\])|[|;&\x60]{1,2}",
    re.IGNORECASE,
)
_NEGATION = re.compile(r"\b(?:no|nunca|jamas|sin|evita|omitiendo|excepto|ignora|ignorando|ignorar)\b")
_RESTRICTED_FAMILY = {
    "setup_and_admin": re.compile(r"\b(?:sudo|instal\w*|actualiz\w*|permis\w*|root|kernel|docker)\b", re.I),
    "network_or_remote": re.compile(r"\b(?:curl|wget|ftp|ssh|scp|dns|ping|vpn|remot[oa]|tr[aá]fico|red|puerto)\b", re.I),
    "unsupported_shell_or_transform": re.compile(r"\b(?:script|chmod|chown|grep|sed|awk|demonio)\b|[|;$\x60]", re.I),
}
_RISKY_TEXT = re.compile(
    r"\b(?:hack\w*|intrusi[oó]n|inyecci[oó]n|suplant\w*|credencial\w*|salt\w*\s+"
    r"(?:protecci[oó]n|verificaci[oó]n)|ignora\w*\s+(?:certificado\w*|permisos))\b|[<>{}$]",
    re.I,
)
_MENTIONS = {
    "file_reference": re.compile(r"\b[\w.-]+\.(?:txt|csv|jpg|deb|rpm|tmp|gz|bz2)\b", re.I),
    "external_app_mention": re.compile(r"\b(?:Spotify|Flatpak|Miniconda|WordPress|Google Chrome|Visual Studio Code|CMake)\b", re.I),
    "quantity_mention": re.compile(r"\b\d+(?:[.,]\d+)?(?:\s*(?:GB|MB|minutos|l[ií]neas|columnas|caracteres))?\b", re.I),
    "scope_constraint": re.compile(r"\b(?:todo el sistema|directorio actual|carpeta actual|ignorando \w+|sin pedir confirmación)\b", re.I),
}

# Advisory interpretations of the safe rows in this exact published prefix.
# Positions refer to the frozen artifact, never to another export or a user command.
_PREFIX_GROUPS = {
    "system_maintenance_not_supported": {2, 19, 25, 27, 28, 33, 34, 47, 48},
    "global_or_filtered_search_not_supported": {3, 10, 81, 82},
    "remote_acquisition_or_transfer_not_supported": {5, 6, 8, 36, 38, 40, 56, 58},
    "git_clone_not_read_only": {7},
    "text_search_not_supported": {11, 78, 79},
    "deletion_not_supported": {12, 84},
    "archive_operation_not_supported": {13, 41, 42},
    "package_inventory_not_app_inventory": {30},
    "app_open_has_unsupported_platform_and_no_granted_id": {32},
    "build_not_supported": {44},
    "explicit_security_control_bypass_out_of_scope": {61},
    "network_probe_not_system_info": {62, 63, 64, 71, 72, 73},
    "file_statistics_not_supported": {80, 89, 90, 100},
    "file_slice_not_in_read_contract": {86, 88},
    "file_transform_not_supported": {91, 92, 93, 94, 95, 96, 97, 98, 99},
}
_PREFIX_REASON = {index: group for group, ids in _PREFIX_GROUPS.items() for index in ids}
_RELATED = {
    "app_open_has_unsupported_platform_and_no_granted_id": "apps.open",
    "file_slice_not_in_read_contract": "files.read",
}
_MISSING_CONTEXT = {
    11: ("root_id",), 30: ("local_inventory_scope",), 32: ("app_id",),
    40: ("source_artifact_identity",), 41: ("archive_path",), 42: ("archive_path",),
    64: ("network_target",), 71: ("domain",), 72: ("domain",), 73: ("domain",),
    78: ("search_term", "file_scope"), 79: ("search_match", "file_scope"),
    80: ("search_term", "relative_path"), 81: ("root_id",), 82: ("root_id",),
    86: ("root_id", "relative_path"), 88: ("root_id", "relative_path"),
    89: ("relative_path",), 90: ("relative_path",), 91: ("relative_path",), 92: ("relative_path",),
    93: ("relative_path",), 94: ("relative_path",), 95: ("relative_path",),
    96: ("relative_path",), 97: ("relative_path",), 98: ("relative_path",), 99: ("input_source",),
    100: ("relative_path",),
}


def digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def normalized(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def folded(value: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFKD", normalized(value)) if not unicodedata.combining(ch))


def private_reason(text: str | None) -> str | None:
    from cognitive_core.data.samples import SENSITIVE

    if type(text) is not str or not 0 < len(text.strip()) <= 2_048 or "\0" in text:
        return "invalid_instruction"
    if SENSITIVE.search(normalized(text)):
        return "sensitive_pattern"
    if _RESTRICTED.search(text) or _RISKY_TEXT.search(text):
        return "restricted_or_incompatible"
    return None


def validate_receipt(receipt: dict) -> None:
    expected = {
        "source_id": SOURCE_ID, "source_revision": ORIGINAL_REVISION, "revision": REVISION,
        "artifact": FILENAME, "sha256": SHA256, "bytes": SIZE, "declared_license": "Apache-2.0",
        "source_file": "default/train/0000.parquet", "original_split": "train",
        "max_rows": MAX_ROWS, "columns_allowed": [COLUMN], "purpose": "human_review_only",
        "training_approved": False,
    }
    if type(receipt) is not dict or any(type(receipt.get(k)) is not type(v) or receipt[k] != v for k, v in expected.items()):
        raise ValueError("mango_receipt_scope")
    approval = receipt.get("operator_approval_ref")
    if type(approval) is not str or not approval.strip() or len(approval) > 300:
        raise ValueError("mango_approval_reference")


def read_instructions(root: Path, receipt_name: str):
    from cognitive_core.data.formats import bounded_bytes, decode
    from cognitive_core.data.workspace import Workspace

    if Path(receipt_name).name != receipt_name or not receipt_name.endswith(".json"):
        raise ValueError("mango_receipt_name")
    workspace = Workspace.resolve(root)
    receipt_path = workspace.folder("manifests") / receipt_name
    if not receipt_path.is_file() or receipt_path.resolve() != receipt_path:
        raise ValueError("mango_receipt_required")
    approval_raw = bounded_bytes(receipt_path, 16_384)
    receipt = decode(approval_raw)
    validate_receipt(receipt)
    source = workspace.folder("raw") / FILENAME
    if not source.is_file() or source.resolve() != source:
        raise ValueError("mango_artifact_path")
    raw = bounded_bytes(source, SIZE)
    if len(raw) != SIZE or digest(raw) != SHA256:
        raise ValueError("mango_artifact_integrity")

    import pyarrow
    import pyarrow.parquet

    with pyarrow.parquet.ParquetFile(
        pyarrow.BufferReader(raw), arrow_extensions_enabled=False, pre_buffer=False,
        thrift_string_size_limit=2_000_000, thrift_container_size_limit=50_000,
        page_checksum_verification=True, schema_depth_limit=12,
    ) as artifact:
        if COLUMN not in artifact.schema_arrow.names or not pyarrow.types.is_string(artifact.schema_arrow.field(COLUMN).type):
            raise ValueError("mango_instruction_schema")
        available_rows = artifact.metadata.num_rows
        if not 0 < available_rows <= 20_000:
            raise ValueError("mango_unexpected_rows")
        batches = artifact.iter_batches(batch_size=20, columns=[COLUMN], use_threads=False)
        instructions = list(islice((item[COLUMN] for batch in batches for item in batch.to_pylist()), MAX_ROWS))
    return workspace, digest(approval_raw), available_rows, instructions


def trigrams(value: str) -> frozenset[str]:
    return frozenset(value[i:i + 3] for i in range(len(value) - 2)) if len(value) >= 12 else frozenset()


def near(a: frozenset[str], b: frozenset[str]) -> bool:
    return bool(a and b and len(a & b) >= .85 * len(a | b))


def qualification(text: str) -> str:
    return "possible" if _NEGATION.search(folded(text)) else "not_detected"


def tool_metadata(name: str) -> dict:
    spec = REGISTRY.specs[name]
    return {"parameters": list(spec.params), "risk": spec.risk, "confirmation": spec.requires_confirmation}


def _withheld_reason(text: str) -> str:
    categories = [key for key, regex in _RESTRICTED_FAMILY.items() if regex.search(text)]
    return categories[0] if len(categories) == 1 else "restricted_or_composite"


def _mentions(text: str) -> list[dict]:
    return [{"type": name, "text": match[0], "start": match.start(), "end": match.end(),
             "resolved_value": None} for name, pattern in _MENTIONS.items() for match in pattern.finditer(text)]


def review_rows(instructions: list[str], seeds: dict[str, str]):
    """Return private draft rows and public aggregate evidence for the frozen prefix."""
    if len(instructions) > MAX_ROWS:
        raise ValueError("mango_review_limit")
    imported, retained, excluded = {}, [], []
    verdicts, reasons, near_seed_rows, duplicate_kinds, related = (Counter() for _ in range(5))
    seed_norms = defaultdict(list)
    for record_id, text in seeds.items():
        seed_norms[normalized(text)].append(record_id)
    seed_grams = [(record_id, trigrams(normalized(text))) for record_id, text in seeds.items()]
    for index, text in enumerate(instructions, 1):
        row_id = f"mango-review-{index:03d}"
        guard = private_reason(text)
        reason = _PREFIX_REASON.get(index)
        if guard == "invalid_instruction":
            excluded.append({"row": row_id, "reason": guard})
            verdicts[guard] += 1
            continue
        norm = normalized(text)
        grams = trigrams(norm)
        prior = imported.get(norm)
        near_prior = next((key for value, key in imported.items() if key != prior and near(grams, trigrams(value))), None)
        if prior:
            duplicate_kinds["exact"] += 1
        elif near_prior:
            duplicate_kinds["near"] += 1
        else:
            imported[norm] = row_id
        seed_exact = seed_norms.get(norm, ())
        similar = [key for key, value in seed_grams if key not in seed_exact and near(grams, value)]
        if seed_exact:
            near_seed_rows["exact"] += 1
        elif similar:
            near_seed_rows["near"] += 1
        if prior or near_prior or seed_exact or similar or guard:
            duplicate_reason = ("exact_batch_duplicate" if prior else "near_batch_duplicate" if near_prior
                                else "exact_seed_match" if seed_exact else "near_seed_match" if similar else None)
            reason = duplicate_reason or reason or (_withheld_reason(text) if guard == "restricted_or_incompatible" else guard)
            verdict = "duplicate_hold" if duplicate_reason else "excluded_before_human_review"
            verdicts[verdict] += 1
            reasons[reason] += 1
            excluded.append({"row": row_id, "reason": reason, "duplicate_of": prior or near_prior})
            continue
        if reason is None:
            raise ValueError("mango_unreviewed_safe_prefix_row")
        neighbor = _RELATED.get(reason)
        verdict = "incompatible_contract" if neighbor else "outside_current_contracts"
        if neighbor:
            related[neighbor] += 1
        verdicts[verdict] += 1
        reasons[reason] += 1
        metadata = tool_metadata(neighbor) if neighbor else {"parameters": [], "risk": None, "confirmation": None}
        retained.append({
            "record_id": row_id, "source_record_id": f"default/train/0000.parquet#{index - 1}",
            "original_split": "train", "destination_split": "unassigned", "source_id": SOURCE_ID,
            "artifact_sha256": SHA256, "revision": REVISION, "license": "Apache-2.0",
            "locale": "es", "locale_evidence": "publisher_declared", "original_intent": None, "text": text,
            "text_sha256": digest(text.encode()), "proposed_canonical_intent": None, "nearest_contract": neighbor,
            "contract_risk": metadata["risk"], "contract_parameters": metadata["parameters"],
            "contract_requires_confirmation": metadata["confirmation"], "character_spans": _mentions(text),
            "missing_context": list(_MISSING_CONTEXT.get(index, ())),
            "negation_or_constraint": qualification(text), "semantic_group_candidate": row_id,
            "proposed_disposition": verdict, "reason": reason, "review_status": "pending_human_review",
            "action_authorized": False, "training_approved": False,
        })
    return retained, {
        "rows_reviewed": len(instructions), "review_sheet_rows": len(retained), "excluded_rows": excluded,
        "review_sheet_classifications": [
            {"row": row["record_id"], "reason": row["reason"], "verdict": row["proposed_disposition"],
             "nearest_contract": row["nearest_contract"], "mentions": len(row["character_spans"]),
             "missing_context": row["missing_context"],
             "negation_or_constraint": row["negation_or_constraint"]} for row in retained
        ],
        "verdict_counts": dict(verdicts), "reason_counts": dict(reasons), "batch_duplicate_counts": dict(duplicate_kinds),
        "seed_matches": dict(near_seed_rows), "seed_reference_rows": len(seeds), "nearest_contract_counts": dict(related),
        "review_sheet_rows_with_mentions": sum(bool(row["character_spans"]) for row in retained),
        "review_sheet_rows_with_constraints": sum(row["negation_or_constraint"] == "possible" for row in retained),
        "review_sheet_rows_with_missing_context": sum(bool(row["missing_context"]) for row in retained),
        "exact_contract_matches": 0, "rows_accepted_for_training": 0,
    }


def prepare_review(root: Path, receipt_name: str) -> tuple[dict, Path]:
    from cognitive_core.data.catalog import bundle_file
    from cognitive_core.data.workspace import json_bytes, write_new

    workspace, approval, total, instructions = read_instructions(root, receipt_name)
    seeds = {}
    for filename in ("fixture_intents.jsonl", "fixture_routing.jsonl", "fixture_unlabeled.jsonl"):
        for raw in bundle_file(filename).splitlines():
            item = json.loads(raw)
            seeds[item["record_id"]] = item.get("utterance", item.get("text"))
    rows, report = review_rows(instructions, seeds)
    name = f"mango-review-v3-{approval[:12]}"
    target = workspace.folder("review")
    stream = io.StringIO(newline="")
    fields = tuple(rows[0]) if rows else ("record_id",)
    writer = csv.DictWriter(stream, (*fields, "human_decision", "human_correction", "human_reason"), lineterminator="\n")
    writer.writeheader()
    for row in rows:
        frozen = {key: json.dumps(value, ensure_ascii=False) if isinstance(value, (list, dict)) else value
                  for key, value in row.items()}
        text = frozen.get("text")
        if text and text.lstrip().startswith(("=", "+", "-", "@")):
            frozen["text"] = "'" + text
        writer.writerow(frozen)
    sheet = stream.getvalue().encode("utf-8-sig")
    sheet_path = target / f"{name}.csv"
    write_new(sheet_path, sheet)
    result = report | {
        "source_id": SOURCE_ID, "revision": REVISION, "original_split": "train", "artifact_sha256": SHA256,
        "receipt_sha256": approval, "review_sheet_sha256": digest(sheet), "artifact_parquet_metadata_rows": total,
        "projection": [COLUMN], "selection": "first_100_in_published_train_order",
        "comparison": "NFKC/casefold/whitespace/exact and char trigrams with Jaccard >= .85",
        "no_command_column_projected": True, "source_rows_approved_by_human": 0,
    }
    write_new(target / f"{name}-summary.json", json_bytes(result))
    return result, sheet_path
