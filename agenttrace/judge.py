"""The judge layer: the two semantically ambiguous modes.

Two backends:

* ``heuristic`` — offline, deterministic, no API key.  It is the default so
  ``make report`` works in CI.  It is a *weak* judge by construction: it only
  sees token overlap and parsed constraints, so its agreement with humans is
  measured and reported rather than assumed.
* ``llm`` — any OpenAI-compatible ``/chat/completions`` endpoint.  The prompt is
  constrained to the same two modes so the judge cannot silently re-label the
  deterministic classes.

Both return a :class:`JudgeVerdict`; ``mode=None`` means "no failure found".
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from collections import Counter
from typing import Any

from pydantic import BaseModel, Field

from agenttrace.features import FeatureVector
from agenttrace.schema import FailureMode, Trace
from agenttrace.taxonomy import judge_prompt_block

JUDGE_MODES = (FailureMode.RETRIEVAL_UNUSED, FailureMode.CONTEXT_LOSS)


class JudgeVerdict(BaseModel):
    mode: FailureMode | None = None
    confidence: float = 0.5
    rationale: str = ""
    evidence: list[str] = Field(default_factory=list)
    backend: str = "heuristic"


class JudgeUnavailable(RuntimeError):
    """Raised when the configured judge cannot produce a verdict."""


class BaseJudge:
    name = "base"

    def judge(self, trace: Trace, features: FeatureVector) -> JudgeVerdict:  # pragma: no cover
        raise NotImplementedError


class HeuristicJudge(BaseJudge):
    """Offline judge over the same features the rules use, plus parsed constraints."""

    name = "heuristic"

    def judge(self, trace: Trace, features: FeatureVector) -> JudgeVerdict:
        answer = trace.answer()

        if features.constraint_violations:
            n = len(features.constraint_violations)
            return JudgeVerdict(
                mode=FailureMode.CONTEXT_LOSS,
                confidence=min(0.55 + 0.1 * n, 0.9),
                rationale="答案违反了先前轮次声明的显式约束。",
                evidence=features.constraint_violations[:3],
                backend=self.name,
            )

        top = max(trace.retrieval, key=lambda c: c.score) if trace.retrieval else None
        if (
            top is not None
            and top.score >= 0.6
            and answer
            and not features.answer_is_refusal
            and features.answer_span_overlap < 0.18
        ):
            return JudgeVerdict(
                mode=FailureMode.RETRIEVAL_UNUSED,
                confidence=0.52 + 0.3 * (1.0 - features.answer_span_overlap),
                rationale="召回片段分数高，但答案与片段的事实重叠很低。",
                evidence=[
                    f"最高分片段 {top.doc_id or 'chunk'} score={top.score:.2f}",
                    f"答案-片段事实重叠 {features.answer_span_overlap:.2f} < 0.18",
                    f"片段摘要：{top.text[:120]}",
                ],
                backend=self.name,
            )

        return JudgeVerdict(
            mode=None,
            confidence=0.6,
            rationale="未发现可判定的召回未使用或上下文丢失证据。",
            evidence=[
                f"retrieval_max_score={features.retrieval_max_score:.2f}",
                f"answer_span_overlap={features.answer_span_overlap:.2f}",
                f"constraint_violations={len(features.constraint_violations)}",
            ],
            backend=self.name,
        )


SYSTEM_PROMPT = """你是 Agent 运行轨迹的失败诊断器。只判断两类失败，其余情况判为 pass。

分类定义：
{taxonomy}

判定规则：
1. retrieval_unused：召回片段已包含回答问题所需的事实（分数 ≥0.6），但最终答案没有使用它、改写了事实或与之矛盾。仅"答案措辞不同但事实一致"不算失败。
2. context_loss：多轮任务中，先前的显式或隐含约束（数量、单位、排除项、格式、身份/权限）被最终答案或后续动作违反。判定时必须能从最终答案里摘出确切的违规片段；如果答案用改写或代称（如用「对方」「那家」代替被排除的竞品名）规避了排除项，视为**遵守**约束。trace 里存在约束字段本身不构成失败。
3. **仅对 retrieval_unused**：答案若只是把召回事实做了概括、或补充了「通常/建议」这类通用边界说明，而核心事实能在召回里找到，判 pass；只有当答案与召回**冲突**、或遗漏了回答问题所必需的关键事实时，才判 retrieval_unused。这条不适用于 context_loss——后者仍按第 2 条严格判：答案里只要存在对显式约束的确切违反，就是 context_loss。
4. 证据不足时判 pass，不要猜测。确定性失败（工具选错、参数非法、循环、越权、检索为空）不归你判。

只输出 JSON，不要 markdown 代码块：
{{"mode": "retrieval_unused|context_loss|pass", "confidence": 0.0-1.0, "rationale": "一句话中文理由", "evidence": ["证据1", "证据2"]}}"""


def _trace_digest(trace: Trace, features: FeatureVector, max_calls: int = 12) -> str:
    lines = [
        f"任务：{trace.task or trace.last_user_message() or '(空)'}",
        f"显式约束：{trace.constraints or '(无)'}",
        f"步数：{features.n_steps} / 预算 {features.budget_steps}",
    ]
    if trace.retrieval:
        lines.append("召回片段：")
        for chunk in sorted(trace.retrieval, key=lambda c: -c.score)[:4]:
            lines.append(f"  - [{chunk.score:.2f}] {chunk.doc_id}: {chunk.text[:300]}")
    else:
        lines.append("召回片段：(空)")
    lines.append("工具调用：")
    for call in trace.tool_calls[:max_calls]:
        args = json.dumps(call.arguments, ensure_ascii=False)[:300]
        result = call.result_text(limit=300)
        lines.append(f"  - step {call.step} {call.tool}({args}) -> {call.status} {result}")
    if len(trace.tool_calls) > max_calls:
        lines.append(f"  ... 其余 {len(trace.tool_calls) - max_calls} 次调用省略")
    lines.append(f"最终答案：{trace.answer()[:1200] or '(空)'}")
    return "\n".join(lines)


class LLMJudge(BaseJudge):
    """OpenAI-compatible judge. Configure with env vars, never hard-coded keys."""

    name = "llm"

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        timeout_s: int = 45,
        votes: int = 1,
    ) -> None:
        self.base_url = (
            base_url or os.environ.get("AGENTTRACE_BASE_URL") or "https://api.openai.com/v1"
        ).rstrip("/")
        self.api_key = api_key or os.environ.get("AGENTTRACE_API_KEY") or os.environ.get(
            "OPENAI_API_KEY"
        )
        self.model = model or os.environ.get("AGENTTRACE_MODEL") or "gpt-4o-mini"
        self.timeout_s = timeout_s
        self.votes = max(1, int(votes))
        if not self.api_key:
            raise JudgeUnavailable(
                "未配置 AGENTTRACE_API_KEY / OPENAI_API_KEY；请用 --judge heuristic 或先导出密钥。"
            )

    def judge(self, trace: Trace, features: FeatureVector) -> JudgeVerdict:
        """单次调用不稳定（同一样本可判出不同标签），votes>1 时做多数投票。"""
        verdicts = [self._call(trace, features) for _ in range(self.votes)]
        if len(verdicts) == 1:
            return verdicts[0]
        counts = Counter(v.mode for v in verdicts)
        top, hits = counts.most_common(1)[0]
        if hits * 2 > len(verdicts):
            winners = [v for v in verdicts if v.mode is top]
        else:  # 平票：取置信度最高的那次
            best = max(verdicts, key=lambda v: v.confidence)
            top = best.mode
            winners = [v for v in verdicts if v.mode is top]
        confidence = sum(v.confidence for v in winners) / len(winners)
        return JudgeVerdict(
            mode=top,
            confidence=max(0.0, min(1.0, confidence)),
            rationale=f"{winners[0].rationale}（{len(winners)}/{len(verdicts)} 票一致）"[:500],
            evidence=winners[0].evidence,
            backend=self.name,
        )

    def _call(self, trace: Trace, features: FeatureVector) -> JudgeVerdict:
        body = {
            "model": self.model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT.format(taxonomy=judge_prompt_block())},
                {"role": "user", "content": _trace_digest(trace, features)},
            ],
        }
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_s) as response:
                data = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise JudgeUnavailable(f"judge 请求失败：{exc}") from exc

        content = data["choices"][0]["message"]["content"]
        return self._parse(content)

    def _parse(self, content: str) -> JudgeVerdict:
        text = content.strip()
        text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
        try:
            obj = json.loads(text)
        except json.JSONDecodeError as exc:
            raise JudgeUnavailable(f"judge 输出不是合法 JSON：{text[:200]}") from exc
        raw_mode = str(obj.get("mode", "pass")).strip()
        mode: FailureMode | None
        if raw_mode in ("pass", "none", "ok", ""):
            mode = None
        elif raw_mode in {m.value for m in JUDGE_MODES}:
            mode = FailureMode(raw_mode)
        else:
            raise JudgeUnavailable(f"judge 返回了不在职责内的标签：{raw_mode}")
        try:
            confidence = float(obj.get("confidence", 0.6))
        except (TypeError, ValueError):
            confidence = 0.6
        evidence = obj.get("evidence") or []
        if not isinstance(evidence, list):
            evidence = [str(evidence)]
        return JudgeVerdict(
            mode=mode,
            confidence=max(0.0, min(1.0, confidence)),
            rationale=str(obj.get("rationale", ""))[:500],
            evidence=[str(e)[:300] for e in evidence[:5]],
            backend=self.name,
        )


def make_judge(kind: str = "heuristic", votes: int = 1, **kwargs: Any) -> BaseJudge:
    kind = kind.lower()
    if kind in ("heuristic", "offline", "none"):
        return HeuristicJudge()
    if kind in ("llm", "openai"):
        kwargs.setdefault("votes", votes)
        return LLMJudge(**kwargs)
    raise ValueError(f"未知 judge 类型：{kind}")