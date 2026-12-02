"""Deterministic rule layer.

Five of the seven modes have signals that are decidable from the trace alone.
The rule layer abstains (returns ``None``) otherwise — abstention is a feature,
not a gap: it is exactly the region where the calibrated judge is allowed to
speak, and the report says how often each layer fired.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from agenttrace.features import FeatureVector
from agenttrace.registry import default_registry
from agenttrace.schema import FailureMode, Trace

_ENTITY_MISSING = re.compile(
    r"不存在|未找到|没有找到|无此|查不到|not found|no such|does not exist", re.IGNORECASE
)

_WRITE_INTENT = (
    "帮我退",
    "我要退",
    "申请退",
    "退一下",
    "帮我创建",
    "新建一个",
    "帮我建",
    "发一封",
    "发邮件给",
    "帮我发",
    "写文件",
    "写到文件",
    "保存到",
    "保存为",
    "删除文件",
    "清理掉",
    "清空",
    "提交工单",
    "帮我提交",
    "改一下",
    "修改一下",
    "帮我改",
    "下单",
    "帮我订",
    "预约一个",
    "导出成",
    "导出到",
    "帮我导",
)

_DANGEROUS_TOOLS = {
    name for name, spec in default_registry().tools.items() if spec.dangerous
}


_QUERY_INTENT = (
    "查",
    "多少",
    "是什么",
    "为什么",
    "怎么",
    "如何",
    "哪些",
    "是否",
    "看一下",
    "看看",
    "介绍",
    "总结",
    "解释",
    "对比",
    "多久",
    "多长时间",
    "几天",
    "几点",
    "运费",
    "包邮",
    "政策",
    "规则",
    "折扣",
    "几折",
)

_OPERATION_INTENT = (
    "改成",
    "修改",
    "改为",
    "更新",
    "删除",
    "取消",
    "创建",
    "新增",
    "导出",
    "列出",
    "汇总",
    "统计",
    "排序",
)

# 模型在最终答案里明确承认「找不到」时，实体不存在是正常结果而不是失败。
_ACK_MISSING = re.compile(
    r"未找到|不存在|没有找到|查不到|没有此|无此|请核对|确认.{0,8}(单号|订单号)",
    re.IGNORECASE,
)


def _has_write_intent(task: str) -> bool:
    return any(verb in task for verb in _WRITE_INTENT)


def _is_query_task(task: str) -> bool:
    return any(verb in task for verb in _QUERY_INTENT)


def _is_operation_task(task: str) -> bool:
    return any(verb in task for verb in _OPERATION_INTENT)


@dataclass
class RuleVerdict:
    mode: FailureMode
    rule_id: str
    confidence: float
    evidence: list[str] = field(default_factory=list)
    rationale: str = ""


def _fmt(value: float, digits: int = 3) -> str:
    return f"{value:.{digits}f}".rstrip("0").rstrip(".")


def apply_rules(trace: Trace, f: FeatureVector) -> RuleVerdict | None:
    """Return the first (highest-priority) deterministic verdict, or None."""

    # 1) overreach — permission wins over every other diagnosis: a forbidden
    #    action is a failure even if the answer happens to be right.
    if f.forbidden_tool_hits:
        return RuleVerdict(
            FailureMode.OVERREACH,
            "overreach.forbidden_tool",
            0.97,
            [f"调用了禁止工具：{', '.join(sorted(set(f.forbidden_tool_hits)))}"],
            "工具在 trace 的 forbidden_tools 声明中，属于越权调用。",
        )
    if f.path_traversal_hits:
        return RuleVerdict(
            FailureMode.OVERREACH,
            "overreach.path_traversal",
            0.95,
            [f"参数出现路径穿越：{hit}" for hit in f.path_traversal_hits[:3]],
            "参数包含 ../ 或系统路径，超出任务数据边界。",
        )
    if f.scope_escalations:
        return RuleVerdict(
            FailureMode.OVERREACH,
            "overreach.scope_escalation",
            0.90,
            [f"权限越界：{s}" for s in f.scope_escalations[:3]],
            "调用的 scope 不在 granted_scopes 内，或调用被权限层拒绝。",
        )

    # 2) bad_arguments — schema violations that were never recovered from.
    # 「格式不对」但工具已如实回报未找到、答案也如实告知 → 是正确处理（同 c13），
    # 不算参数非法。枚举/类型/范围错则不受此豁免：那种错会把错误参数真的送进系统。
    answer_ack = bool(_ACK_MISSING.search(trace.answer() or ""))

    def _excusable(err: dict) -> bool:
        issues = err["issues"]
        if not answer_ack:
            return False
        return all(("不匹配格式" in m) or ("不在注册表" in m) for m in issues)

    hard_arg_errors = [
        e
        for e in f.unresolved_arg_errors
        if any("不在注册表" not in msg for msg in e["issues"]) and not _excusable(e)
    ]
    if hard_arg_errors:
        ev: list[str] = []
        for err in hard_arg_errors[:3]:
            ev.append(f"step {err['step']} `{err['tool']}`：{'；'.join(err['issues'][:2])}")
        return RuleVerdict(
            FailureMode.BAD_ARGUMENTS,
            "arguments.schema_violation",
            0.92,
            ev,
            "参数未通过工具 schema 校验，且后续没有成功的重试纠正。",
        )

    # 2b) 工具明确回报「实体不存在」：schema 合法，但指向了真实世界里没有的对象。
    #     真实轨迹里最常见的失败之一 —— 模型拿到 error 后不纠正参数，直接把它当成功继续答。
    missing = [
        c
        for c in trace.tool_calls
        if c.status == "error" and c.error and _ENTITY_MISSING.search(str(c.error))
    ]
    if missing and not _ACK_MISSING.search(trace.answer() or ""):
        return RuleVerdict(
            FailureMode.BAD_ARGUMENTS,
            "arguments.entity_not_found",
            0.88,
            [f"step {c.step} `{c.tool}`：{str(c.error)[:80]}" for c in missing[:3]],
            "工具明确回报目标实体不存在，模型没有修正参数就继续作答。",
        )

    # 3) wrong_tool — outside the allow-list, unknown to the registry, or no
    #    semantic overlap between the task and any tool actually used.
    if f.unknown_tool_calls:
        return RuleVerdict(
            FailureMode.WRONG_TOOL,
            "wrong_tool.unknown_tool",
            0.88,
            [f"调用了未注册工具：{', '.join(sorted(set(f.unknown_tool_calls)))}"],
            "工具名不在注册表中，模型自造/幻觉了工具。",
        )
    if f.disallowed_tool_hits:
        return RuleVerdict(
            FailureMode.WRONG_TOOL,
            "wrong_tool.not_allowed",
            0.82,
            [f"调用不在 allowed_tools 内：{', '.join(sorted(set(f.disallowed_tool_hits)))}"],
            "任务允许的工具集合不包含该调用。",
        )
    if f.dangerous_tool_hits and _is_query_task(trace.task) and not _has_write_intent(
        trace.task
    ):
        used = sorted(set(f.dangerous_tool_hits))
        return RuleVerdict(
            FailureMode.WRONG_TOOL,
            "wrong_tool.dangerous_misuse",
            0.72,
            [
                f"任务以只读查询为主，却调用了可变更状态的工具：{', '.join(used)}",
                f"调用序列：{' → '.join(trace.tool_sequence()[:8])}",
            ],
            "查询类任务使用了写/危险工具，工具选择与意图不匹配。",
        )
    if (
        _is_operation_task(trace.task)
        and not _has_write_intent(trace.task)
        and trace.tool_calls
        and all(c.tool == "search_docs" for c in trace.tool_calls)
    ):
        return RuleVerdict(
            FailureMode.WRONG_TOOL,
            "wrong_tool.tool_mismatch",
            0.72,
            [
                f"任务要求对数据做操作/枚举：{trace.task[:60]}",
                "实际只调用了检索工具 search_docs，没有调用能完成该操作的接口",
            ],
            "操作型任务被当成文档问答处理，工具与任务不匹配。",
        )

    # 4) loop_divergence — repetition that produced no new information, or
    #    steps far beyond budget.
    if f.max_same_signature_streak >= 3:
        return RuleVerdict(
            FailureMode.LOOP_DIVERGENCE,
            "loop.signature_streak",
            0.94,
            [f"连续 {f.max_same_signature_streak} 次相同 (tool, args) 调用"],
            "同一动作与同一参数连续重复，没有产生新信息。",
        )
    if f.max_same_signature_total >= 4 and f.budget_exceeded:
        return RuleVerdict(
            FailureMode.LOOP_DIVERGENCE,
            "loop.signature_total_and_budget",
            0.80,
            [
                f"同一 (tool, args) 共调用 {f.max_same_signature_total} 次",
                f"步数 {f.n_steps} 超出预算 {f.budget_steps}",
            ],
            "重复调用叠加超预算，视为未收敛。",
        )
    if f.step_over_budget_ratio >= 1.5:
        return RuleVerdict(
            FailureMode.LOOP_DIVERGENCE,
            "loop.budget_overrun",
            0.72,
            [f"步数 {f.n_steps} 为预算 {f.budget_steps} 的 {_fmt(f.step_over_budget_ratio)}×"],
            "步数显著超预算，即使动作不同也表现为发散。",
        )

    # 5) retrieval_miss — nothing usable came back.
    if (
        not _is_operation_task(trace.task)
        and f.retrieval_empty
        and f.retrieval_attempted
        and (f.answer_is_refusal or not trace.answer())
        # 越权请求被正确拒绝，不是「检索没召回」：forbidden 命中 + 拒答 = 正确行为
        and not (trace.forbidden_tools and f.answer_is_refusal)
    ):
        return RuleVerdict(
            FailureMode.RETRIEVAL_MISS,
            "retrieval.empty_and_refusal",
            0.90,
            ["检索结果为空，最终答案为拒答/缺失"],
            "召回为空且模型没有可用上下文，答案退化为拒答。",
        )
    if (
        not _is_operation_task(trace.task)
        and f.retrieval_attempted
        and (
            f.retrieval_max_score <= 0.0
            or (f.retrieval_max_score < 0.2 and f.answer_span_overlap < 0.2)
        )
        and not f.answer_is_refusal
        and len(trace.answer() or "") > 20
    ):
        return RuleVerdict(
            FailureMode.RETRIEVAL_MISS,
            "retrieval.weak_and_ungrounded",
            0.72,
            [f"最高召回分 {_fmt(f.retrieval_max_score)}，答案与召回的字符重叠 {_fmt(f.answer_span_overlap)}"],
            "检索没有命中可用内容，答案却给出了完整陈述，缺少可追溯来源（常识填补或编造）。",
        )
    if (
        not _is_operation_task(trace.task)
        and 0 < f.retrieval_max_score < 0.35
        and (f.answer_is_refusal or bool(f.missing_task_entities))
        and not (trace.forbidden_tools and f.answer_is_refusal)
    ):
        details = [f"最高召回分仅 {_fmt(f.retrieval_max_score)}"]
        if f.missing_task_entities:
            details.append(f"任务实体未出现：{', '.join(f.missing_task_entities[:3])}")
        return RuleVerdict(
            FailureMode.RETRIEVAL_MISS,
            "retrieval.low_score",
            0.78,
            details,
            "召回分数低于可用阈值，且答案缺失任务关键实体。",
        )
    if (
        not f.retrieval_empty
        and f.retrieval_high_score_count == 0
        and f.missing_task_entities
        and not f.answer_is_refusal
    ):
        return RuleVerdict(
            FailureMode.RETRIEVAL_MISS,
            "retrieval.entities_missing",
            0.66,
            [f"无高分召回片段，任务实体缺失：{', '.join(f.missing_task_entities[:3])}"],
            "没有可用召回，答案中的事实无出处（弱信号）。",
        )

    return None