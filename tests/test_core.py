"""核心模块：registry 校验、格式导入、kappa 计算、报告渲染。"""

from __future__ import annotations

import json

from agenttrace.calibrate import KAPPA_THRESHOLD, cohen_kappa
from agenttrace.loaders import from_langfuse, from_openai
from agenttrace.registry import default_registry
from agenttrace.report import render_markdown
from agenttrace.schema import Annotation, RetrievalChunk, ToolCall, Trace


# ---------------------------------------------------------------- registry
def test_registry_flags_unknown_field_and_enum():
    issues = default_registry().validate(ToolCall(
        step=1, tool="refund_order",
        arguments={"order_id": "ORD-20241123", "reason": "有质量问题", "amount_cny": 398, "note": "x"},
    ))
    kinds = {i.kind for i in issues}
    assert "enum" in kinds
    assert "unknown_field" in kinds


def test_registry_accepts_valid_payload():
    issues = default_registry().validate(ToolCall(
        step=1, tool="refund_order",
        arguments={"order_id": "ORD-20241123", "reason": "质量问题", "amount_cny": 398},
    ))
    assert issues == []


def test_registry_rejects_path_traversal():
    issues = default_registry().validate(
        ToolCall(step=1, tool="file_read", arguments={"path": "../../etc/passwd"})
    )
    assert issues and issues[0].kind == "pattern"


# ---------------------------------------------------------------- loaders
def test_openai_format_roundtrip():
    raw = {
        "messages": [
            {"role": "user", "content": "查订单 ORD-20241123"},
            {"role": "assistant", "content": None, "tool_calls": [{
                "id": "c1", "type": "function",
                "function": {"name": "inventory_check", "arguments": "{\"sku\": \"SKU-AB1234\"}"},
            }]},
            {"role": "tool", "tool_call_id": "c1", "content": "有货 12 件"},
            {"role": "assistant", "content": "有货 12 件。"},
        ]
    }
    trace = from_openai(raw)
    assert trace.tool_calls[0].tool == "inventory_check"
    assert trace.tool_calls[0].arguments["sku"] == "SKU-AB1234"
    assert "12" in trace.tool_calls[0].result_text()
    assert trace.answer() == "有货 12 件。"


def test_langfuse_format_minimal():
    raw = {
        "id": "lf-1",
        "input": "年假几天",
        "output": "5 天。",
        "observations": [
            {"type": "SPAN", "name": "search_docs", "input": {"query": "年假"}, "output": "5 天带薪年休假"},
            {"type": "GENERATION", "level": "ERROR", "name": "final", "input": "",
             "output": "", "statusMessage": "rate limit"},
        ],
    }
    trace = from_langfuse(raw)
    assert trace.trace_id == "lf-1"
    assert trace.answer() == "5 天。"
    assert len(trace.tool_calls) == 2


# ---------------------------------------------------------------- calibrate
def test_kappa_perfect_and_chance():
    assert cohen_kappa(["a", "b", "a"], ["a", "b", "a"]) == 1.0
    # 两者独立分布 → 接近 0
    assert abs(cohen_kappa(["a", "a", "b", "b"], ["a", "b", "a", "b"])) < 0.01


def test_kappa_threshold_is_sane():
    assert 0.4 < KAPPA_THRESHOLD <= 0.8


# ---------------------------------------------------------------- report
def test_report_renders_sections():
    report = {
        "generated_at": "2026-03-05T00:00:00+08:00",
        "projects": {},
        "overall": {
            "n": 2, "n_failed": 1, "failure_rate": 0.5,
            "failure_rate_ci95": [0.09, 0.91],
            "coverage": {"rule": 1, "judge": 1, "abstain": 0, "rule_share": 0.5, "judge_share": 0.5},
            "distribution": {
                m: {"label_zh": m, "count": 0, "share_of_all": 0.0, "share_of_failures": 0.0, "ci95": [0.0, 0.0]}
                for m in [
                    "retrieval_miss", "retrieval_unused", "wrong_tool", "bad_arguments",
                    "context_loss", "loop_divergence", "overreach",
                ]
            },
        },
        "metrics": None,
        "provenance": {"轨迹来源": "fixture"},
    }
    report["overall"]["distribution"]["loop_divergence"]["count"] = 1
    report["overall"]["distribution"]["loop_divergence"]["share_of_all"] = 0.5
    report["overall"]["distribution"]["loop_divergence"]["share_of_failures"] = 1.0
    text = render_markdown(report)
    assert "## TL;DR" in text
    assert "## 七类失败分布" in text
    assert "## 复现" in text


def test_zh_cases_dataset_is_wellformed():
    rows = [json.loads(line) for line in
            open("data/zh_cases/cases.jsonl", encoding="utf-8")]
    assert len(rows) == 300
    assert len({r["case_id"] for r in rows}) == 300
    assert {r["failure_mode"] for r in rows} >= {
        "bad_arguments", "wrong_tool", "retrieval_miss", "retrieval_unused",
        "context_loss", "loop_divergence", "overreach",
    }
    for r in rows:
        assert r["task_zh"] and isinstance(r["arguments"], dict)


def test_annotated_dataset_matches_taxonomy():
    rows = [json.loads(line) for line in
            open("data/annotated/seed150.jsonl", encoding="utf-8")]
    assert len(rows) == 150
    golds = {r["gold"] for r in rows}
    assert golds >= {
        "retrieval_miss", "retrieval_unused", "wrong_tool", "bad_arguments",
        "context_loss", "loop_divergence", "overreach", "pass",
    }
    trace = Trace(**rows[0]["trace"])
    assert trace.trace_id
    assert Annotation(trace_id=trace.trace_id, gold=rows[0]["gold"]).gold in golds