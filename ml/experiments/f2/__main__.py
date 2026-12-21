"""Explicit offline entry point for the F2-E lab."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .massive import inspect_a1


def main() -> int:
    parser = argparse.ArgumentParser(description="Laboratorio F2-E de MI_JARVIS")
    work = parser.add_subparsers(dest="command", required=True)
    simulate = work.add_parser("simulate", help="Prueba reglas sin adaptadores del sistema")
    simulate.add_argument("text")
    audit = work.add_parser("audit-splits", help="Audita procedencia y particiones antes de entrenar")
    audit.add_argument("--root", type=Path, required=True)
    audit.add_argument("--manifest", required=True)
    audit.add_argument("--manifest-sha256", required=True)
    review = work.add_parser("inspect-a1", help="Inspecciona un Parquet de MASSIVE previamente autorizado")
    review.add_argument("--root", type=Path, required=True)
    review.add_argument("--receipt", required=True)
    prepare_oos = work.add_parser("prepare-a1-oos", help="Prepara una hoja local de revisión humana de A1")
    record_oos = work.add_parser("record-a1-oos", help="Valida y registra las decisiones humanas sobre A1")
    mango = work.add_parser("review-mango", help="Revisa hasta 100 instrucciones del Parquet Mango fijado")
    mango.add_argument("--root", type=Path, required=True)
    mango.add_argument("--receipt", required=True)
    es2bash = work.add_parser("review-es2bash", help="Revisa solo las solicitudes autorizadas del Parquet es2bash")
    es2bash.add_argument("--root", type=Path, required=True)
    es2bash.add_argument("--receipt", required=True)
    volume = work.add_parser("review-massive-volume", help="Revisa volumen y silencio del lote local autorizado")
    volume.add_argument("--root", type=Path, required=True)
    volume.add_argument("--receipt", required=True)
    teaching = work.add_parser("teach-local", help="Registra una enseñanza local desde JSON por entrada estándar")
    teaching.add_argument("--root", type=Path, required=True)
    teaching.add_argument("--correction-of")
    consolidate = work.add_parser("consolidate-semantic", help="Contrasta los borradores fijados y prepara hojas locales")
    consolidate.add_argument("--root", type=Path, required=True)
    plans = work.add_parser("prepare-human-review", help="Prepara una página de revisión humana local")
    save = work.add_parser("record-human-review", help="Registra una hoja completada por una persona")
    status = work.add_parser("human-review-status", help="Cuenta decisiones verificadas, sin imprimir textos")
    for command in (plans, save, status):
        command.add_argument("--root", type=Path, required=True)
    for command in (plans, save):
        command.add_argument("--queue", required=True)
        command.add_argument("--page", type=int, default=1)
    save.add_argument("--sheet", required=True)
    save.add_argument("--reviewer", required=True)
    save.add_argument("--reference", required=True)
    save.add_argument("--attest-human-review", action="store_true")
    guided = work.add_parser("teach-guided", help="Abre una sesión manual para una enseñanza auténtica")
    guided.add_argument("--root", type=Path, required=True)
    guided.add_argument("--contract")
    overlap = work.add_parser("audit-review-drafts", help="Comprueba solapamientos con los borradores de evaluación")
    overlap.add_argument("--root", type=Path, required=True)
    review = work.add_parser("review-human-guided", help="El operador revisa en terminal y confirma su atestación")
    review.add_argument("--root", type=Path, required=True)
    review.add_argument("--queue", required=True)
    review.add_argument("--page", type=int, default=1)
    review.add_argument("--reviewer", required=True)
    review.add_argument("--reference", required=True)
    for command in (prepare_oos, record_oos):
        command.add_argument("--root", type=Path, required=True)
        command.add_argument("--receipt", required=True)
    record_oos.add_argument("--decisions", required=True)
    record_oos.add_argument("--reviewer", required=True)
    record_oos.add_argument("--review-ref", required=True)
    record_oos.add_argument("--conditional-approval-ref", required=True)
    args = parser.parse_args()
    try:
        if args.command == "simulate":
            from .lab import assess

            result = assess(args.text)
            output = {
                "mode": "experimental_simulated", "effects": result.effects, "disposition": result.disposition,
                "correlation_id": result.prediction.correlation_id, "reason": result.reason,
                "intent": result.prediction.candidate.selected_intent,
                "polarity": result.prediction.candidate.polarity, "dialog_mode": result.prediction.candidate.dialog_mode,
                "plan": result.proposal.action_id if result.proposal else None,
            }
        elif args.command == "audit-splits":
            from .contracts import TOOL_IDS
            from .corpus import load_splits
            from .evaluation import coverage

            data = load_splits(args.root, args.manifest, expected_sha256=args.manifest_sha256)
            output = {split: {"rows": len(scope.records), "sha256": scope.artifact_sha256,
                              "groups_per_intent": coverage(scope.records, TOOL_IDS)} for split, scope in data.items()}
        elif args.command == "inspect-a1":
            output = inspect_a1(args.root, args.receipt)
        elif args.command == "prepare-a1-oos":
            from .oos_review import prepare_sheet

            output = prepare_sheet(args.root, args.receipt)
        elif args.command == "review-mango":
            from .mango_review import prepare_review

            output, sheet = prepare_review(args.root, args.receipt)
            output["local_review_sheet"] = sheet.name
        elif args.command == "review-es2bash":
            from .es2bash_review import prepare_review

            output, sheet = prepare_review(args.root, args.receipt)
            output["local_review_sheet"] = sheet.name
        elif args.command == "review-massive-volume":
            from .volume_review import prepare_review

            output = prepare_review(args.root, args.receipt)
        elif args.command == "teach-local":
            from .teachings import capture_stdin

            output = capture_stdin(args.root, sys.stdin.buffer, correction_of=args.correction_of)
        elif args.command == "consolidate-semantic":
            from .consolidate_review import consolidate

            output = consolidate(args.root)
        elif args.command == "prepare-human-review":
            from .human_review import prepare

            output = prepare(args.root, args.queue, args.page)
        elif args.command == "record-human-review":
            from .human_review import record

            output = record(args.root, args.queue, args.page, args.sheet, reviewer=args.reviewer,
                            reference=args.reference, attests=args.attest_human_review)
        elif args.command == "human-review-status":
            from .human_review import status

            output = status(args.root)
        elif args.command == "teach-guided":
            from .teaching_session import guided

            if not sys.stdin.isatty():
                raise ValueError("guided_teaching_requires_terminal")
            output = guided(args.root, args.contract)
        elif args.command == "audit-review-drafts":
            from .review_overlap import audit_drafts

            output = audit_drafts(args.root)
        elif args.command == "review-human-guided":
            from .human_review import guided_review

            if not sys.stdin.isatty():
                raise ValueError("human_review_requires_terminal")
            output = guided_review(args.root, args.queue, args.page, reviewer=args.reviewer, reference=args.reference)
        else:
            from .oos_review import record_review

            output = record_review(args.root, args.receipt, args.decisions, reviewer=args.reviewer,
                                   review_ref=args.review_ref, conditional_approval_ref=args.conditional_approval_ref)
    except (OSError, ValueError, ImportError) as error:
        # Dependency and OS errors can contain private paths. Contract codes are
        # reported only if they are sanitized identifiers.
        message = str(error)
        code = message if message.isascii() and message.replace("_", "").isalnum() else type(error).__name__
        parser.exit(2, f"F2-E · {code}\n")
    print(json.dumps(output, ensure_ascii=False, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
