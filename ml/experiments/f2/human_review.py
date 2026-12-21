"""Offline CSV review, with evidence tied to the original snapshot and row."""

from __future__ import annotations

from collections import Counter, defaultdict
import csv
from datetime import datetime, timezone
import io
import json
from pathlib import Path

from nucleo.platform_tools.registry import REGISTRY

from .consolidate_review import _load
from .contracts import MODES, POLARITIES, identifier
from .mango_review import digest
from .oos_review import _csv_bytes, _safe_cell
from .semantic_contract import DOMAINS, validate_entities


PAGE_SIZE = 15
_ACTIONS = frozenset({"aprobar", "corregir", "rechazar", "aplazar"})
_SOURCES = {
    "massive": ("massive-prioridad-v1.csv", "9063b26d8aed17d7820261a89fc6f4d5fe3ebfca9fc0694572028f5aa4a78bb2", 5),
    "retrospectiva": ("retrospectiva-consolidada-v1.csv", "476e6f6649a7e3ff09e62c757853a1cf4b7ccd4d5655f3a26f1046c78c3c2411", 10),
    "relativas": ("massive-relativas-semantica-v1.csv", "ac531108c027aedc2a635aaa38127053f3b3c7c97796b6ecaa32212f001c4b05", 26),
    "propios": ("propios-consolidados-v2.csv", "962440ae0fc2fbfaaa07ceaf9ba0fb62dffa43de97a21063045c895a29c0f8b8", 445),
}
QUEUES = ("massive", "retrospectiva", "relativas", "aclaraciones", "semillas", "borradores", "ensenanzas")
_EDIT = ("decision", "motivo", "correccion_json")


def _path(folder: Path, name: str):
    path = folder / name
    if path.resolve() != path:
        raise ValueError("human_review_path_is_link")
    return path


def _directory(root: Path):
    from cognitive_core.data.workspace import Workspace

    review = Workspace.resolve(root).folder("review")
    return review, _path(review, "human-decisions-v1")


def _row(source: dict, *, queue: str, archive: str) -> dict:
    external = queue in {"massive", "retrospectiva", "relativas"}
    original = source["text"]
    source_hash = source.get("text_sha256")
    if source_hash and digest(original.encode()) != source_hash:
        if not original.startswith("'") or digest(original[1:].encode()) != source_hash:
            raise ValueError("human_review_source_text_hash")
        original = original[1:]
    lineage = source.get("source", "")
    provenance = "corpus_externo" if external else ("semilla_sintetica" if lineage == "seed" else "borrador_sintetico")
    if source["review_status"] != "pending_human_review" or source["training_approved"] != "False":
        raise ValueError("human_review_source_not_pending")
    return {
        "id": source["record_id"], "original": original,
        "intencion_propuesta": (source.get("semantic_intent") if external else source.get("reference_f1") or source.get("proposed_label")) or "",
        "entidades": source.get("entities") or source.get("prior_draft_spans") or "[]",
        "procedencia": provenance, "fuente": source.get("source_id") or lineage,
        "revision_fuente": source.get("source_revision") or archive,
        "id_original": source.get("source_record_id") or source["record_id"],
        "licencia_fuente": source.get("license") or "revision_local_sin_licencia_confirmada",
        "contrato_f1": source.get("f1_contract_reference") or source.get("reference_f1") or "",
        "faltantes": source.get("missing_parameters") or "sin_anotar",
        "familia": source.get("semantic_family_candidate") or source.get("family") or "",
        "motivo_previo": source.get("reason") or source.get("review_flags") or "sin_dictamen",
        "modo": source.get("mode") or "", "polaridad": source.get("polarity") or source.get("polarity_proposed") or "",
        "contexto": "", "ajuste_f1": source.get("contract_fit") or source.get("prior_draft_disposition") or "sin_evaluar",
        "alcance": "solo_semantica_sin_capacidad_relativa" if queue == "relativas" else "revision_semantica",
        "particion_original": source.get("original_split") or "unassigned",
    }


def _teaching_rows(review: Path):
    from cognitive_core.data.formats import bounded_bytes, decode
    from .semantic_contract import validate_annotation

    path = _path(review, "teachings-v1")
    if not path.exists():
        return []
    rows = []
    for file in sorted(path.glob("*.json")):
        entry = decode(bounded_bytes(_path(path, file.name), 65_536))
        if (type(entry) is not dict or entry.get("kind") != "operator_teaching_review"
                or entry.get("record_id") != file.stem or entry.get("destination_split") != "unassigned"
                or entry.get("consent") != {"scope": "private_local_review", "version": 1}):
            raise ValueError("human_review_teaching_scope")
        text = entry["original_text"]
        semantic = entry["semantics"]
        validate_annotation(semantic, text)
        if digest(text.encode()) != entry["original_text_sha256"]:
            raise ValueError("human_review_teaching_digest")
        rows.append({
            "id": entry["record_id"], "original": text,
            "intencion_propuesta": semantic["semantic_intent"] or "",
            "entidades": json.dumps(semantic["entities"], ensure_ascii=False),
            "procedencia": "ensenanza_humana_declarada", "fuente": "teach-local",
            "revision_fuente": entry["provenance"]["recorded_at_utc"],
            "id_original": entry["correction_of"] or entry["record_id"],
            "licencia_fuente": "consentimiento_de_revision_privada",
            "contrato_f1": semantic["f1_contract_reference"] or "",
            "faltantes": json.dumps(semantic["missing_parameters"], ensure_ascii=False),
            "familia": semantic["semantic_family_candidate"],
            "motivo_previo": entry.get("correction_note") or "alta_explicita_local",
            "modo": semantic["mode"], "polaridad": semantic["polarity"], "contexto": entry["context"]["summary"],
            "ajuste_f1": semantic["contract_fit"], "alcance": "revision_semantica", "particion_original": "unassigned",
        })
    return sorted(rows, key=lambda row: (row["revision_fuente"], row["id"]))


def pool(review: Path, queue: str) -> list[dict]:
    if queue == "ensenanzas":
        return _teaching_rows(review)
    if queue not in QUEUES:
        raise ValueError("human_review_unknown_queue")
    group = queue if queue in _SOURCES else "propios"
    rows = _load(review, _SOURCES, group, sheet=True)
    if group == "propios":
        flags = {"legacy_intent_without_F1_reference"}
        def clarification(row):
            return row["source"] == "positive_draft" and bool(set(json.loads(row["review_flags"])) - flags)
        if queue == "aclaraciones":
            rows = [row for row in rows if clarification(row)]
            if len(rows) != 13:
                raise ValueError("human_review_clarification_count")
        elif queue == "semillas":
            rows = [row for row in rows if row["source"] == "seed"]
        else:
            rows = [row for row in rows if row["source"] == "positive_draft" and not clarification(row)]
    return [_row(row, queue=queue, archive=_SOURCES[group][1]) for row in rows]


def _batch_rows(review: Path, queue: str, page: int):
    if type(page) is not int or page < 1:
        raise ValueError("human_review_page")
    source = pool(review, queue)
    offset = (page - 1) * PAGE_SIZE
    picked = source[offset:offset + PAGE_SIZE]
    if not picked:
        raise ValueError("human_review_empty_page")
    return picked, len(source)


def _table(rows):
    from cognitive_core.data.workspace import json_bytes

    items = []
    for row in rows:
        evidence = {name: _safe_cell(value) for name, value in row.items()}
        items.append(evidence | {"sha256_fila": digest(json_bytes(row))} | dict.fromkeys(_EDIT, ""))
    return items


def prepare(root: Path, queue: str, page: int) -> dict:
    from cognitive_core.data.workspace import write_new

    review, directory = _directory(root)
    rows, total = _batch_rows(review, queue, page)
    table = _table(rows)
    raw = _csv_bytes(tuple(table[0]), table)
    name = f"{queue}-{page:02d}-{digest(raw)[:10]}.csv"
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    write_new(_path(directory, name), raw)
    return {"worksheet": name, "path": str(directory / name), "sha256": digest(raw),
            "rows": len(rows), "queue_rows": total, "pages": (total + PAGE_SIZE - 1) // PAGE_SIZE}


def _correction(value: str, original: dict) -> dict:
    from cognitive_core.data.formats import decode

    change = decode(value.encode("utf-8"))
    allowed = {"intencion", "entidades", "faltantes", "familia", "modo", "polaridad", "dominio", "motivo_clasificacion"}
    if type(change) is not dict or not change or not change.keys() <= allowed:
        raise ValueError("human_review_correction_fields")
    for key in ("intencion", "familia"):
        if key in change and not identifier(change[key]):
            raise ValueError("human_review_correction_identity")
    if "entidades" in change:
        validate_entities(change["entidades"], original["original"])
        for entity in change["entidades"]:
            if type(entity.get("normalized")) is str:
                _note(entity["normalized"], max_chars=256)
    if "faltantes" in change:
        spec = REGISTRY.specs.get(original["contrato_f1"])
        value = change["faltantes"]
        if type(value) is not list or len(value) > 16 or any(
            not identifier(name) or not spec or name not in spec.params for name in value
        ) or len(set(value)) != len(value):
            raise ValueError("human_review_correction_parameters")
    for key, options in (("modo", MODES), ("polaridad", POLARITIES), ("dominio", DOMAINS)):
        if key in change and (not isinstance(change[key], str) or change[key] not in options):
            raise ValueError("human_review_correction_classification")
    if "motivo_clasificacion" in change:
        _note(change["motivo_clasificacion"])
    return change


def _note(note: str, max_chars: int = 500) -> str:
    from cognitive_core.data.samples import SENSITIVE

    if not isinstance(note, str) or not 0 < len(note.strip()) <= max_chars or SENSITIVE.search(note):
        raise ValueError("human_review_note_required")
    return note.strip()


def validate_decisions(rows: list[dict], raw: bytes) -> list[dict]:
    expected = _table(rows)
    index = {entry["id"]: entry for entry in expected}
    by_id = {entry["id"]: entry for entry in rows}
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""))
    if tuple(reader.fieldnames or ()) != tuple(expected[0]):
        raise ValueError("human_review_csv_fields")
    decisions, seen = [], set()
    for edited in reader:
        key = edited.get("id")
        original = index.get(key)
        if key in seen or not original or set(edited) != original.keys() or any(
            edited[name] != value for name, value in original.items() if name not in _EDIT
        ) or any(edited[name] is None for name in _EDIT):
            raise ValueError("human_review_frozen_fields_changed")
        seen.add(key)
        action = edited["decision"].strip().lower()
        if not action and not edited["motivo"].strip() and not edited["correccion_json"].strip():
            continue
        if action not in _ACTIONS:
            raise ValueError("human_review_invalid_decision")
        reason = _note(edited["motivo"])
        correction = edited["correccion_json"].strip()
        if (action == "corregir" and not correction or correction and action not in {"corregir", "aprobar"}
                or len(correction) > 12_000):
            raise ValueError("human_review_correction_required")
        row = by_id[key]
        change = _correction(correction, row) if correction else None
        decisions.append({
            "record_id": key, "row_sha256": original["sha256_fila"], "text_sha256": digest(row["original"].encode()),
            "decision": action, "reason": reason, "correction": change, "provenance": row["procedencia"],
            "source": row["fuente"], "source_revision": row["revision_fuente"], "source_record_id": row["id_original"],
            "contract_reference": row["contrato_f1"], "scope": row["alcance"],
            "training_authorized": False, "action_authorized": False,
        })
    if seen != index.keys() or not decisions:
        raise ValueError("human_review_sheet_incomplete_or_no_decisions")
    return decisions


def record(root: Path, queue: str, page: int, filename: str, *, reviewer: str, reference: str, attests: bool):
    from cognitive_core.data.formats import bounded_bytes
    from cognitive_core.data.workspace import json_bytes, write_new

    if attests is not True or not identifier(reviewer) or not identifier(reference):
        raise ValueError("human_review_attestation_required")
    if Path(filename).name != filename or not filename.endswith(".csv"):
        raise ValueError("human_review_local_csv_required")
    review, directory = _directory(root)
    rows, _ = _batch_rows(review, queue, page)
    table = _table(rows)
    snapshot = _csv_bytes(tuple(table[0]), table)
    raw = bounded_bytes(_path(directory, filename), 256_000)
    decisions = validate_decisions(rows, raw)
    ledger = {
        "schema_version": 1, "reviewer": reviewer, "attestation": "operator_declares_human_review",
        "review_reference": reference, "submitted_at_utc": datetime.now(timezone.utc).isoformat(),
        "queue": queue, "page": page, "original_sheet_sha256": digest(snapshot), "decision_sheet_sha256": digest(raw),
        "decisions": decisions,
    }
    # Stable reference protects the receipt from replay and accidental overwrite.
    folder = _path(directory, "receipts")
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    name = f"{digest(reference.encode())}.json"
    ledger["payload_sha256"] = digest(json_bytes(ledger))
    encoded = json_bytes(ledger)
    write_new(_path(folder, name), encoded)
    return {"receipt": name, "receipt_sha256": digest(encoded), "decisions": dict(Counter(d["decision"] for d in decisions)),
            "training_authorized": False}


def status(root: Path) -> dict:
    from cognitive_core.data.formats import bounded_bytes, decode
    from cognitive_core.data.workspace import json_bytes

    review, directory = _directory(root)
    folder = _path(directory, "receipts")
    events = defaultdict(list)
    receipts = sorted(folder.glob("*.json")) if folder.exists() else []
    for item in receipts:
        raw = bounded_bytes(_path(folder, item.name), 256_000)
        receipt = decode(raw)
        expected = receipt.pop("payload_sha256", None)
        if expected != digest(json_bytes(receipt)) or item.stem != digest(receipt["review_reference"].encode()):
            raise ValueError("human_review_receipt_digest")
        for row in receipt["decisions"]:
            events[row["record_id"]].append((receipt["submitted_at_utc"], item.name, row))
    latest = [max(history, key=lambda event: event[:2])[2] for history in events.values()]
    approved = [row for row in latest if row["decision"] == "aprobar"]
    return {
        "receipts": len(receipts), "records_with_decision": len(latest),
        "decisions": dict(Counter(row["decision"] for row in latest)),
        "semantic_approvals_by_provenance": dict(Counter(row["provenance"] for row in approved)),
        "semantic_approvals_by_contract": dict(Counter(row["contract_reference"] for row in approved if row["contract_reference"])),
        "operator_teaching_events": len(_teaching_rows(review)), "training_eligible": 0,
    }



def guided_review(root, queue, page, *, reviewer, reference, ask=input, show=print):
    """Prompt one explicit decision at a time, then record the attested batch."""
    from cognitive_core.data.workspace import write_new

    if not identifier(reviewer) or not identifier(reference):
        raise ValueError("human_review_attestation_required")
    review, directory = _directory(root)
    rows, _ = _batch_rows(review, queue, page)
    table = _table(rows)
    for record, edit in zip(rows, table, strict=True):
        show(f"\n{record['id']}\n{record['original']}")
        for field in (
            "intencion_propuesta", "entidades", "procedencia", "fuente", "revision_fuente", "licencia_fuente",
            "contrato_f1", "faltantes", "familia", "motivo_previo", "modo", "polaridad", "contexto", "ajuste_f1",
        ):
            show(f"{field}  {record[field] or 'sin anotar'}")
        decision = ask("aprobar / corregir / rechazar / aplazar / finalizar (Enter omite esta fila) ").strip().lower()
        if decision == "finalizar":
            break
        if not decision:
            continue
        if decision not in _ACTIONS:
            raise ValueError("human_review_invalid_decision")
        edit["decision"] = decision
        edit["motivo"] = _note(ask("Motivo de la decisión "))
        if decision in {"aprobar", "corregir"}:
            edit["correccion_json"] = ask("Corrección JSON (Enter conserva propuesta) ").strip()
    if not any(row["decision"] for row in table):
        return {"recorded": False}
    raw = _csv_bytes(tuple(table[0]), table)
    validate_decisions(rows, raw)
    if ask("Escribe REGISTRAR para atestiguar tus decisiones y guardarlas localmente ").strip() != "REGISTRAR":
        return {"recorded": False}
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    name = f"decisiones-{digest(raw)[:16]}.csv"
    write_new(_path(directory, name), raw)
    return record(root, queue, page, name, reviewer=reviewer, reference=reference, attests=True) | {
        "recorded": True, "decision_sheet": name,
    }
