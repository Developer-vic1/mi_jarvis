"""Explicit offline entry point for the F2-E lab."""

from __future__ import annotations

import argparse
import json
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
        else:
            output = inspect_a1(args.root, args.receipt)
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
