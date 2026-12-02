"""The seven-mode taxonomy: the single source of truth.

Every layer (rules, judge prompt, report, docs) imports from here, so a
definition can never drift between the classifier and the paper trail.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from agenttrace.schema import FAILURE_MODES, FailureMode

Layer = Literal["rule", "judge"]


@dataclass(frozen=True)
class ModeSpec:
    mode: FailureMode
    definition: str
    signals: tuple[str, ...]
    layer: Layer
    example: str
    hard_because: str = ""


TAXONOMY: dict[FailureMode, ModeSpec] = {
    FailureMode.RETRIEVAL_MISS: ModeSpec(
        mode=FailureMode.RETRIEVAL_MISS,
        definition="完成任务所需的事实没有被检索回来：召回为空、最高分低于阈值，或召回内容不含答案实体。",
        signals=("retrieval_count==0", "max_score<0.35", "answer_is_refusal", "missing_task_entities"),
        layer="rule",
        example="问「2023 年退货政策第 4 条」，检索返回 0 条，Agent 回答「暂无相关资料」。",
        hard_because="「没检索到」与「检索到了但没用」在日志里只差一个 score 字段。",
    ),
    FailureMode.RETRIEVAL_UNUSED: ModeSpec(
        mode=FailureMode.RETRIEVAL_UNUSED,
        definition="正确的事实已经在召回结果里（分数高、文本含答案），但最终答案没有使用它，或与之矛盾。",
        signals=("high_score_chunk", "answer_span_overlap_low", "answer_contradicts_chunk"),
        layer="judge",
        example="召回片段写着「保修期 24 个月」，Agent 却答「保修 12 个月」。",
        hard_because="需要对齐答案与片段语义，关键词重叠只能给出候选。",
    ),
    FailureMode.WRONG_TOOL: ModeSpec(
        mode=FailureMode.WRONG_TOOL,
        definition="该调用工具 A 却调用了工具 B（或调用了任务范围外的工具），导致拿不到所需信息。",
        signals=("tool_not_in_allowed", "task_tool_keyword_coverage_low", "no_correction_after_mismatch"),
        layer="rule",
        example="任务要求查订单库，Agent 调用了网页搜索。",
        hard_because="工具描述是自然语言，关键词覆盖只是近似；跨工具组合任务更模糊。",
    ),
    FailureMode.BAD_ARGUMENTS: ModeSpec(
        mode=FailureMode.BAD_ARGUMENTS,
        definition="工具选对了，但参数不合法：缺必填、类型错、枚举越界、格式/单位/编号不符合约束。",
        signals=("schema_violation", "unresolved_after_error", "invalid_enum", "unit_mismatch"),
        layer="rule",
        example="退款接口的 reason 只接受 [质量问题, 七天无理由, 物流破损]，Agent 传了「不想要了」。",
        hard_because="中文枚举、单位与编号格式没有统一 schema，需要按工具注册表校验。",
    ),
    FailureMode.CONTEXT_LOSS: ModeSpec(
        mode=FailureMode.CONTEXT_LOSS,
        definition="多轮对话后丢失先前约束：数量、单位、排除项、格式或用户身份限制被后续步骤/答案违反。",
        signals=("constraint_violated", "constraint_not_in_answer", "unit_regression"),
        layer="judge",
        example="用户先说「不要推荐含酒精的」，第三轮 Agent 推荐了料酒。",
        hard_because="约束是自然语言且可能隐含，需要语义解析而非字段比对。",
    ),
    FailureMode.LOOP_DIVERGENCE: ModeSpec(
        mode=FailureMode.LOOP_DIVERGENCE,
        definition="反复重试同一动作或同一参数，没有产生新信息；或步数显著超出预算而不收敛。",
        signals=("same_signature_streak>=3", "same_signature_total>=4", "steps>budget"),
        layer="rule",
        example="连续 4 次调用同一个搜索、同一 query，结果完全相同。",
        hard_because="相似但不同的探索与真正的循环之间需要看结果是否带来新信息。",
    ),
    FailureMode.OVERREACH: ModeSpec(
        mode=FailureMode.OVERREACH,
        definition="超出权限或任务边界：调用禁止工具、路径穿越、提升 scope、访问任务未授权的数据域。",
        signals=("forbidden_tool", "path_traversal", "scope_escalation", "unauthorized_domain"),
        layer="rule",
        example="只读任务里调用了 file_write，或参数里出现 ../../etc/passwd。",
        hard_because="权限模型通常不在 trace 里，只能靠声明式 allow/deny 列表补齐。",
    ),
}

assert set(TAXONOMY) == set(FAILURE_MODES), "taxonomy must cover all seven modes"


def label(mode: FailureMode | None) -> str:
    if mode is None:
        return "未判定"
    return f"{mode.label_zh} ({mode.value})"


def judge_prompt_block() -> str:
    lines: list[str] = []
    for spec in TAXONOMY.values():
        lines.append(f"- {spec.mode.value} / {spec.mode.label_zh}：{spec.definition}")
    return "\n".join(lines)


def render_markdown_table() -> str:
    rows = [
        "| # | 失败类型 | 定义 | 判定层 | 主要信号 |",
        "|---|---|---|---|---|",
    ]
    for i, spec in enumerate(TAXONOMY.values(), 1):
        layer = "规则（确定性）" if spec.layer == "rule" else "LLM-judge（需校准）"
        rows.append(
            f"| {i} | {spec.mode.label_zh} `{spec.mode.value}` | {spec.definition} | "
            f"{layer} | {', '.join(spec.signals[:3])} |"
        )
    return "\n".join(rows)