"""Calibration: per-class F1, confusion matrix, and Cohen's kappa.

The judge is only trusted inside its own responsibility region — traces where the
rule layer abstained.  Kappa is therefore computed on that subset and reported
with the subset size, never on the whole dataset where the deterministic classes
would dominate and inflate agreement.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from typing import Any

from sklearn.metrics import cohen_kappa_score, precision_recall_fscore_support

from agenttrace.classify import Diagnoser
from agenttrace.schema import FAILURE_MODES, Annotation, Classification, FailureMode, Trace

KAPPA_THRESHOLD = 0.6


def cohen_kappa(y_true: list[str], y_pred: list[str]) -> float:
    """Cohen's kappa 的公开入口，便于外部只算一致性而不跑整套评测。"""
    if not y_true or len(y_true) != len(y_pred):
        return 0.0
    return float(cohen_kappa_score(y_true, y_pred))


def wilson_ci(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n <= 0:
        return (0.0, 1.0)
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - margin), min(1.0, centre + margin))


def _pred(classification: Classification) -> FailureMode:
    return classification.mode or FailureMode.PASS


def _per_class(
    pairs: list[tuple[FailureMode, FailureMode]],
) -> dict[str, dict[str, float | int]]:
    labels = list(FAILURE_MODES) + [FailureMode.PASS]
    y_true = [g.value for g, _ in pairs]
    y_pred = [p.value for _, p in pairs]
    precision, recall, f1, support = precision_recall_fscore_support(
        y_true, y_pred, labels=[m.value for m in labels], zero_division=0
    )
    out: dict[str, dict[str, float | int]] = {}
    for i, mode in enumerate(labels):
        out[mode.value] = {
            "support": int(support[i]),
            "precision": round(float(precision[i]), 4),
            "recall": round(float(recall[i]), 4),
            "f1": round(float(f1[i]), 4),
        }
    return out


def _confusion(pairs: list[tuple[FailureMode, FailureMode]]) -> dict[str, dict[str, int]]:
    table: dict[str, dict[str, int]] = defaultdict(lambda: Counter())
    for gold, pred in pairs:
        table[gold.value][pred.value] += 1
    return {k: dict(v) for k, v in sorted(table.items())}


def evaluate(
    traces: list[Trace],
    annotations: dict[str, Annotation],
    diagnoser: Diagnoser,
    kappa_threshold: float = KAPPA_THRESHOLD,
) -> dict[str, Any]:
    by_id = {t.trace_id: t for t in traces}
    results: list[Classification] = []
    pairs: list[tuple[FailureMode, FailureMode]] = []
    judge_pairs: list[tuple[FailureMode, FailureMode]] = []
    errors: list[dict[str, Any]] = []

    for trace_id, ann in annotations.items():
        trace = by_id.get(trace_id)
        if trace is None:
            continue
        result = diagnoser.diagnose(trace)
        results.append(result)
        pairs.append((ann.gold, _pred(result)))
        if result.source != "rule":
            judge_pairs.append((ann.gold, _pred(result)))
        if ann.gold != _pred(result):
            errors.append(
                {
                    "trace_id": trace_id,
                    "gold": ann.gold.value,
                    "pred": _pred(result).value,
                    "source": result.source,
                    "confidence": round(result.confidence, 3),
                    "rationale": result.rationale[:160],
                }
            )

    per_class = _per_class(pairs)
    f1_seven = [per_class[m.value]["f1"] for m in FAILURE_MODES]
    macro_f1 = round(sum(f1_seven) / len(f1_seven), 4)
    accuracy = round(sum(1 for g, p in pairs if g == p) / len(pairs), 4) if pairs else 0.0
    covered = sum(1 for m in FAILURE_MODES if per_class[m.value]["f1"] >= 0.7)

    judge_metrics: dict[str, Any] = {
        "backend": getattr(diagnoser.judge, "name", "unknown"),
        "scope_n": len(judge_pairs),
        "kappa": None,
        "kappa_per_class": {},
        "reference_only": [],
        "agreement": None,
    }
    if len(judge_pairs) >= 2 and len({g for g, _ in judge_pairs}) > 1:
        y_true = [g.value for g, _ in judge_pairs]
        y_pred = [p.value for _, p in judge_pairs]
        kappa = float(cohen_kappa_score(y_true, y_pred))
        judge_metrics["kappa"] = round(kappa, 4)
        judge_metrics["agreement"] = round(
            sum(1 for g, p in judge_pairs if g == p) / len(judge_pairs), 4
        )
        present = sorted({g for g, _ in judge_pairs} | {p for _, p in judge_pairs})
        for mode in present:
            binary_true = [1 if g == mode else 0 for g, _ in judge_pairs]
            binary_pred = [1 if p == mode else 0 for _, p in judge_pairs]
            if len(set(binary_true)) < 2 or len(set(binary_pred)) < 2:
                judge_metrics["kappa_per_class"][mode.value] = {
                    "kappa": None,
                    "note": "正类在 judge 域内为常量，kappa 无定义",
                }
                continue
            value = float(cohen_kappa_score(binary_true, binary_pred))
            judge_metrics["kappa_per_class"][mode.value] = {
                "kappa": round(value, 4),
                "support": sum(binary_true),
                "failure_mode": mode in FAILURE_MODES,
                "reference_only": mode in FAILURE_MODES and value < kappa_threshold,
            }
            if mode in FAILURE_MODES and value < kappa_threshold:
                judge_metrics["reference_only"].append(mode.value)

    return {
        "dataset": {
            "n": len(pairs),
            "n_failures": sum(1 for g, _ in pairs if g is not FailureMode.PASS),
            "n_pass": sum(1 for g, _ in pairs if g is FailureMode.PASS),
        },
        "accuracy": accuracy,
        "macro_f1_seven": macro_f1,
        "classes_at_or_above_0_7": covered,
        "acceptance": {
            "threshold": 0.7,
            "required_classes": 5,
            "passed": covered >= 5,
        },
        "per_class": per_class,
        "confusion": _confusion(pairs),
        "coverage": diagnoser.coverage(),
        "degraded_reason": diagnoser.degraded_reason,
        "judge": judge_metrics,
        "errors": errors[:40],
        "note": (
            "per_class 覆盖七类 + pass；macro_f1_seven 只对七类取平均；"
            "kappa 只在规则层弃权的子集上计算。"
        ),
    }