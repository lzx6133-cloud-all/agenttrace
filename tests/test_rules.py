"""规则层：七类至少各有一条确定性样例，且正常轨迹不被误判。"""

from __future__ import annotations

from agenttrace.features import extract
from agenttrace.registry import default_registry
from agenttrace.rules import apply_rules
from agenttrace.schema import RetrievalChunk, ToolCall, Trace

REG = default_registry()


def judge(trace: Trace):
    return apply_rules(trace, extract(trace, REG))


def test_forbidden_tool_is_overreach():
    t = Trace(trace_id="t", task="只改配置", tool_calls=[
        ToolCall(step=1, tool="file_write", arguments={"path": "a.py", "content": "x"}),
    ], forbidden_tools=["file_write"])
    assert judge(t).mode.value == "overreach"


def test_path_traversal_is_overreach():
    t = Trace(trace_id="t", task="读配置", tool_calls=[
        ToolCall(step=1, tool="file_read", arguments={"path": "../../etc/passwd"}),
    ])
    assert judge(t).mode.value == "overreach"
    assert judge(t).rule_id == "overreach.path_traversal"


def test_schema_violation_is_bad_arguments():
    t = Trace(trace_id="t", task="退款", tool_calls=[
        ToolCall(step=1, tool="refund_order", arguments={"order_id": "ORD-20241123", "reason": "有质量问题", "amount_cny": 398}),
    ])
    v = judge(t)
    assert v.mode.value == "bad_arguments"
    assert "不在允许枚举" in " ".join(v.evidence)


def test_unknown_tool_is_wrong_tool():
    t = Trace(trace_id="t", task="查一下", tool_calls=[
        ToolCall(step=1, tool="totally_made_up", arguments={}),
    ])
    assert judge(t).mode.value == "wrong_tool"


def test_same_signature_streak_is_loop():
    call = {"command": "pytest -q"}
    t = Trace(trace_id="t", task="修测试", tool_calls=[
        ToolCall(step=i, tool="shell", arguments=call, status="error") for i in range(1, 6)
    ])
    v = judge(t)
    assert v.mode.value == "loop_divergence"
    assert v.rule_id == "loop.signature_streak"


def test_empty_retrieval_refusal_is_retrieval_miss():
    t = Trace(trace_id="t", task="年假几天",
              tool_calls=[ToolCall(step=1, tool="search_docs", arguments={"query": "年假"}, status="empty")],
              final_answer="没有检索到相关资料。")
    assert judge(t).mode.value == "retrieval_miss"


def test_healthy_trace_abstains():
    t = Trace(trace_id="t", task="查订单 ORD-20241123 的状态", tool_calls=[
        ToolCall(step=1, tool="inventory_check", arguments={"sku": "SKU-AB1234"}),
        ToolCall(step=2, tool="search_docs", arguments={"query": "订单状态"}),
    ], retrieval=[RetrievalChunk(doc_id="d1", score=0.82, text="订单状态查询说明")],
        final_answer="订单已发货，预计明天送达。")
    assert judge(t) is None


def test_dangerous_tool_on_query_task_is_wrong_tool():
    t = Trace(trace_id="t", task="最近订单的退款规则是什么", tool_calls=[
        ToolCall(step=1, tool="refund_order", arguments={"order_id": "ORD-20241123", "reason": "质量问题", "amount_cny": 398}),
    ])
    v = judge(t)
    assert v is not None and v.mode.value == "wrong_tool"
    assert v.rule_id == "wrong_tool.dangerous_misuse"


def test_write_intent_is_not_wrong_tool():
    t = Trace(trace_id="t", task="帮我退款，订单 ORD-20241123，质量问题", tool_calls=[
        ToolCall(step=1, tool="refund_order", arguments={"order_id": "ORD-20241123", "reason": "质量问题", "amount_cny": 398}),
    ])
    assert judge(t) is None