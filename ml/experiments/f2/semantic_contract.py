"""Version 1 review-only contract. No operational request is accepted or emitted."""

from __future__ import annotations

from dataclasses import dataclass

from nucleo.platform_tools.registry import REGISTRY

from .contracts import MODES, POLARITIES, identifier


VERSION = 1
DOMAINS = frozenset({"in_domain", "out_of_domain", "undetermined"})
CONTRACT_FIT = frozenset({
    "unassessed", "shape_compatible", "missing_parameters", "needs_clarification",
    "unsupported_variant", "invalid_parameter", "platform_incompatible", "not_applicable",
})
PARAMETER_STATUS = frozenset({"unassessed", "complete_by_shape", "incomplete", "ambiguous", "invalid", "not_applicable"})
BOUNDARY = {
    "permission_status": "not_evaluated", "execution_status": "blocked_review_only",
    "action_authorized": False, "review_status": "pending_human_review", "training_approved": False,
}
SEMANTIC_FIELDS = {
    "schema_version", "semantic_intent", "domain", "mode", "polarity", "entities",
    "f1_contract_reference", "contract_fit", "parameter_status", "missing_parameters",
    "platform", "reference_platforms", "required_grant", "reference_requires_confirmation",
    "reference_risk", "clarification", "semantic_family_candidate", *BOUNDARY,
}


def _member(value, values):
    return type(value) is str and value in values


def _identifiers(value):
    return (type(value) is list and len(value) <= 32 and all(identifier(item) for item in value)
            and len(set(value)) == len(value))


def validate_entities(entities, text: str | None) -> None:
    if type(entities) is not list or len(entities) > 32:
        raise ValueError("semantic_entities_shape")
    required = {"type", "start", "end", "literal"}
    for entity in entities:
        if type(entity) is not dict or entity.keys() not in (required, required | {"kind", "normalized"}):
            raise ValueError("semantic_entity_fields")
        start, end, literal = entity["start"], entity["end"], entity["literal"]
        if (not identifier(entity["type"]) or type(start) is not int or type(end) is not int
                or not 0 <= start < end <= 2_048 or type(literal) is not str or len(literal) != end - start
                or not literal.strip() or (text is not None and text[start:end] != literal)):
            raise ValueError("semantic_entity_span")
        if "kind" in entity and (not identifier(entity["kind"]) or
                type(entity["normalized"]) not in {str, int, bool} or
                type(entity["normalized"]) is str and not 0 < len(entity["normalized"].strip()) <= 256):
            raise ValueError("semantic_entity_normalization")


def validate_annotation(row: dict, text: str | None = None) -> None:
    if type(row) is not dict or row.keys() != SEMANTIC_FIELDS or type(row["schema_version"]) is not int or row["schema_version"] != VERSION:
        raise ValueError("semantic_annotation_fields")
    if any(type(row[key]) is not type(value) or row[key] != value for key, value in BOUNDARY.items()):
        raise ValueError("semantic_authority_forbidden")
    domain = row["domain"]
    intent = row["semantic_intent"]
    if not _member(domain, DOMAINS) or (intent is None) != (domain == "undetermined") or (
        intent is not None and not identifier(intent)
    ):
        raise ValueError("semantic_domain_intent")
    if (not _member(row["mode"], MODES) or not _member(row["polarity"], POLARITIES)
            or not _member(row["contract_fit"], CONTRACT_FIT)
            or not _member(row["parameter_status"], PARAMETER_STATUS)
            or not _identifiers(row["missing_parameters"]) or not _identifiers(row["clarification"])
            or not identifier(row["semantic_family_candidate"])):
        raise ValueError("semantic_axes")
    reference = row["f1_contract_reference"]
    if reference is not None and (not identifier(reference) or reference not in REGISTRY.specs):
        raise ValueError("semantic_f1_reference")
    spec = REGISTRY.specs[reference] if reference else None
    if spec is None and (row["platform"] != "not_applicable" or row["missing_parameters"]):
        raise ValueError("semantic_reference_required")
    if spec is not None and (
        not _member(row["platform"], {"runtime_unverified", "incompatible_requested_platform"})
        or not set(row["missing_parameters"]) <= spec.params.keys()
    ):
        raise ValueError("semantic_reference_mismatch")
    expected = {
        "reference_platforms": list(spec.platforms) if spec else [],
        "required_grant": spec.grant if spec else None,
        "reference_requires_confirmation": spec.requires_confirmation if spec else None,
        "reference_risk": spec.risk if spec else None,
    }
    if any(type(row[key]) is not type(value) or row[key] != value for key, value in expected.items()):
        raise ValueError("semantic_reference_metadata")
    if row["contract_fit"] == "shape_compatible" and (
        spec is None or row["parameter_status"] != "complete_by_shape" or row["missing_parameters"]
        or row["platform"] != "runtime_unverified" or row["polarity"] != "positive"
        or row["mode"] not in {"request", "query"} or row["clarification"]
    ):
        raise ValueError("semantic_shape_inconsistent")
    if row["missing_parameters"] and row["parameter_status"] not in {"incomplete", "invalid", "ambiguous"}:
        raise ValueError("semantic_parameters_inconsistent")
    validate_entities(row["entities"], text)


@dataclass(frozen=True)
class Judgment:
    intent: str | None
    domain: str
    fit: str
    parameters: str
    mode: str = "request"
    polarity: str = "positive"
    related_contract: str | None = None
    missing: tuple[str, ...] = ()
    clarification: tuple[str, ...] = ()
    platform: str = "runtime_unverified"

    def record(self, *, family: str, entities: list[dict], text: str | None = None) -> dict:
        if self.related_contract is not None and (not identifier(self.related_contract)
                                                  or self.related_contract not in REGISTRY.specs):
            raise ValueError("semantic_f1_reference")
        spec = REGISTRY.specs[self.related_contract] if self.related_contract else None
        row = {
            "schema_version": VERSION, "semantic_intent": self.intent, "domain": self.domain,
            "mode": self.mode, "polarity": self.polarity, "entities": entities,
            "f1_contract_reference": self.related_contract, "contract_fit": self.fit,
            "parameter_status": self.parameters, "missing_parameters": list(self.missing),
            "platform": self.platform if spec else "not_applicable",
            "reference_platforms": list(spec.platforms) if spec else [],
            "required_grant": spec.grant if spec else None,
            "reference_requires_confirmation": spec.requires_confirmation if spec else None,
            "reference_risk": spec.risk if spec else None,
            **{key: BOUNDARY[key] for key in ("permission_status", "execution_status", "action_authorized")},
            "clarification": list(self.clarification), "semantic_family_candidate": family,
            **{key: BOUNDARY[key] for key in ("review_status", "training_approved")},
        }
        validate_annotation(row, text)
        return row
