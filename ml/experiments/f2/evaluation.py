"""Evaluation primitives. They issue no decisions or tool requests."""

from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path
from time import perf_counter

from .contracts import OOS

POLICY_PATH = Path(__file__).with_name("evaluation-policy.v1.json")


def coverage(rows, labels):
    groups = defaultdict(set)
    for row in rows:
        if row.role in {"labeled", "evaluation"}:
            groups[row.intent].add(row.group_id)
    return {name: len(groups[name]) for name in sorted(set(labels) | {OOS})}


def require_experiment_coverage(validation, holdout, labels):
    """Enforce the predeclared group minima without fitting or predicting on holdout rows."""
    if validation.name != "validation" or holdout.name != "test":
        raise ValueError("incorrect_evaluation_splits")
    policy = json.loads(POLICY_PATH.read_text(encoding="utf-8"))["minimum_independent_groups"]
    classes = set(labels) - {OOS}
    if not classes:
        raise ValueError("empty_evaluation_taxonomy")
    val = coverage(validation.records, classes)
    test = coverage(holdout.records, classes)
    if (min(val[label] for label in classes) < policy["validation_per_intent"]
            or min(test[label] for label in classes) < policy["test_per_intent"]
            or test[OOS] < policy["test_out_of_scope"]):
        raise ValueError("insufficient_independent_evaluation_groups")
    return {"validation": val, "test": test}


def _prf(tp, fp, fn):
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    return {
        "precision": precision,
        "recall": recall,
        "f1": 2 * precision * recall / (precision + recall) if precision + recall else 0.0,
        "support": tp + fn,
    }


def _span_sets(record, candidate, fields):
    types = {str: "text", int: "integer", bool: "boolean"}
    gold = {(name, start, end, kind, value) for name, start, end, kind, value in record.slots}
    predicted = {(slot.name, slot.start, slot.end, types[type(slot.value)], slot.value) for slot in candidate.slots}
    return {tuple(item[index] for index in fields) for item in gold}, {
        tuple(item[index] for index in fields) for item in predicted
    }


def measure(rows, predictor, class_ids, *, max_warm_chars=240):
    """Report independent intent, OOS, slots, dialogue and warm-latency metrics."""
    import numpy as np
    from sklearn.metrics import confusion_matrix, precision_recall_fscore_support

    labeled = [row for row in rows if row.role in {"labeled", "evaluation"}]
    classes = tuple(sorted(set(class_ids) | {OOS}))
    if not labeled or len(classes) < 2 or set(row.intent for row in labeled) - set(classes):
        raise ValueError("invalid_evaluation_taxonomy")
    if any(not row.polarity or row.mode == "unknown" for row in labeled):
        raise ValueError("incomplete_evaluation_labels")
    cold = perf_counter()
    predictor(labeled[0].text)
    cold_ms = (perf_counter() - cold) * 1_000
    warm_ms, scanned, joint, negative, modes = [], [], 0, 0, 0
    slot_axes = {"span": (1, 2), "span_type": (0, 1, 2), "span_type_value": (0, 1, 2, 3, 4)}
    slot_counts = {name: [0, 0, 0] for name in slot_axes}
    rank_count, brier, reliability = 0, 0.0, defaultdict(list)
    for row in labeled:
        start = perf_counter()
        prediction = predictor(row.text)
        if len(row.text) <= max_warm_chars:
            warm_ms.append((perf_counter() - start) * 1_000)
        prediction.check(row.text)
        scanned.append(prediction.selected_intent or OOS)
        negative += int(row.polarity == prediction.polarity)
        modes += int(row.mode == prediction.dialog_mode)
        for name, fields in slot_axes.items():
            target, found = _span_sets(row, prediction, fields)
            slot_counts[name][0] += len(target & found)
            slot_counts[name][1] += len(found - target)
            slot_counts[name][2] += len(target - found)
        exact_target, exact_found = _span_sets(row, prediction, slot_axes["span_type_value"])
        joint += int(exact_target == exact_found and row.intent == scanned[-1])
        if prediction.confidence_source == "calibrated" and prediction.top_k:
            top_label, score = prediction.top_k[0]
            correct = int(top_label == row.intent)
            brier += (score - correct) ** 2
            rank_count += 1
            reliability[min(9, int(score * 10))].append((score, correct))

    actual = [row.intent for row in labeled]
    per = precision_recall_fscore_support(actual, scanned, labels=classes, average=None, zero_division=0)
    report = {
        name: dict(zip(("precision", "recall", "f1", "support"), (float(value[i]) for value in per)))
        for i, name in enumerate(classes)
    }
    oos_total = actual.count(OOS)
    valid = len(actual) - oos_total
    accepted_oos = sum(gold == OOS and prediction != OOS for gold, prediction in zip(actual, scanned))
    rejected_valid = sum(gold != OOS and prediction == OOS for gold, prediction in zip(actual, scanned))
    bins = [
        {"bin": bucket, "n": len(items), "mean_confidence": sum(x[0] for x in items) / len(items),
         "accuracy": sum(x[1] for x in items) / len(items)} for bucket, items in sorted(reliability.items())
    ]
    return {
        "rows": len(actual), "classes": report, "confusion_labels": classes,
        "confusion": confusion_matrix(actual, scanned, labels=classes).tolist(),
        "intent_macro_f1": sum(report[name]["f1"] for name in classes if name != OOS) / (len(classes) - 1),
        "oos_recall": (oos_total - accepted_oos) / oos_total if oos_total else None,
        "oos_false_positive_rate": rejected_valid / valid if valid else None,
        "valid_rejection_rate": rejected_valid / valid if valid else None,
        "oos_support": oos_total, "in_scope_support": valid,
        "polarity_accuracy": negative / len(actual), "mode_accuracy": modes / len(actual),
        "slots": {name: _prf(*counts) for name, counts in slot_counts.items()}, "joint_accuracy": joint / len(actual),
        "calibration": {
            "count": rank_count, "top_label_brier": brier / rank_count,
            "top_label_ece": sum(item["n"] * abs(item["accuracy"] - item["mean_confidence"])
                                 for item in bins) / rank_count, "reliability": bins,
        } if rank_count else None,
        "latency": {"cold_first_prediction_ms": cold_ms, "warm_p95_ms": float(np.percentile(warm_ms, 95)) if warm_ms else None,
                    "warm_count": len(warm_ms), "max_warm_chars": max_warm_chars},
    }


def retrieval_metrics(rankings, relevance, *, k=5):
    """Calculate recall and reciprocal rank from a frozen relevance judgment."""
    if len(rankings) != len(relevance) or type(k) is not int or k <= 0:
        raise ValueError("invalid_retrieval_input")
    recall, reciprocal, answered_without_match, nonempty = [], [], 0, 0
    for ranked, targets in zip(rankings, relevance):
        if len(set(ranked)) != len(ranked):
            raise ValueError("duplicate_retrieval_id")
        targets = set(targets)
        if not targets:
            answered_without_match += int(bool(ranked))
            continue
        nonempty += 1
        recall.append(len(set(ranked[:k]) & targets) / len(targets))
        index = next((i for i, ref in enumerate(ranked, 1) if ref in targets), None)
        reciprocal.append(1 / index if index else 0.0)
    no_result = len(relevance) - nonempty
    return {
        f"recall_at_{k}": sum(recall) / nonempty if nonempty else None,
        "mrr": sum(reciprocal) / nonempty if nonempty else None,
        "judged_queries": nonempty, "no_result_queries": no_result,
        "no_result_false_response_rate": answered_without_match / no_result if no_result else None,
    }
