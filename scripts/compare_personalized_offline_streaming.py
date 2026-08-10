#!/usr/bin/env python3
"""Compara extraccion personalizada offline vs streaming sobre los mismos WAVs.

BLOQUE 5.10.1 - Offline/Streaming Feature Parity.

No graba audio, no entrena, no promueve modelos y no cambia thresholds.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import joblib
import numpy as np

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))


def _cosine(a: np.ndarray, b: np.ndarray) -> float:
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom <= 0:
        return 1.0 if np.allclose(a, b) else 0.0
    return float(np.dot(a, b) / denom)


def _probability(classifier, vector: np.ndarray) -> float:
    return float(classifier.predict_proba(vector.reshape(1, -1))[0, 1])


def main() -> int:
    parser = argparse.ArgumentParser(description="Compara features offline vs streaming del clasificador personalizado")
    parser.add_argument("--profile", default="owner")
    parser.add_argument("--session", required=True, help="id DB o UUID de sesión a inspeccionar, por ejemplo 6")
    parser.add_argument("--model", required=True, help="directorio del artefacto congelado")
    parser.add_argument("--limit", type=int, default=None, help="maximo de muestras a procesar")
    parser.add_argument("--categories", nargs="*", default=["positive", "negative", "hard_negative"], help="categorias a comparar")
    parser.add_argument("--json", action="store_true", help="imprimir JSON completo")
    args = parser.parse_args()

    from nucleo.audio.training.dataset import DatasetManager, ValidationStatus
    from nucleo.audio.wake_word.features import OpenWakeWordFeatureExtractor
    from nucleo.audio.wake_word.personalized_runtime import PersonalizedWakeRuntime

    dataset = DatasetManager()
    session = dataset.resolve_training_session(args.session)
    if session is None:
        print(f"ERROR: sesion no encontrada: {args.session}", file=sys.stderr)
        return 2
    session_id = int(session["id"])

    samples = []
    for category in args.categories:
        samples.extend(dataset.list_samples(
            profile_id=args.profile,
            category=category,
            training_session_id=session_id,
            accepted=True,
            validation_status=ValidationStatus.ACCEPTED.value,
        ))
    samples.sort(key=lambda s: s.id or 0)
    if args.limit:
        samples = samples[: args.limit]

    if not samples:
        print("ERROR: no hay muestras aceptadas para ese scope", file=sys.stderr)
        return 3

    artifact = Path(args.model).expanduser().resolve()
    classifier = joblib.load(artifact / "classifier.joblib")
    runtime = PersonalizedWakeRuntime(
        artifact_path=artifact,
        profile_id=args.profile,
        force_cpu=False,
        vad_enabled=True,
    )
    extractor = OpenWakeWordFeatureExtractor(
        dataset_manager=dataset,
        profile_id=args.profile,
        detector=runtime._detector,
    )

    rows = []
    for sample in samples:
        path = dataset.absolute_sample_path(sample.filepath)
        pcm, sample_rate, duration_ms = OpenWakeWordFeatureExtractor._read_wav(path)
        offline_feature = extractor.extract_sample(sample)
        offline_vector = offline_feature.vector.astype(np.float32)
        streaming_vector = runtime.extract_streaming_vector_from_pcm(pcm, sample_rate=sample_rate)
        offline_prob = _probability(classifier, offline_vector)
        streaming_prob = _probability(classifier, streaming_vector)
        delta = abs(offline_prob - streaming_prob)
        mad = float(np.mean(np.abs(offline_vector - streaming_vector)))
        max_diff = float(np.max(np.abs(offline_vector - streaming_vector)))
        row = {
            "sample_id": sample.id,
            "category": sample.category,
            "variant": sample.metadata.get("variant") or sample.metadata.get("step_id") or "",
            "duration_ms": duration_ms,
            "offline_probability": round(offline_prob, 6),
            "streaming_probability": round(streaming_prob, 6),
            "probability_delta": round(delta, 6),
            "feature_similarity": round(_cosine(offline_vector, streaming_vector), 8),
            "mean_abs_diff": round(mad, 8),
            "max_abs_diff": round(max_diff, 8),
            "shape": list(streaming_vector.shape),
        }
        rows.append(row)
        if not args.json:
            print(
                f"sample={sample.id} category={sample.category:<13} "
                f"offline={offline_prob:.6f} streaming={streaming_prob:.6f} "
                f"delta={delta:.6f} cosine={row['feature_similarity']:.8f}"
            )

    deltas = [r["probability_delta"] for r in rows]
    similarities = [r["feature_similarity"] for r in rows]
    mads = [r["mean_abs_diff"] for r in rows]
    summary = {
        "profile_id": args.profile,
        "session_id": session_id,
        "session_uuid": session.get("session_id"),
        "artifact": str(artifact),
        "sample_count": len(rows),
        "categories": args.categories,
        "chunk_samples": 1280,
        "model_sample_rate": 16000,
        "feature_dim": 288,
        "probability_delta_mean": round(float(np.mean(deltas)), 8) if deltas else 0.0,
        "probability_delta_max": round(float(np.max(deltas)), 8) if deltas else 0.0,
        "feature_similarity_mean": round(float(np.mean(similarities)), 8) if similarities else 0.0,
        "feature_similarity_min": round(float(np.min(similarities)), 8) if similarities else 0.0,
        "mean_abs_diff_mean": round(float(np.mean(mads)), 8) if mads else 0.0,
        "offline_streaming_equivalent": bool((max(deltas) if deltas else 0.0) <= 1e-5 and (min(similarities) if similarities else 1.0) >= 0.99999),
    }
    payload = {"summary": summary, "samples": rows}
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print("\nResumen:")
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
