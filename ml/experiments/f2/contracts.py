"""Language predictions and simulated planning messages."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Mapping

from nucleo.platform_tools.registry import REGISTRY

SCHEMA_VERSION = 1
TOOL_IDS = frozenset(REGISTRY.specs)
OOS = "out_of_scope"
MODES = frozenset({"request", "query", "confirm", "cancel", "clarify", "correction", "conversation", "unknown"})
POLARITIES = frozenset({"positive", "negative", "mixed", "ambiguous"})
MAX_TEXT = 2_048
_ID = re.compile(r"[A-Za-z0-9_.-]{1,96}\Z")
_HASH = re.compile(r"[0-9a-f]{64}\Z")


def identifier(value: object) -> bool:
    return type(value) is str and _ID.fullmatch(value) is not None


def probability(value: object) -> bool:
    return type(value) in {int, float} and 0 <= value <= 1 and math.isfinite(value)


@dataclass(frozen=True)
class Slot:
    name: str
    start: int
    end: int
    value: str | int | bool
    source: str

    def check(self, text: str) -> None:
        if not identifier(self.name) or self.source not in {"rule", "model", "human", "fixture"}:
            raise ValueError("invalid_slot_identity")
        if type(self.start) is not int or type(self.end) is not int or not 0 <= self.start < self.end <= len(text):
            raise ValueError("invalid_slot_span")
        if type(self.value) not in {str, int, bool}:
            raise ValueError("invalid_slot_value")
        if type(self.value) is str and (not self.value.strip() or len(self.value) > 512 or not self.value.isprintable()):
            raise ValueError("invalid_slot_value")


@dataclass(frozen=True)
class Candidate:
    model_id: str
    model_version: str
    tokenizer_version: str
    encoder_version: str | None
    top_k: tuple[tuple[str, float], ...]
    selected_intent: str | None
    slots: tuple[Slot, ...]
    polarity: str
    dialog_mode: str
    confidence_source: str
    calibration_version: str | None = None
    abstention_reason: str | None = None

    @classmethod
    def from_mapping(cls, data: dict, text: str) -> Candidate:
        if type(data) is not dict:
            raise ValueError("invalid_candidate")
        payload = dict(data)
        try:
            raw_ranks = payload["top_k"]
            raw_slots = payload["slots"]
            if not isinstance(raw_ranks, (tuple, list)) or not isinstance(raw_slots, (tuple, list)):
                raise TypeError
            if len(raw_ranks) > 5 or len(raw_slots) > 24:
                raise TypeError
            payload["top_k"] = tuple(tuple(row) for row in raw_ranks if isinstance(row, (tuple, list)))
            if len(payload["top_k"]) != len(raw_ranks):
                raise TypeError
            payload["slots"] = tuple(Slot(**row) for row in raw_slots)
            candidate = cls(**payload)
            candidate.check(text)
        except (KeyError, TypeError) as error:
            raise ValueError("invalid_candidate_fields") from error
        return candidate

    def check(self, text: str) -> None:
        if any(not identifier(value) for value in (self.model_id, self.model_version, self.tokenizer_version)):
            raise ValueError("invalid_model_version")
        if self.encoder_version is not None and not identifier(self.encoder_version):
            raise ValueError("invalid_encoder_version")
        if self.confidence_source not in {"rules_unscored", "uncalibrated", "calibrated"} or (
            self.confidence_source == "calibrated" and not identifier(self.calibration_version)
            or self.confidence_source != "calibrated" and self.calibration_version is not None
        ):
            raise ValueError("invalid_confidence_source")
        if self.polarity not in POLARITIES or self.dialog_mode not in MODES:
            raise ValueError("invalid_dialog_labels")
        if len(self.top_k) > 5 or self.confidence_source == "rules_unscored" and self.top_k:
            raise ValueError("invalid_rank")
        labels, previous = set(), 1
        for name, score in self.top_k:
            if name not in TOOL_IDS | {OOS} or name in labels or not probability(score) or score > previous:
                raise ValueError("invalid_rank")
            labels.add(name)
            previous = score
        if self.selected_intent is not None and (
            self.selected_intent not in TOOL_IDS
            or self.confidence_source != "rules_unscored" and self.selected_intent not in labels
            or self.abstention_reason is not None
        ):
            raise ValueError("invalid_selected_intent")
        if self.selected_intent is None and not identifier(self.abstention_reason):
            raise ValueError("missing_abstention_reason")
        if len(self.slots) > 24 or len({slot.name for slot in self.slots}) != len(self.slots):
            raise ValueError("invalid_slot_candidates")
        for slot in self.slots:
            slot.check(text)


@dataclass(frozen=True)
class Prediction:
    request_id: str
    correlation_id: str
    candidate: Candidate
    schema_version: int = SCHEMA_VERSION


@dataclass(frozen=True)
class Embedding:
    values: tuple[float, ...]
    dimension: int
    model_id: str
    model_version: str
    source_ref_hash: str
    compatible_index_version: str
    metric: str = "cosine"
    normalization: str = "l2"
    scope: str = "fictional_fixture"

    def __post_init__(self) -> None:
        if type(self.dimension) is not int or not 0 < self.dimension <= 4_096 or len(self.values) != self.dimension:
            raise ValueError("embedding_dimension")
        if self.metric != "cosine" or self.normalization != "l2" or self.scope != "fictional_fixture":
            raise ValueError("embedding_scope")
        if not all(identifier(value) for value in (self.model_id, self.model_version, self.compatible_index_version)):
            raise ValueError("embedding_version")
        if type(self.source_ref_hash) is not str or not _HASH.fullmatch(self.source_ref_hash):
            raise ValueError("embedding_source")
        if any(type(value) not in {int, float} or not -1 <= value <= 1 for value in self.values):
            raise ValueError("embedding_value")
        if not math.isclose(math.hypot(*self.values), 1, abs_tol=1e-6):
            raise ValueError("embedding_norm")


@dataclass(frozen=True)
class PlanProposal:
    action_id: str
    arguments: Mapping[str, object]
    risk: str
    requires_confirmation: bool
    evidence_ref: str
    state: str = field(default="simulated", init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "arguments", MappingProxyType(dict(self.arguments)))
