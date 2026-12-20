"""Non-operational semantic annotations for the F2-E review queue."""

from __future__ import annotations

from dataclasses import dataclass
import re

from nucleo.platform_tools.registry import REGISTRY

from .mango_review import folded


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

    def record(self, *, family: str, entities: list[dict]) -> dict:
        spec = REGISTRY.specs[self.related_contract] if self.related_contract else None
        return {
            "schema_version": 1, "semantic_intent": self.intent, "domain": self.domain,
            "mode": self.mode, "polarity": self.polarity, "entities": entities,
            "f1_contract_reference": self.related_contract, "contract_fit": self.fit,
            "parameter_status": self.parameters, "missing_parameters": list(self.missing),
            "platform": self.platform if spec else "not_applicable",
            "reference_platforms": list(spec.platforms) if spec else [],
            "required_grant": spec.grant if spec else None,
            "reference_requires_confirmation": spec.requires_confirmation if spec else None,
            "reference_risk": spec.risk if spec else None,
            "permission_status": "not_evaluated",
            "execution_status": "blocked_review_only", "action_authorized": False,
            "clarification": list(self.clarification), "semantic_family_candidate": family,
            "review_status": "pending_human_review", "training_approved": False,
        }


def _audio(intent, fit, parameters, tool=None, **fields):
    return Judgment(f"audio.{intent}", "in_domain", fit, parameters, related_contract=tool, **fields)


def _unsupported(intent, **fields):
    return _audio(intent, "unsupported_variant", "not_applicable", **fields)


def _uncertain(intent, tool=None, *, missing=(), reasons=("intent_or_target",)):
    return _audio(intent, "needs_clarification", "incomplete" if missing else "ambiguous", tool,
                  mode="unknown", polarity="ambiguous", missing=missing, clarification=reasons)


def _file(intent, fit, parameters, **fields):
    return Judgment(f"file.{intent}", "in_domain", fit, parameters, related_contract="files.read", **fields)


# Annotated only for this pinned Spanish train slice. Upstream labels are selection
# hints and never used as the final semantic label.
_VOLUME_GROUPS = {
    "relative_raise_output": (_audio("volume_relative_up", "unsupported_variant", "not_applicable", "audio.set_volume"),
        "relative_direction_without_final_level", "volume_relative_up",
        ("187", "573", "598", "600", "749", "820", "1323", "1366")),
    "relative_lower_output": (_audio("volume_relative_down", "unsupported_variant", "not_applicable", "audio.set_volume"),
        "relative_direction_without_final_level", "volume_relative_down",
        ("599", "690", "1367", "1433", "1787", "1906", "1947", "2021", "2047", "2078")),
    "relative_media_scope": (_unsupported("media_volume_relative"), "media_volume_does_not_bind_system_output",
        "media_volume_relative", ("547", "748", "979", "1381", "980")),
    "relative_other_speaker": (_audio("volume_relative_down", "unsupported_variant", "not_applicable",
        "audio.set_volume", clarification=("endpoint_identity",)), "relative_and_endpoint_unresolved",
        "volume_relative_down", ("805", "1353")),
    "relative_discourse_no": (_audio("volume_relative_down", "unsupported_variant", "not_applicable",
        "audio.set_volume", mode="correction", polarity="ambiguous", clarification=("scope_of_initial_no",)),
        "initial_no_may_correct_context", "volume_relative_down_discourse_no", ("1642",)),
    "absolute_level": (_audio("volume_absolute", "shape_compatible", "complete_by_shape", "audio.set_volume"),
        "explicit_final_level_or_maximum", "set_absolute_volume", ("981", "750", "1707")),
    "absolute_scale_ambiguous": (_audio("volume_absolute", "needs_clarification", "incomplete", "audio.set_volume",
        missing=("volume_percent",), clarification=("percentage_unit_or_scale",)),
        "explicit_number_without_unit", "set_absolute_volume_bare_number", ("1472", "1521")),
    "absolute_invalid": (_audio("volume_absolute", "invalid_parameter", "invalid", "audio.set_volume",
        missing=("volume_percent",), clarification=("valid_absolute_percentage",)),
        "negative_setting_not_valid_percentage", "set_absolute_volume_invalid", ("4637",)),
    "mute_explicit_output": (_audio("mute_output", "shape_compatible", "complete_by_shape", "audio.set_mute"),
        "explicit_mute_speakers", "mute_local_output", ("801", "1470")),
    "mute_other_assistant": (_uncertain("mute_output", "audio.set_mute", reasons=("addressed_assistant",)),
        "explicit_mute_addressed_to_another_assistant", "mute_output_other_assistant", ("802",)),
    "mute_schedule": (_audio("mute_output_scheduled", "unsupported_variant", "not_applicable", "audio.set_mute",
         polarity="mixed"), "time_or_condition_not_part_of_tool", "mute_output_schedule", ("514", "607", "1508")),
    "bare_silence": (_uncertain("silence_unspecified", "audio.set_mute",
        missing=("muted",), reasons=("mute_output_or_stop_speaking",)),
        "silence_has_unresolved_target", "bare_silence", ("4", "316", "332", "502", "504", "1444", "1445")),
    "ambiguous_off": (_uncertain("output_off_unspecified", "audio.set_mute",
        missing=("muted",), reasons=("statement_mute_or_power_off",)),
        "output_off_can_be_status_or_power", "output_off_unspecified", ("503", "953", "954")),
    "query_level": (_audio("query_volume_level", "needs_clarification", "complete_by_shape", "audio.get",
        mode="unknown", polarity="ambiguous", clarification=("query_or_change_volume",)),
        "volume_level_fragment_without_request_type", "query_volume_level", ("2068",)),
    "unspecified_adjust": (_audio("volume_adjust", "needs_clarification", "incomplete", "audio.set_volume",
        missing=("volume_percent",), clarification=("final_percentage_or_relative_change",)),
        "volume_change_without_direction_or_level", "volume_adjust_unspecified",
        ("152", "934", "2489", "4389", "4733")),
    "voice_delivery": (_unsupported("assistant_voice_delivery"),
        "speaking_louder_or_quieter_is_not_system_output", "assistant_voice_delivery",
        ("458", "459", "460", "736", "1375", "735", "1082")),
    "repeat_speech": (Judgment("dialog.repeat", "out_of_domain", "not_applicable", "not_applicable"),
        "repeat_previous_speech", "dialog_repeat", ("609", "1083")),
    "stop_speech": (Judgment("dialog.stop_speaking", "out_of_domain", "not_applicable", "not_applicable"),
        "assistant_speech_control_not_output_mute", "dialog_stop_speaking", ("752", "1088", "1443")),
    "negated_speech": (Judgment("dialog.speak", "out_of_domain", "not_applicable", "not_applicable",
        polarity="negative"), "negates_speaking_not_system_audio", "dialog_speak_negative", ("753",)),
    "speak": (Judgment("dialog.speak", "out_of_domain", "not_applicable", "not_applicable"),
        "talk_without_audio_setting", "dialog_speak", ("1373",)),
    "radio": (Judgment("media.start_radio", "out_of_domain", "not_applicable", "not_applicable"),
        "starts_radio_with_volume_constraint", "media_start_radio", ("2585",)),
    "ambiguous_stop": (Judgment(None, "undetermined", "needs_clarification", "ambiguous", mode="unknown",
        polarity="ambiguous", clarification=("what_to_stop",)), "stopping_does_not_imply_muting",
        "stop_unspecified", ("5", "6", "7", "1086", "1087")),
    "vague_audio": (Judgment(None, "undetermined", "needs_clarification",
        "ambiguous", mode="unknown", polarity="ambiguous", clarification=("desired_operation",)),
        "fragment_or_observation_not_an_audio_command", "vague_context",
        ("260", "1297", "1298", "1299", "259", "330", "1857", "1986")),
    "inspect_settings": (_unsupported("inspect_settings", mode="query"), "configuration_is_broader_than_level",
        "audio_inspect_settings", ("1064", "1066", "4238", "4980")),
    "change_settings": (_unsupported("change_settings"), "configuration_or_quality_not_supported",
        "audio_change_settings", ("1050", "1049", "1174", "1175", "1907")),
    "broad_adjustment": (_uncertain("adjustment_unspecified", reasons=("desired_setting",)),
        "unspecified_sound_or_volume_control", "audio_adjustment_unspecified", ("1173", "1434")),
}
VOLUME = {record_id: (judgment, reason, family)
          for judgment, reason, family, ids in _VOLUME_GROUPS.values() for record_id in ids}

_FILE_REASONS = {
    "single_text_read_needs_root": (
        _file("read_text", "missing_parameters", "incomplete", missing=("root_id",),
              clarification=("identify_granted_root",)), "file_read_full"),
    "display_or_print_is_ambiguous": (
        _file("read_or_print", "needs_clarification", "incomplete", mode="unknown", polarity="ambiguous",
              missing=("root_id",), clarification=("display_or_print", "identify_granted_root")), "file_read_ambiguous"),
    "read_scope_or_operation_ambiguous": (
        _file("inspect_unspecified", "needs_clarification", "incomplete", mode="unknown", polarity="ambiguous",
              missing=("root_id",), clarification=("read_or_verify_or_preview", "identify_granted_root")),
        "file_read_ambiguous"),
    "file_slice_not_in_read_contract": (
        _file("read_text_slice", "unsupported_variant", "incomplete",
              missing=("root_id", "relative_path"), clarification=("identify_granted_root_and_file",)),
        "file_read_slice"),
    "app_open_has_unsupported_platform_and_no_granted_id": (
        Judgment("app.open", "in_domain", "platform_incompatible", "incomplete",
                 related_contract="apps.open", missing=("app_id",), platform="incompatible_requested_platform"),
        "app_open_flatpak"),
}

_FILE = re.compile(r"\b[\w-]+\.(?:txt|csv|md|py)\b", re.I)
_LINES = re.compile(r"\b(?:primeras|últimas)\s+\d+\s+líneas\b", re.I)
_LEVEL = re.compile(r"\b(?:diez|veinte|cinco)(?:\s+por\s+ciento)?\b|\bm[aá]ximo\b", re.I)
_MUTE = re.compile(r"\bsilencia(?:r)?\b", re.I)
_DIRECTION = re.compile(r"\b(?:sube|suba|baja|baje|bajar|bájale|aumenta|aumente|disminuye|disminuir|reduce|más (?:alto|bajo))\b", re.I)
_NEGATION = re.compile(r"\b(?:no|nunca|tampoco)\b", re.I)
_DURATION = re.compile(r"\b(?:por|durante)\s+(?:un|una|diez|veinte|\d+)\s+(?:segundos?|minutos?|horas?)\b", re.I)
_ENDPOINT = re.compile(r"\b(?:altavoz|altavoces|sonido|música|canción|radio)\b", re.I)


def _spans(text, pattern, kind):
    return [{"type": kind, "start": match.start(), "end": match.end(), "literal": match[0]}
            for match in pattern.finditer(text)]


def audio_entities(text, judgment):
    entities = _spans(text, _ENDPOINT, "audio_target_mention")
    if judgment.intent and ("relative" in judgment.intent or "absolute" in judgment.intent):
        entities.extend(_spans(text, _DIRECTION, "direction_mention"))
    if judgment.polarity != "positive":
        entities.extend(_spans(text, _NEGATION, "negation_marker_without_scope_assertion"))
    entities.extend(_spans(text, _DURATION, "duration_mention"))
    if judgment.intent == "audio.volume_absolute":
        for level in _spans(text, _LEVEL, "level_mention"):
            literal = folded(level["literal"])
            if literal in {"maximo", "diez por ciento", "cinco por ciento"}:
                value = {"maximo": 100, "diez por ciento": 10, "cinco por ciento": 5}[literal]
                level.update({"kind": "volume_percent", "normalized": value})
            entities.append(level)
    if judgment.intent == "audio.mute_output":
        entities.extend(entity | {"kind": "muted", "normalized": True}
                        for entity in _spans(text, _MUTE, "mute_expression"))
    if judgment.fit == "shape_compatible":
        values = {entity["kind"]: entity["normalized"] for entity in entities if "kind" in entity}
        if set(values) != set(REGISTRY.specs[judgment.related_contract].params) - {"output_device_id"}:
            raise ValueError("missing_literal_audio_value")
        REGISTRY.specs[judgment.related_contract].validate(values)
    return entities


def previous_semantics(text, reason):
    judgment, family = _FILE_REASONS[reason]
    entities = _spans(text, _FILE, "filename_mention") + _spans(text, _LINES, "line_slice_mention")
    if judgment.related_contract == "apps.open":
        entities += _spans(text, re.compile(r"\b(?:Spotify|Flatpak)\b", re.I), "application_or_platform_mention")
    return judgment.record(family=family, entities=entities)
