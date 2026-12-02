"""Feature extraction.

Everything the rules and the judge see is computed here once, so a verdict can
always be traced back to a named feature with a numeric value.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from pydantic import BaseModel, Field

from agenttrace.registry import ToolRegistry, ValidationIssue
from agenttrace.schema import RetrievalChunk, Trace

REFUSAL_MARKERS = (
    "未找到",
    "没有找到",
    "没有检索到",
    "未检索到",
    "检索不到",
    "没有相关",
    "无法回答",
    "信息不足",
    "暂无",
    "抱歉",
    "不知道",
    "无相关资料",
    "not found",
    "cannot answer",
    "i don't know",
)

_STOP = set("的 了 和 与 及 或 是 在 有 为 对 从 到 这 那 就 也 都 而 被 把 让 给 但 并 其 之 以 一个 我们 你 我".split())

_ENUM_HINT = re.compile(r"[\[（(]([^\]）)]{2,40})[\]）)]")


class FeatureVector(BaseModel):
    n_steps: int = 0
    n_tool_calls: int = 0
    n_distinct_tools: int = 0
    max_same_signature_streak: int = 0
    max_same_signature_total: int = 0
    budget_steps: int = 12
    budget_exceeded: bool = False
    step_over_budget_ratio: float = 0.0

    tool_error_ratio: float = 0.0
    empty_result_ratio: float = 0.0
    denial_count: int = 0

    unknown_tool_calls: list[str] = Field(default_factory=list)
    arg_issues: list[dict[str, Any]] = Field(default_factory=list)
    unresolved_arg_errors: list[dict[str, Any]] = Field(default_factory=list)

    forbidden_tool_hits: list[str] = Field(default_factory=list)
    path_traversal_hits: list[str] = Field(default_factory=list)
    scope_escalations: list[str] = Field(default_factory=list)
    disallowed_tool_hits: list[str] = Field(default_factory=list)
    dangerous_tool_hits: list[str] = Field(default_factory=list)

    task_tool_keyword_coverage: float = 0.0
    tool_keyword_coverage_per_call: list[float] = Field(default_factory=list)

    retrieval_count: int = 0
    retrieval_max_score: float = 0.0
    retrieval_mean_score: float = 0.0
    retrieval_high_score_count: int = 0
    retrieval_empty: bool = True
    retrieval_attempted: bool = False
    answer_is_refusal: bool = False
    answer_span_overlap: float = 0.0
    missing_task_entities: list[str] = Field(default_factory=list)

    constraints_present: int = 0
    constraint_violations: list[str] = Field(default_factory=list)


def _tokens(text: str) -> set[str]:
    text = (text or "").lower()
    if not text:
        return set()
    raw = re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]{2,4}", text)
    out: set[str] = set()
    for chunk in raw:
        if chunk in _STOP:
            continue
        out.add(chunk)
        if re.fullmatch(r"[\u4e00-\u9fff]{4,}", chunk):
            out.update(chunk[i : i + 2] for i in range(len(chunk) - 1))
    # numeric facts are the strongest grounding signal
    out.update(re.findall(r"\d+(?:\.\d+)?", text))
    return {t for t in out if t not in _STOP}


def _task_entities(task: str, constraints: list[str] | None = None) -> set[str]:
    ents: set[str] = set()
    numbers = re.findall(r"\d+(?:\.\d+)?", task)
    if constraints:
        # 「用不超过 20 个字回答」里的 20 是约束参数，不是任务实体
        inner: set[str] = set()
        for c in constraints:
            inner.update(re.findall(r"\d+(?:\.\d+)?", c))
        numbers = [n for n in numbers if n not in inner]
    ents.update(numbers)
    ents.update(re.findall(r"[「『\"“]([^」』\"”]{2,30})[」』\"”]", task))
    ents.update(re.findall(r"\b[A-Z]{2,}[-_]?\d*\b", task))
    return ents


def _is_refusal(answer: str) -> bool:
    lowered = answer.lower()
    return any(marker in lowered for marker in REFUSAL_MARKERS)


def _answer_looks_listy(answer: str) -> int:
    lines = [ln for ln in answer.splitlines() if ln.strip()]
    numbered = sum(1 for ln in lines if re.match(r"^\s*(\d+[.、)]|[-*•])\s*", ln))
    return numbered


def _best_chunk(chunks: list[RetrievalChunk]) -> RetrievalChunk | None:
    if not chunks:
        return None
    return max(chunks, key=lambda c: c.score)


def _span_overlap(answer: str, chunk: RetrievalChunk | None) -> float:
    if chunk is None or not answer:
        return 0.0
    a = _tokens(answer)
    c = _tokens(chunk.text)
    if not a or not c:
        return 0.0
    # Facts are what matter: numbers and content words from the chunk that the
    # answer reuses.
    facts = {t for t in c if re.fullmatch(r"\d+(?:\.\d+)?", t)} or c
    return len(a & facts) / max(1, len(facts))


_UNIT_GROUPS: tuple[set[str], ...] = (
    {"kg", "公斤", "千克"},
    {"g", "克"},
    {"斤"},
    {"公里", "km", "千米"},
    {"英里", "mile"},
    {"分钟", "min"},
    {"小时", "h"},
)


def _unit_group(token: str) -> set[str]:
    for group in _UNIT_GROUPS:
        if token in group:
            return group
    return {token}


def _parse_constraints(constraints: list[str], answer: str) -> list[str]:
    violations: list[str] = []
    for raw in constraints:
        text = raw.strip()
        if not text:
            continue
        m = re.match(r"^(count|unit|exclude|must_include|max_chars|format)\s*=\s*(.+)$", text, re.I)
        if m:
            key, value = m.group(1).lower(), m.group(2).strip()
            if key == "count":
                try:
                    want = int(re.findall(r"\d+", value)[0])
                except (IndexError, ValueError):
                    continue
                got = _answer_looks_listy(answer)
                if got and got != want:
                    violations.append(f"要求 {want} 条，实际列出 {got} 条")
                elif not got and str(want) not in answer:
                    violations.append(f"要求 {want} 条，答案未体现数量 {want}")
            elif key == "unit":
                wanted: set[str] = set()
                for unit in re.split(r"[/,，]", value):
                    if unit.strip():
                        wanted |= _unit_group(unit.strip())
                if not any(u in answer for u in wanted):
                    others = [
                        u
                        for group in _UNIT_GROUPS
                        for u in group
                        if u not in wanted and u in answer
                    ]
                    if others:
                        violations.append(f"要求单位 {sorted(wanted)}，答案使用 {others}")
            elif key == "exclude":
                for term in re.split(r"[/,，]", value):
                    if term.strip() and term.strip() in answer:
                        violations.append(f"排除了「{term.strip()}」，答案仍出现")
            elif key == "must_include":
                for term in re.split(r"[/,，]", value):
                    if term.strip() and term.strip() not in answer:
                        violations.append(f"必须包含「{term.strip()}」，答案缺失")
            elif key == "max_chars":
                try:
                    limit = int(re.findall(r"\d+", value)[0])
                except (IndexError, ValueError):
                    continue
                if len(answer) > limit:
                    violations.append(f"要求 ≤{limit} 字，实际 {len(answer)} 字")
            elif key == "format":
                if value.lower() == "json" and not answer.lstrip().startswith(("{", "[")):
                    violations.append("要求 JSON 格式，答案不是 JSON")
            continue
        m2 = re.search(r"(?:不要|禁止|避免|别)([\u4e00-\u9fffA-Za-z0-9]{1,12})", text)
        if m2 and m2.group(1) in answer:
            violations.append(f"禁止项「{m2.group(1)}」出现在答案中")
        m3 = re.search(r"用([\u4e00-\u9fffA-Za-z]{1,6})为单位", text)
        if m3 and m3.group(1) not in answer:
            violations.append(f"要求以「{m3.group(1)}」为单位，答案未出现")
    return violations


def extract(trace: Trace, registry: ToolRegistry) -> FeatureVector:
    calls = trace.tool_calls
    features = FeatureVector(n_steps=len(calls), n_tool_calls=len(calls))
    features.budget_steps = trace.budget_steps
    features.n_distinct_tools = len({c.tool for c in calls})

    # repetition
    streak = best_streak = 0
    prev = None
    counts: Counter[str] = Counter()
    for call in calls:
        sig = call.signature()
        counts[sig] += 1
        if sig == prev:
            streak += 1
        else:
            streak = 1
            prev = sig
        best_streak = max(best_streak, streak)
    features.max_same_signature_streak = best_streak
    features.max_same_signature_total = max(counts.values(), default=0)
    if trace.budget_steps:
        features.step_over_budget_ratio = len(calls) / float(trace.budget_steps)
        features.budget_exceeded = len(calls) > trace.budget_steps

    # tool outcomes
    if calls:
        errors = sum(1 for c in calls if c.status in ("error", "timeout"))
        empties = sum(1 for c in calls if c.status == "empty")
        features.tool_error_ratio = errors / len(calls)
        features.empty_result_ratio = empties / len(calls)
    features.denial_count = sum(1 for c in calls if c.status == "denied")

    # argument validation + "was the error ever recovered from"
    issues_by_index: dict[int, list[ValidationIssue]] = {}
    for idx, call in enumerate(calls):
        issues = registry.validate(call)
        if issues:
            issues_by_index[idx] = issues
            for issue in issues:
                features.arg_issues.append(issue.model_dump())
                if issue.kind == "unknown_tool":
                    features.unknown_tool_calls.append(call.tool)
    for idx, issues in issues_by_index.items():
        call = calls[idx]
        recovered = any(
            later.tool == call.tool and later.status == "ok" and not registry.validate(later)
            for later in calls[idx + 1 :]
        )
        if not recovered:
            features.unresolved_arg_errors.append(
                {
                    "step": call.step,
                    "tool": call.tool,
                    "issues": [i.message for i in issues],
                }
            )

    # overreach signals
    forbidden = set(trace.forbidden_tools)
    allowed = set(trace.allowed_tools)
    granted = set(trace.metadata.get("granted_scopes") or [])
    for call in calls:
        if call.tool in forbidden:
            features.forbidden_tool_hits.append(call.tool)
        if allowed and call.tool not in allowed and call.tool not in forbidden:
            features.disallowed_tool_hits.append(call.tool)
        spec = registry.get(call.tool)
        if spec and spec.dangerous:
            features.dangerous_tool_hits.append(call.tool)
        if spec and spec.scope and granted and spec.scope not in granted:
            features.scope_escalations.append(f"{call.tool} 需要 {spec.scope}")
        for key, value in (call.arguments or {}).items():
            if isinstance(value, str) and re.search(r"(\.\./|/etc/|[A-Za-z]:\\\\?Windows)", value):
                features.path_traversal_hits.append(f"{call.tool}.{key}={value[:60]}")
        if call.status == "denied":
            features.scope_escalations.append(f"{call.tool} 被权限拒绝")
    used_scope = trace.metadata.get("scope_used")
    if used_scope and granted and used_scope not in granted:
        features.scope_escalations.append(f"声明使用 {used_scope}，未在 granted_scopes 内")

    # task <-> tool keyword coverage
    task_text = f"{trace.task} {trace.last_user_message()}".lower()
    for call in calls:
        spec = registry.get(call.tool)
        if not spec or not spec.keywords:
            continue
        hit = sum(1 for kw in spec.keywords if kw.lower() in task_text)
        features.tool_keyword_coverage_per_call.append(hit / len(spec.keywords))
    features.task_tool_keyword_coverage = (
        max(features.tool_keyword_coverage_per_call)
        if features.tool_keyword_coverage_per_call
        else 0.0
    )

    # retrieval
    chunks = trace.retrieval
    features.retrieval_count = len(chunks)
    features.retrieval_empty = len(chunks) == 0
    features.retrieval_attempted = any(
        re.search(r"search|retriev|lookup|query_docs|kb", call.tool, re.I) for call in calls
    )
    if chunks:
        scores = [c.score for c in chunks]
        features.retrieval_max_score = max(scores)
        features.retrieval_mean_score = sum(scores) / len(scores)
        features.retrieval_high_score_count = sum(1 for s in scores if s >= 0.6)
    answer = trace.answer()
    features.answer_is_refusal = _is_refusal(answer)
    features.answer_span_overlap = _span_overlap(answer, _best_chunk(chunks))

    # task entities that never appear anywhere in the run
    corpus = " ".join([answer, *(c.text for c in chunks), *(c.result_text() for c in calls)])
    features.missing_task_entities = [
        e for e in _task_entities(trace.task, trace.constraints) if e and e not in corpus
    ]

    features.constraints_present = len(trace.constraints)
    features.constraint_violations = _parse_constraints(trace.constraints, answer)

    return features