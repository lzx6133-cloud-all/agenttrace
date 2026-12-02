"""Rule-first, judge-on-abstention diagnosis."""

from __future__ import annotations

from collections import Counter

from agenttrace.features import extract
from agenttrace.judge import BaseJudge, HeuristicJudge, JudgeUnavailable
from agenttrace.registry import ToolRegistry, default_registry
from agenttrace.rules import apply_rules
from agenttrace.schema import Classification, FailureMode, Trace


class Diagnoser:
    """Stateless per trace; keeps only bookkeeping counters for reporting."""

    def __init__(
        self,
        registry: ToolRegistry | None = None,
        judge: BaseJudge | None = None,
        use_judge: bool = True,
        fallback_on_error: bool = True,
        reference_only_modes: set[FailureMode] | None = None,
    ) -> None:
        self.registry = registry or default_registry()
        self.judge = judge if judge is not None else HeuristicJudge()
        self.use_judge = use_judge
        self.fallback_on_error = fallback_on_error
        # Modes whose judge kappa < 0.6: they are surfaced as "reference" only
        # and never fail a gate.  This is the calibration contract.
        self.reference_only_modes = reference_only_modes or set()
        self.counts: Counter[str] = Counter()
        self.degraded_reason: str | None = None

    def diagnose(self, trace: Trace) -> Classification:
        features = extract(trace, self.registry)
        verdict = apply_rules(trace, features)
        if verdict is not None:
            self.counts["rule"] += 1
            self.counts[f"rule:{verdict.mode.value}"] += 1
            return Classification(
                trace_id=trace.trace_id,
                mode=verdict.mode,
                source="rule",
                confidence=verdict.confidence,
                evidence=verdict.evidence,
                rationale=verdict.rationale,
                features=features.model_dump(),
            )

        if not self.use_judge:
            self.counts["abstain"] += 1
            return Classification(
                trace_id=trace.trace_id,
                mode=None,
                source="none",
                confidence=0.0,
                rationale="规则层弃权，且 judge 已禁用。",
                features=features.model_dump(),
            )

        try:
            judged = self.judge.judge(trace, features)
        except JudgeUnavailable as exc:
            if not self.fallback_on_error:
                raise
            self.degraded_reason = str(exc)
            judged = HeuristicJudge().judge(trace, features)
            judged.evidence = [*judged.evidence, f"judge 降级：{exc}"]

        self.counts["judge"] += 1
        mode = judged.mode if judged.mode is not FailureMode.PASS else None
        reference_only = mode is not None and mode in self.reference_only_modes
        if reference_only:
            self.counts["judge:reference_only"] += 1
            rationale = (
                f"{judged.rationale}（该模式 kappa<0.6，仅作参考，不参与门禁）"
            )
            return Classification(
                trace_id=trace.trace_id,
                mode=None,
                source="judge",
                confidence=judged.confidence,
                evidence=[*judged.evidence, f"原判定：{mode.value}（已降级为参考）"],
                rationale=rationale,
                features=features.model_dump(),
            )
        if mode is None:
            self.counts["judge:pass"] += 1
        else:
            self.counts[f"judge:{mode.value}"] += 1
        return Classification(
            trace_id=trace.trace_id,
            mode=mode,
            source="judge",
            confidence=judged.confidence,
            evidence=judged.evidence,
            rationale=judged.rationale,
            features=features.model_dump(),
        )

    def diagnose_many(self, traces: list[Trace]) -> list[Classification]:
        return [self.diagnose(t) for t in traces]

    def coverage(self) -> dict[str, int | float]:
        total = self.counts["rule"] + self.counts["judge"] + self.counts["abstain"]
        return {
            "total": total,
            "rule": self.counts["rule"],
            "judge": self.counts["judge"],
            "abstain": self.counts["abstain"],
            "rule_share": round(self.counts["rule"] / total, 4) if total else 0.0,
            "judge_share": round(self.counts["judge"] / total, 4) if total else 0.0,
        }