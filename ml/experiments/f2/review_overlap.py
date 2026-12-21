"""Conservative duplicate checks between current review pools and the kept OOS draft."""

from __future__ import annotations

import re
from pathlib import Path

from .consolidate_review import _DRAFTS, _key, _load
from .human_review import QUEUES, _directory, pool
from .mango_review import near, trigrams


_STOP = frozenset("a al de del el en la las lo los me mi no nos o para por que se sin su te un una y".split())
_ALIASES = {
    "abre": "abrir", "abreme": "abrir", "abrir": "abrir", "inicia": "abrir",
    "lista": "listar", "enumera": "listar", "enumere": "listar",
    "lee": "leer", "leeme": "leer", "leer": "leer",
    "volumen": "volumen", "sonido": "volumen",
    "muestra": "mostrar", "muestrame": "mostrar", "ensena": "mostrar", "ensename": "mostrar",
    "ventanas": "ventana", "archivos": "archivo", "directorios": "directorio", "carpetas": "directorio",
}
# Opposite polarity or a different numerical target is a useful contrast, not an
# exact duplicate. A shared context/family is still reported for human grouping.
_CONTRAST = re.compile(r"\b(?:no|nunca|sin)\b|\d+")


def _features(text):
    clean = _key(text)
    tokens = frozenset(_ALIASES.get(token, token) for token in clean.split() if token not in _STOP)
    return clean, trigrams(clean), tokens, tuple(_CONTRAST.findall(clean))


def overlaps(candidate_rows: list[dict], held_rows: list[dict]):
    references = [(row, _features(row["text"])) for row in held_rows]
    matches = []
    for candidate in candidate_rows:
        key, grams, tokens, contrast = _features(candidate["text"])
        for held, (other, other_grams, other_tokens, other_contrast) in references:
            family = candidate.get("family")
            if family and family == held.get("family"):
                reason = "annotated_family"
            elif key == other:
                reason = "exact"
            elif near(grams, other_grams):
                reason = "near_text"
            elif (len(tokens) >= 3 and len(other_tokens) >= 3 and contrast == other_contrast
                  and len(tokens & other_tokens) >= .8 * len(tokens | other_tokens)):
                reason = "paraphrase_candidate"
            else:
                continue
            matches.append({"candidate_id": candidate["id"], "evaluation_id": held["id"], "reason": reason})
    return matches


def audit_drafts(root: Path) -> dict:
    review, _ = _directory(root)
    candidates = [
        {"id": row["id"], "text": row["original"], "family": row["familia"]}
        for queue in QUEUES for row in pool(review, queue)
    ]
    if len(candidates) != len({row["id"] for row in candidates}):
        raise ValueError("review_overlap_duplicate_candidate_id")
    draft = _load(review, _DRAFTS, "evaluation_draft")
    held = [
        {"id": row["record_id"], "text": row["text"]}
        for row in draft
        if row["split"] == "unassigned" and row["intended_role"] == "evaluation_only_draft"
        and row["training_allowed"] is False and row["human_approved"] is False
    ]
    if len(held) != 76 or set(row["id"] for row in candidates) & set(row["id"] for row in held):
        raise ValueError("review_overlap_evaluation_scope")
    return {"review_candidates": len(candidates), "evaluation_drafts": len(held),
            "candidate_links": overlaps(candidates, held),
            "method": "exact, char trigram Jaccard >= .85, conservative lexical alias overlap >= .80, shared reviewed family",
            "evaluation_sha256": _DRAFTS["evaluation_draft"][1],
            "independent_human_holdout_frozen": False, "verified_real_partitions": 0,
            "training_performed": False}
