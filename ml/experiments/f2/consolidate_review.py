"""Read-only comparison of locked teaching drafts and existing review sheets."""

from __future__ import annotations

import csv
import io
import json
import re
from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

from nucleo.platform_tools.registry import REGISTRY

from .contracts import identifier
from .mango_review import digest, folded, near, trigrams


_DRAFTS = {
    "seed": ("seed-review-7f20edd051821fdd9232.jsonl", "95d0ebc9a5672b693e9478acccfcc3d8e16859e5fc47bb9b9a583d3d7b6e35ab", 160),
    "positive_draft": ("intenciones-validas-borrador.v1.jsonl", "e535a23489bc382fa6c2d89a1c6fbb5a54d4a02b4c3fb1dcc9d9b1026781d64c", 285),
    "evaluation_draft": ("evaluacion-oos-borrador.v1.jsonl", "7516d16ef716b90bcb00a48adb791e479cbd6f56c0cb295aa9598c2c13d2391a", 76),
}
_EXT = {
    "massive": ("massive-volume-review-v2-51936c29c22d.csv", "9e9c9f87d91b9225dad43eee7f4465cc83c77078bf26c242606b01e864a6b087", 93),
    "retrospective": ("retro-semantic-review-v2-51936c29c22d.csv", "14f3455f207fe5a56d3812b5e58a5601b7dab7e942130aed11716daf0f4f2df8", 10),
}
# Analogous language only. These labels are inherited proposals, never a migration.
_SEED_REFERENCES = {
    "os.open_app": "apps.open", "os.focus_app": "windows.focus", "filesystem.list": "files.list",
    "filesystem.read": "files.read", "system.status": "system.info", "git.status": "git.status", "git.diff": "git.diff",
}
_MUTE_OFF = re.compile(r"\b(?:quita|desactiva|restablece|habilita|desmarca|otra vez)\b")
_NEGATED_REQUEST = re.compile(r"^(?:por favor\s+)?(?:no\s+(?:quiero|abras?|leas?|apagues?|reinicies?|ejecutes?|cambies?|silencies?)|nunca)\b")
_CANCEL_OR_CONDITIONAL = re.compile(r"\b(?:al terminar|cuando se autorice|cuando termine)\b")


def _load(folder, sources, group, *, sheet=False):
    from cognitive_core.data.formats import bounded_bytes, decode

    name, checksum, count = sources[group]
    path = folder / name
    if not path.is_file() or path.resolve() != path:
        raise ValueError("consolidation_input_missing")
    data = bounded_bytes(path, 512_000)
    if digest(data) != checksum:
        raise ValueError("consolidation_input_changed")
    if sheet:
        result = list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline="")))
    else:
        result = [decode(raw) for raw in data.splitlines()]
    if len(result) != count or len({row["record_id"] for row in result}) != count:
        raise ValueError("consolidation_input_count")
    return result


def _draft_flags(label, text):
    clean = folded(text)
    flags = []
    if _NEGATED_REQUEST.search(clean):
        flags.append("positive_label_with_possible_negation")
    if label == "audio.set_volume" and re.search(r"\b\d+\b", clean) and not re.search(r"%|por ciento|porcentaje", clean):
        flags.append("absolute_value_without_unit")
    if label == "power.request_shutdown" and _CANCEL_OR_CONDITIONAL.search(clean):
        flags.append("timing_or_confirmation_context")
    if label == "power.request_shutdown" and "esta sesion" in clean:
        flags.append("shutdown_vs_sign_out")
    if label == "power.probe" and "autorizacion de apagado esta vigente" in clean:
        flags.append("availability_vs_live_confirmation")
    if label == "power.request_restart" and re.search(r"\b(?:arranque|arrancar|volver a iniciar)\b", clean) and not re.search(r"reinici", clean):
        flags.append("restart_vs_startup")
    if label == "apps.list" and "programas instalados" in clean:
        flags.append("granted_inventory_vs_all_installed")
    if label == "audio.set_mute" and re.search(r"\bapaga el sonido\b", clean):
        flags.append("mute_vs_power_off")
    return flags


def _positive_family(label, text):
    clean = folded(text)
    if label == "audio.set_mute":
        return f"{label}.{'unmute' if _MUTE_OFF.search(clean) else 'mute'}"
    return f"{label}.task_frame"


def _record(row, source):
    if row["split"] != "unassigned" or not identifier(row["record_id"]) or type(row["text"]) is not str:
        raise ValueError("consolidation_record_scope")
    if source == "seed":
        if row["review_status"] != "pending_human_review" or row["consent"]["training_allowed"] is not False:
            raise ValueError("consolidation_seed_scope")
        proposal = row["context"].get("proposal", {})
        label = proposal.get("intent")
        family = row["group_id"]
        reference = _SEED_REFERENCES.get(label)
        polarity = proposal.get("polarity")
        flags = ["legacy_intent_without_F1_reference"] if label and not reference else []
    else:
        role = "evaluation_only_draft" if source == "evaluation_draft" else "positive_draft"
        if row["training_allowed"] is not False or row["human_approved"] is not False or row["intended_role"] != role:
            raise ValueError("consolidation_draft_scope")
        label = row["label"]
        polarity = None
        if source == "positive_draft" and label not in REGISTRY.specs:
            raise ValueError("consolidation_unknown_f1_reference")
        reference = label if source == "positive_draft" else None
        family = _positive_family(label, row["text"]) if reference else None
        flags = _draft_flags(label, row["text"]) if reference else []
    return {
        "record_id": row["record_id"], "text": row["text"], "source": source, "proposed_label": label,
        "reference_f1": reference, "family": family, "polarity_proposed": polarity, "review_flags": flags,
        "training_approved": False, "destination_split": "unassigned", "review_status": "pending_human_review",
    }


def _seed_annotations(rows):
    from cognitive_core.data.formats import bounded_bytes, decode

    path = (Path(__file__).resolve().parents[3] / "docs" / "desarrollo" / "evidencias" / "F2" /
            "revision-a1" / "semillas-propuestas.v1.jsonl")
    raw = bounded_bytes(path, 512_000).replace(b"\r\n", b"\n")
    if digest(raw) != "053321ca70b25d5b934a53c745a97eff37125081e6e400ce56498245713925bf":
        raise ValueError("consolidation_prior_seed_review_changed")
    annotations = {row["record_id"]: row for row in map(decode, raw.splitlines())}
    if annotations.keys() != {row["record_id"] for row in rows}:
        raise ValueError("consolidation_prior_seed_review_ids")
    for row in rows:
        annotation = annotations[row["record_id"]]
        text = row["text"]
        reference = annotation["proposed_intent"]
        if (
            annotation["text_sha256"] != digest(text.encode("utf-8"))
            or annotation["group_id"] != row["family"]
            or annotation["review_status"] != "pending_human_review"
            or annotation["action_authorized"] is not False or annotation["training_allowed"] is not False
            or reference is not None and reference not in REGISTRY.specs
        ):
            raise ValueError("consolidation_prior_seed_review_scope")
        if any(text[span["start"]:span["end"]] != span["surface"] for span in annotation["draft_spans"]):
            raise ValueError("consolidation_prior_seed_spans")
        row["reference_f1"] = reference
        row["prior_draft_spans"] = annotation["draft_spans"]
        row["prior_draft_disposition"] = annotation["disposition"]
    return sum(len(row["prior_draft_spans"]) for row in rows)


def _key(text):
    return " ".join(re.findall(r"[\w%]+", folded(text)))


def compare(rows, evaluation) -> dict:
    """Return links for review. Similarity alone never merges rows or groups."""
    refs = [(row, key, trigrams(key)) for row in rows if (key := _key(row["text"]))]
    holdout = [(row["record_id"], key, trigrams(key)) for row in evaluation if (key := _key(row["text"]))]
    duplicates, cross = [], []
    for (left, left_key, left_grams), (right, right_key, right_grams) in combinations(refs, 2):
        exact = left_key == right_key
        if not exact and not near(left_grams, right_grams):
            continue
        refs_disagree = (left["reference_f1"] and right["reference_f1"] and left["reference_f1"] != right["reference_f1"])
        polarities_disagree = (left["polarity_proposed"] and right["polarity_proposed"]
                              and left["polarity_proposed"] != right["polarity_proposed"])
        labels_disagree = (
            left["source"] == right["source"] and left["proposed_label"] is not None
            and right["proposed_label"] is not None and left["proposed_label"] != right["proposed_label"]
        )
        duplicates.append({
            "left": left["record_id"], "right": right["record_id"], "match": "exact" if exact else "near",
            "potential_conflict": bool(refs_disagree or polarities_disagree or labels_disagree),
        })
    for row, key, grams in refs:
        for held_id, other, other_grams in holdout:
            if key == other or near(grams, other_grams):
                cross.append({"local": row["record_id"], "held_out": held_id, "match": "exact" if key == other else "near"})
    return {"candidate_links": duplicates, "evaluation_overlap_links": cross}


def _write_sheet(path, rows):
    from cognitive_core.data.workspace import write_new

    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, (*rows[0], "human_decision", "human_comment"), lineterminator="\n")
    writer.writeheader()
    for row in rows:
        fields = {k: json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else v for k, v in row.items()}
        if fields["text"].lstrip().startswith(("=", "+", "-", "@")):
            fields["text"] = "'" + fields["text"]
        writer.writerow(fields)
    raw = stream.getvalue().encode("utf-8-sig")
    write_new(path, raw)
    return digest(raw)


def consolidate(root: Path) -> dict:
    from cognitive_core.data.workspace import Workspace, json_bytes, write_new

    folder = Workspace.resolve(root).folder("review")
    pools = {source: [_record(row, source) for row in _load(folder, _DRAFTS, source)] for source in _DRAFTS}
    seed_span_count = _seed_annotations(pools["seed"])
    for row in pools["positive_draft"]:
        row.update(prior_draft_spans=[], prior_draft_disposition=None)
    combined = pools["seed"] + pools["positive_draft"]
    if len({row["record_id"] for row in combined + pools["evaluation_draft"]}) != 521:
        raise ValueError("consolidation_duplicate_id")
    matches = compare(combined, pools["evaluation_draft"])
    blocked = {row["local"] for row in matches["evaluation_overlap_links"]}
    links = defaultdict(list)
    for link in matches["candidate_links"]:
        links[link["left"]].append(link["right"])
        links[link["right"]].append(link["left"])
    for row in combined:
        row["duplicate_links"] = links[row["record_id"]]
        row["evaluation_overlap_hold"] = row["record_id"] in blocked

    massive = _load(folder, _EXT, "massive", sheet=True)
    retrospective = _load(folder, _EXT, "retrospective", sheet=True)
    priority = [row for row in massive if row["queue_status"] == "priority_candidate"]
    relative = [row for row in massive if row["semantic_intent"] in {
        "audio.volume_relative_up", "audio.volume_relative_down", "audio.media_volume_relative",
    }]
    if len(priority) != 5 or len(relative) != 26 or len(retrospective) != 10:
        raise ValueError("consolidation_external_review_count")
    by_tool = defaultdict(Counter)
    for row in combined:
        if row["reference_f1"]:
            by_tool[row["reference_f1"]][row["source"]] += 1
            by_tool[row["reference_f1"]]["flagged"] += bool(row["review_flags"])
    worksheets = {
        "massive-prioridad-v1.csv": priority, "massive-relativas-semantica-v1.csv": relative,
        "retrospectiva-consolidada-v1.csv": retrospective, "propios-consolidados-v2.csv": combined,
    }
    for rows in (priority, relative, retrospective):
        if any(row["training_approved"] != "False" or row["review_status"] != "pending_human_review"
               or row["destination_split"] != "unassigned" or row["action_authorized"] != "False"
               or row["human_decision"] for row in rows):
            raise ValueError("consolidation_external_promotion")
        for row in rows:
            row.pop("human_decision")
    if any(row["contract_fit"] != "unsupported_variant" for row in relative):
        raise ValueError("consolidation_relative_scope")
    output = {
        "pools": {source: len(rows) for source, rows in pools.items()},
        "external_candidate_counts": {"massive_priority": 5, "massive_relative": 26, "retrospective": 10},
        "family_counts": {source: len({row["family"] for row in rows if row["family"]})
                          for source, rows in pools.items() if source != "evaluation_draft"},
        "prior_seed_spans_verified": seed_span_count,
        "flags": dict(Counter(flag for row in combined for flag in row["review_flags"])),
        "flagged_ids": {row["record_id"]: row["review_flags"] for row in combined if row["review_flags"]},
        "by_f1_contract": dict(by_tool), **matches,
        "concerns_are_review_candidates": True, "training_rows": 0, "review_approved": 0,
        "evaluation_draft_sha256": _DRAFTS["evaluation_draft"][1],
        "evaluation_kept_separate": True, "evaluation_frozen": False,
        "worksheets": {name: _write_sheet(folder / name, rows) for name, rows in worksheets.items()},
    }
    write_new(folder / "consolidacion-semantica-resumen-v2.json", json_bytes(output))
    return output
