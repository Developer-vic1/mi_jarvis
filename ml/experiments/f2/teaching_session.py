"""One explicitly consented teaching in the terminal, using teach-local storage."""

from __future__ import annotations

from nucleo.platform_tools.registry import REGISTRY

from .teachings import save_teaching


FORMS = ("directa", "indirecta", "ambigua", "negada", "contextual")


def guided(root, contract: str | None = None, *, ask=input, show=print) -> dict:
    from cognitive_core.data.formats import decode

    if contract is None:
        for name, spec in REGISTRY.specs.items():
            show(f"{name}  {spec.summary}")
        contract = ask("Contrato F1 de referencia (Enter para salir) ").strip()
    if not contract:
        return {"saved": False, "operator_teaching_events": 0}
    if contract not in REGISTRY.specs:
        raise ValueError("guided_teaching_contract")
    form = ask(f"Forma {' / '.join(FORMS)} ").strip()
    if form not in FORMS:
        raise ValueError("guided_teaching_form")
    text = ask("Tu solicitud auténtica, tal como la dirías (Enter para salir) ")
    if not text.strip():
        return {"saved": False, "operator_teaching_events": 0}
    locale = ask("Variante de español (Enter para es-419) ").strip() or "es-419"
    context = ask("Contexto autorizado y depurado (opcional) ")
    if form == "contextual" and not context.strip():
        raise ValueError("guided_teaching_context_required")
    missing = ask("Parámetros faltantes, separados por comas (opcional) ").strip()
    entities = ask("Entidades como lista JSON con offsets de la frase (opcional) ").strip()
    relations = ask("Relaciones como lista JSON con índices de entidades (opcional) ").strip()
    if ask("Escribe REVISAR para autorizar únicamente la revisión privada local ").strip() != "REVISAR":
        return {"saved": False, "operator_teaching_events": 0}
    unresolved = form == "ambigua"
    mode = ask("Modo de diálogo (Enter para propuesta indeterminada) ").strip() or "unknown"
    return save_teaching(root, {
        "original_text": text, "locale": locale,
        "expected_intent": None if unresolved else contract, "domain": "undetermined" if unresolved else "in_domain",
        "mode": mode, "polarity": "negative" if form == "negada" else "ambiguous" if unresolved else "positive",
        "f1_reference": contract, "entities": decode(entities.encode()) if entities else [],
        "relations": decode(relations.encode()) if relations else [],
        "missing_parameters": [value.strip() for value in missing.split(",")] if missing else [],
        "clarification": ["resolve_intent_or_context"] if unresolved else [],
        "context": {"summary": f"Forma {form}. {context}".strip(), "platform": "unknown"},
        "consent": {"scope": "private_local_review", "acknowledged": True, "version": 1},
    }) | {"saved": True}
