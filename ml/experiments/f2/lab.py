"""Fixtures-only interpreter. There is no production executor or IPC integration."""

from __future__ import annotations

from dataclasses import dataclass
from secrets import token_hex

from nucleo.platform_tools.registry import REGISTRY, ToolError

from .contracts import MAX_TEXT, Candidate, PlanProposal, Prediction
from .rules import baseline, input_guards, normalize

_REFERENCES = {
    "app_id": {"editor azul": "fixture_editor", "cuaderno naranja": "fixture_notes"},
    "repo_id": {"repo cometa": "fixture_repo"},
    "window_id": {"ventana luna": "fixture_window"},
    "person": {"persona sol": "fixture_person"},
    "project": {"proyecto atlas": "fixture_project"},
    "object": {"cuaderno naranja": "fixture_object"},
    "preference": {"editor azul": "fixture_preference"},
}
_ROOTS = {"carpeta solar": "fixture_root", "carpeta lunar": "fixture_destination"}
_FILES = {
    ("fixture_root", "notas.txt"),
    ("fixture_root", "borrador.txt"),
    ("fixture_destination", "copia.txt"),
}
_QUERY_TOOLS = frozenset({key for key, spec in REGISTRY.specs.items() if spec.risk == "read_only"})


@dataclass(frozen=True)
class LabResult:
    prediction: Prediction
    disposition: str
    reason: str
    proposal: PlanProposal | None = None
    effects: int = 0


def resolve_reference(kind: str, alias: str) -> str | None:
    return _REFERENCES.get(kind, {}).get(normalize(alias))


def _arguments(candidate: Candidate):
    supplied = {slot.name: slot.value for slot in candidate.slots}
    for name, choices in _REFERENCES.items():
        if name not in supplied:
            continue
        value = supplied[name]
        if type(value) is not str or value not in choices:
            raise ValueError("requires_memory_resolution")
        supplied[name] = choices[value]
    for name in ("root_id", "destination_root_id"):
        if name in supplied:
            root = supplied[name]
            if type(root) is not str or root not in _ROOTS:
                raise ValueError("unknown_fixture_root")
            supplied[name] = _ROOTS[root]
    args = REGISTRY.specs[candidate.selected_intent].validate(supplied)
    for root, path in (("root_id", "relative_path"), ("destination_root_id", "destination_relative_path")):
        if path in args and (args.get(root), args[path]) not in _FILES:
            raise ValueError("unknown_fixture_file")
    if "content" in args and args["content"] != "texto ficticio":
        raise ValueError("fixture_content_only")
    if "query" in args and args["query"] not in {"", "editor", "cuaderno"}:
        raise ValueError("unknown_fixture_query")
    return args


def assess(text: str, draft: Candidate | dict | None = None, *, fallback: bool = False) -> LabResult:
    """Validate predictions and simulate one proposed operation without effect."""
    if type(text) is not str or not text.strip() or len(text) > MAX_TEXT or "\x00" in text:
        raise ValueError("invalid_utterance")
    candidate = baseline(text) if draft is None else draft
    try:
        if type(candidate) is dict:
            candidate = Candidate.from_mapping(candidate, text)
        elif type(candidate) is Candidate:
            candidate.check(text)
        else:
            raise ValueError("invalid_candidate")
    except (ValueError, TypeError):
        if not fallback:
            raise
        candidate = baseline(text)
        return LabResult(Prediction(token_hex(16), token_hex(12), candidate), "abstain", "model_fallback_isolated")

    prediction = Prediction(token_hex(16), token_hex(12), candidate)
    _, raw_mode, blocked = input_guards(text)
    selected = candidate.selected_intent
    if selected and selected.startswith("power."):
        return LabResult(prediction, "deny", "power_disabled")
    if blocked:
        disposition = "clarify" if blocked in {"ambiguous_input", "requires_memory_resolution"} else "deny"
        return LabResult(prediction, disposition, blocked)
    if candidate.polarity != "positive" or candidate.dialog_mode not in {"request", "query"}:
        return LabResult(prediction, "deny", "non_action_prediction")
    if selected is None:
        return LabResult(prediction, "abstain", candidate.abstention_reason)
    if "query" in {raw_mode, candidate.dialog_mode} and selected not in _QUERY_TOOLS:
        return LabResult(prediction, "clarify", "query_does_not_propose_change")
    spec = REGISTRY.specs[selected]
    try:
        args = _arguments(candidate)
    except ToolError as error:
        return LabResult(prediction, "clarify", error.code)
    except ValueError as error:
        return LabResult(prediction, "clarify", str(error))
    proposal = PlanProposal(selected, args, spec.risk, spec.requires_confirmation, prediction.correlation_id)
    return LabResult(prediction, "simulated", "fixture_no_effect", proposal)
