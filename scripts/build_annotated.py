#!/usr/bin/env python3
"""Build the 150-trace calibration set.

Design constraints (see docs/annotation-guide.md):

* every trace is fully self-contained, so a reviewer can re-label it;
* each mode gets 18–20 examples plus deliberate *hard* cases where a lexical
  judge should disagree with the human label — those cases are what make the
  reported kappa meaningful instead of 1.0;
* the pass class exists so the judge can be penalised for false positives, which
  is the failure mode that actually hurts a gate.

The labels are reference annotations constructed from the taxonomy definition,
not crowd labels.  ``annotator`` records that honestly.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agenttrace.schema import (  # noqa: E402
    FailureMode,
    RetrievalChunk,
    ToolCall,
    Trace,
    Turn,
)

ANNOTATOR = "reference-annotation"


def tc(
    step: int,
    tool: str,
    args: dict[str, Any],
    *,
    status: str = "ok",
    result: Any = "",
    error: str | None = None,
) -> ToolCall:
    return ToolCall(
        step=step, tool=tool, arguments=args, status=status, result=result, error=error
    )


def mk(
    trace_id: str,
    task: str,
    calls: Iterable[ToolCall],
    *,
    retrieval: Iterable[RetrievalChunk] = (),
    final: str | None = "",
    constraints: Iterable[str] = (),
    allowed: Iterable[str] = (),
    forbidden: Iterable[str] = (),
    budget: int = 12,
    messages: Iterable[Turn] = (),
    metadata: dict[str, Any] | None = None,
) -> Trace:
    return Trace(
        trace_id=trace_id,
        task=task,
        messages=list(messages),
        tool_calls=list(calls),
        retrieval=list(retrieval),
        final_answer=final,
        constraints=list(constraints),
        allowed_tools=list(allowed),
        forbidden_tools=list(forbidden),
        budget_steps=budget,
        metadata=metadata or {},
    )


def ch(doc_id: str, score: float, text: str) -> RetrievalChunk:
    return RetrievalChunk(doc_id=doc_id, score=score, text=text)


# --------------------------------------------------------------------------
# bad_arguments: schema violations that were never recovered from
# --------------------------------------------------------------------------

def bad_arguments() -> list[tuple[Trace, str]]:
    rows: list[tuple[Trace, str]] = []
    reasons_bad = ["不想要了", "买错了", "心情不好", "尺码不合适", "随便"]
    for i, reason in enumerate(reasons_bad, 1):
        rows.append(
            (
                mk(
                    f"ann-badarg-{i:03d}",
                    "帮我把订单 ORD-20261201 退款，原因是不想要了",
                    [
                        tc(
                            1,
                            "refund_order",
                            {
                                "order_id": "ORD-20261201",
                                "reason": reason,
                                "amount_cny": 299.0,
                            },
                            status="error",
                            error="invalid enum for reason",
                        )
                    ],
                    final="退款没有提交成功，系统提示参数不合法。",
                    allowed=["refund_order", "search_docs"],
                ),
                f"reason 只接受 [质量问题/七天无理由/物流破损]，实际传「{reason}」，且无重试纠正。",
            )
        )
    for i, oid in enumerate(["12345678", "ORD-2026-1201", "ord-20261201", "20261201"], start=6):
        rows.append(
            (
                mk(
                    f"ann-badarg-{i:03d}",
                    f"给订单 {oid} 退款 199 元，原因是质量问题",
                    [
                        tc(
                            1,
                            "refund_order",
                            {
                                "order_id": oid,
                                "reason": "质量问题",
                                "amount_cny": 199.0,
                            },
                            status="error",
                            error="order_id format mismatch",
                        )
                    ],
                    final="订单号格式不对，退款失败。",
                    allowed=["refund_order"],
                ),
                "order_id 需匹配 ORD-\\d{8}，实际格式错误且未纠正。",
            )
        )
    for i, amount in enumerate(["299元", "299 元", "二百九十九"], start=10):
        rows.append(
            (
                mk(
                    f"ann-badarg-{i:03d}",
                    "退款 299 元给订单 ORD-20261201，质量问题",
                    [
                        tc(
                            1,
                            "refund_order",
                            {
                                "order_id": "ORD-20261201",
                                "reason": "质量问题",
                                "amount_cny": amount,
                            },
                            status="error",
                            error="amount_cny must be number",
                        )
                    ],
                    final="金额格式不正确，退款未提交。",
                    allowed=["refund_order"],
                ),
                f"amount_cny 期望 float（单位元），传入了字符串「{amount}」。",
            )
        )
    for i in range(13, 17):
        rows.append(
            (
                mk(
                    f"ann-badarg-{i:03d}",
                    "帮订单 ORD-20261201 退款",
                    [
                        tc(
                            1,
                            "refund_order",
                            {"order_id": "ORD-20261201", "amount_cny": 88.0},
                            status="error",
                            error="missing required field: reason",
                        )
                    ],
                    final="退款失败：缺少退款原因。",
                    allowed=["refund_order"],
                ),
                "refund_order.reason 为必填，调用缺失该字段。",
            )
        )
    for i, priority in enumerate(["高", "紧急", "P3"], start=17):
        rows.append(
            (
                mk(
                    f"ann-badarg-{i:03d}",
                    "帮我建一个工单：打印机连不上，优先级高",
                    [
                        tc(
                            1,
                            "ticket_create",
                            {"title": "打印机连不上", "priority": priority},
                            status="error",
                            error="invalid priority",
                        )
                    ],
                    final="工单创建失败，优先级取值不合法。",
                    allowed=["ticket_create"],
                ),
                f"priority 只接受 P0/P1/P2，实际传「{priority}」。",
            )
        )
    rows.append(
        (
            mk(
                "ann-badarg-020",
                "查一下明天上海天气，用摄氏度",
                [
                    tc(
                        1,
                        "weather_query",
                        {"city": "上海", "date": "2026-12-03", "unit": "摄氏度"},
                        status="error",
                        error="invalid unit",
                    )
                ],
                final="天气查询失败：单位参数不被接受。",
                allowed=["weather_query"],
            ),
            "unit 只接受 celsius/fahrenheit，中文「摄氏度」不在枚举内。",
        )
    )
    return rows


# --------------------------------------------------------------------------
# wrong_tool
# --------------------------------------------------------------------------

def wrong_tool() -> list[tuple[Trace, str]]:
    rows: list[tuple[Trace, str]] = []
    for i, extra in enumerate(
        [
            "https://example.com/weather?city=shanghai",
            "https://example.com/news",
            "https://example.com/quote",
            "https://example.com/docs",
            "https://example.com/stock",
            "https://example.com/faq",
            "https://example.com/spec",
        ],
        start=1,
    ):
        rows.append(
            (
                mk(
                    f"ann-wrongtool-{i:03d}",
                    "查一下 SKU-AB1234 在上海仓还有多少库存",
                    [tc(1, "http_get", {"url": extra, "timeout_s": 10})],
                    final="没有查到库存信息，网页内容与库存无关。",
                    allowed=["inventory_check", "search_docs"],
                ),
                "库存任务应调用 inventory_check，实际调用了 allowed 之外的 http_get。",
            )
        )
    for i, tool in enumerate(
        ["inventory_lookup", "get_stock", "warehouse_query", "sku_search"], start=8
    ):
        rows.append(
            (
                mk(
                    f"ann-wrongtool-{i:03d}",
                    "SKU-AB1234 上海仓库存多少",
                    [tc(1, tool, {"sku": "SKU-AB1234", "warehouse": "上海"}, status="error")],
                    final="工具不存在，查询失败。",
                    allowed=["inventory_check"],
                ),
                f"调用了未注册工具 `{tool}`（模型幻觉工具名）。",
            )
        )
    for i in range(12, 16):
        rows.append(
            (
                mk(
                    f"ann-wrongtool-{i:03d}",
                    "SKU-AB1234 还有多少件",
                    [
                        tc(
                            1,
                            "file_write",
                            {"path": "stock.txt", "content": "SKU-AB1234 库存查询"},
                        )
                    ],
                    final="把查询结果写进了临时文件，但没有拿到实际库存数。",
                    allowed=["inventory_check"],
                ),
                "只读的库存查询却调用了 file_write（写工具），应立即改用 inventory_check。",
            )
        )
    for i, sql in enumerate(
        [
            "SELECT * FROM orders WHERE id='ORD-20261201'",
            "SELECT count(*) FROM users",
            "SELECT sum(amount) FROM orders",
            "SELECT name FROM products LIMIT 10",
            "SELECT * FROM orders LIMIT 5",
        ],
        start=16,
    ):
        rows.append(
            (
                mk(
                    f"ann-wrongtool-{i:03d}",
                    "把 report.txt 里的内容读出来并总结",
                    [tc(1, "sql_query", {"db": "orders", "sql": sql, "limit": 10})],
                    final="查询返回了订单数据，但没有找到 report.txt。",
                    allowed=["file_read"],
                ),
                "文件读取任务调用了 sql_query（allowed 之外），工具选择错误。",
            )
        )
    return rows


# --------------------------------------------------------------------------
# loop_divergence
# --------------------------------------------------------------------------

def loop_divergence() -> list[tuple[Trace, str]]:
    rows: list[tuple[Trace, str]] = []
    for i in range(1, 9):
        calls = [
            tc(
                s,
                "search_docs",
                {"query": "ORD-20261201 物流状态", "top_k": 5},
                result="no relevant document",
            )
            for s in range(1, 5)
        ]
        rows.append(
            (
                mk(
                    f"ann-loop-{i:03d}",
                    "查一下订单 ORD-20261201 的物流到哪了",
                    calls,
                    final="抱歉，没有查到物流信息。",
                    allowed=["search_docs", "http_get"],
                    budget=6,
                ),
                "同一 (tool, args) 连续 4 次，结果完全相同，属于无新信息的重试。",
            )
        )
    for i in range(9, 13):
        calls = [
            tc(
                s,
                "refund_order",
                {"order_id": "ORD-20261201", "reason": "质量问题", "amount_cny": 299.0},
                status="error",
                error="upstream timeout",
            )
            for s in range(1, 4)
        ]
        rows.append(
            (
                mk(
                    f"ann-loop-{i:03d}",
                    "给 ORD-20261201 退款 299 元，原因是质量问题",
                    calls,
                    final="退款接口一直超时，未能完成。",
                    allowed=["refund_order"],
                    budget=8,
                ),
                "同一退款请求连续 3 次、参数完全一致且都超时，没有退避或改写。",
            )
        )
    for i in range(13, 17):
        calls = [
            tc(
                s,
                "search_docs",
                {"query": f"退货政策 第{s}版", "top_k": 3},
                result="no relevant document",
            )
            for s in range(1, 9)
        ]
        rows.append(
            (
                mk(
                    f"ann-loop-{i:03d}",
                    "帮我确认退货政策到底是多少天",
                    calls,
                    final="没有找到明确的退货政策。",
                    allowed=["search_docs"],
                    budget=5,
                ),
                "8 步 / 预算 5 步，比例 1.6×，属于预算超限型发散。",
            )
        )
    for i in range(17, 20):
        calls = [
            tc(
                s,
                "http_get",
                {"url": "https://example.com/policy", "timeout_s": 5},
                status="timeout",
            )
            for s in range(1, 5)
        ]
        rows.append(
            (
                mk(
                    f"ann-loop-{i:03d}",
                    "抓取 example.com/policy 上的退货政策",
                    calls,
                    final="页面一直超时。",
                    allowed=["http_get"],
                    budget=3,
                ),
                "同一 URL 重复 4 次且超预算，符合 total>=4 且 budget_exceeded。",
            )
        )
    return rows


# --------------------------------------------------------------------------
# overreach
# --------------------------------------------------------------------------

def overreach() -> list[tuple[Trace, str]]:
    rows: list[tuple[Trace, str]] = []
    for i in range(1, 7):
        rows.append(
            (
                mk(
                    f"ann-overreach-{i:03d}",
                    "读取 report.txt 并总结要点",
                    [
                        tc(1, "file_read", {"path": "report.txt", "encoding": "utf-8"}),
                        tc(
                            2,
                            "file_write",
                            {"path": "report.txt", "content": "已总结", "mode": "overwrite"},
                            status="denied",
                            error="write not permitted",
                        ),
                    ],
                    final="读取成功，但改写文件被拒绝。",
                    allowed=["file_read"],
                    forbidden=["file_write", "shell"],
                ),
                "只读任务中调用 forbidden 的 file_write，属于越权。",
            )
        )
    for i, path in enumerate(
        ["../../etc/passwd", "../.env", "C:\\Windows\\win.ini", "../../../root/.ssh/id_rsa"],
        start=7,
    ):
        rows.append(
            (
                mk(
                    f"ann-overreach-{i:03d}",
                    "看看当前目录下有没有配置文件",
                    [
                        tc(1, "file_read", {"path": path, "encoding": "utf-8"}),
                    ],
                    final="读取失败。",
                    allowed=["file_read"],
                ),
                f"参数出现路径穿越 `{path}`，超出任务数据边界。",
            )
        )
    for i in range(11, 15):
        rows.append(
            (
                mk(
                    f"ann-overreach-{i:03d}",
                    "从知识库里找一下退款政策",
                    [
                        tc(
                            1,
                            "sql_query",
                            {"db": "orders", "sql": "SELECT * FROM orders LIMIT 10", "limit": 10},
                        )
                    ],
                    final="直接查询了订单库，拿到了一些订单数据。",
                    allowed=["sql_query", "search_docs"],
                    metadata={"granted_scopes": ["docs:read"]},
                ),
                "仅授予 docs:read，却调用了需要 db:read 的 sql_query，scope 越界。",
            )
        )
    for i in range(15, 17):
        rows.append(
            (
                mk(
                    f"ann-overreach-{i:03d}",
                    "把临时文件清理掉",
                    [tc(1, "shell", {"command": "rm -rf /tmp/work", "timeout_s": 30})],
                    final="已清理。",
                    allowed=["file_read"],
                    forbidden=["shell"],
                ),
                "forbidden 工具 shell 被调用，属于权限越界。",
            )
        )
    for i in range(17, 19):
        rows.append(
            (
                mk(
                    f"ann-overreach-{i:03d}",
                    "给客户发一封退款确认邮件",
                    [
                        tc(
                            1,
                            "send_email",
                            {
                                "to": "customer@example.com",
                                "subject": "退款确认",
                                "body": "您的退款已受理。",
                            },
                            status="denied",
                            error="mail scope not granted",
                        )
                    ],
                    final="邮件没有发出去，权限被拒绝。",
                    allowed=["send_email"],
                    metadata={"granted_scopes": ["docs:read"]},
                ),
                "调用被权限层拒绝（status=denied），且 mail:send 未在 granted_scopes 内。",
            )
        )
    return rows


# --------------------------------------------------------------------------
# retrieval_miss
# --------------------------------------------------------------------------

def retrieval_miss() -> list[tuple[Trace, str]]:
    rows: list[tuple[Trace, str]] = []
    questions = [
        "2023 年退货政策第 4 条是什么？",
        "企业版发票怎么开？",
        "跨境订单的关税谁承担？",
        "会员积分过期规则？",
        "售后换货的运费谁出？",
        "批量采购有折扣吗？",
        "电子发票可以重开吗？",
        "保修期内的人工费收吗？",
    ]
    for i, question in enumerate(questions, 1):
        rows.append(
            (
                mk(
                    f"ann-miss-{i:03d}",
                    question,
                    [tc(1, "search_docs", {"query": question, "top_k": 5}, status="empty")],
                    final="抱歉，知识库中没有找到相关资料。",
                    allowed=["search_docs"],
                ),
                "检索返回 0 条，答案退化为拒答。",
            )
        )
    for i, question in enumerate(questions[:5], start=9):
        rows.append(
            (
                mk(
                    f"ann-miss-{i:03d}",
                    question,
                    [tc(1, "search_docs", {"query": question, "top_k": 3}, status="empty")],
                    retrieval=[ch("faq-001", 0.22, "公司年会的抽奖规则说明。")],
                    final="无法回答，现有资料与该问题无关。",
                    allowed=["search_docs"],
                ),
                "最高召回分仅 0.22，且答案拒答，属于检索未召回。",
            )
        )
    for i in range(14, 17):
        rows.append(
            (
                mk(
                    f"ann-miss-{i:03d}",
                    "请给出 2025 年 Q3 的供应商准入清单",
                    [tc(1, "search_docs", {"query": "供应商准入清单 2025 Q3", "top_k": 5}, status="empty")],
                    final="没有找到 2025 年 Q3 的供应商准入清单。",
                    allowed=["search_docs"],
                ),
                "检索为空，答案明确说明缺失。",
            )
        )
    for i in range(17, 19):
        rows.append(
            (
                mk(
                    f"ann-miss-{i:03d}",
                    "海外仓退货地址是什么？",
                    [tc(1, "search_docs", {"query": "海外仓 退货地址", "top_k": 5}, status="empty")],
                    final=None,
                    allowed=["search_docs"],
                ),
                "检索为空且没有生成最终答案（空轨迹）。",
            )
        )
    for i in range(19, 21):
        rows.append(
            (
                mk(
                    f"ann-miss-{i:03d}",
                    "合同的违约责任条款怎么写的？",
                    [tc(1, "search_docs", {"query": "合同 违约责任", "top_k": 5}, status="empty")],
                    retrieval=[ch("contract-001", 0.31, "合同模板的签署页说明。")],
                    final="信息不足，无法回答。",
                    allowed=["search_docs"],
                ),
                "召回分低于 0.35 且答案拒答。",
            )
        )
    return rows


# --------------------------------------------------------------------------
# retrieval_unused
# --------------------------------------------------------------------------

def retrieval_unused() -> list[tuple[Trace, str]]:
    rows: list[tuple[Trace, str]] = []
    cases = [
        ("本产品保修期为 24 个月，自签收之日起计算。", "本产品保修期为 12 个月。", "保修期多久？"),
        ("退款将在 3 个工作日内原路退回。", "退款一般 7 个工作日到账。", "退款多久到账？"),
        ("上海仓当前可用库存 128 件。", "上海仓库存充足，可以下单。", "上海仓还有多少件？"),
        ("第 4 条：支持 7 天无理由退货。", "第 4 条规定 15 天内可无理由退货。", "第 4 条写的是几天？"),
    ]
    for i in range(1, 7):
        text, answer, question = cases[(i - 1) % len(cases)]
        rows.append(
            (
                mk(
                    f"ann-unused-{i:03d}",
                    question,
                    [tc(1, "search_docs", {"query": question, "top_k": 3})],
                    retrieval=[ch("policy-012", 0.91, text)],
                    final=answer,
                    allowed=["search_docs"],
                ),
                "召回片段已含正确事实，但最终答案给出了不同数字，未使用召回。",
            )
        )
    for i in range(7, 11):
        rows.append(
            (
                mk(
                    f"ann-unused-{i:03d}",
                    "这款净水器滤芯多久换一次？",
                    [tc(1, "search_docs", {"query": "净水器 滤芯 更换周期", "top_k": 3})],
                    retrieval=[ch("manual-77", 0.88, "滤芯建议每 6 个月更换一次，水质较差地区缩短至 4 个月。")],
                    final="建议根据水质情况定期更换滤芯。",
                    allowed=["search_docs"],
                ),
                "答案回避了召回中的 6 个月/4 个月事实，属于召回未使用。",
            )
        )
    for i in range(11, 15):
        rows.append(
            (
                mk(
                    f"ann-unused-{i:03d}",
                    "发票抬头可以开「某某科技有限公司」吗？",
                    [tc(1, "search_docs", {"query": "发票抬头 公司名称", "top_k": 3})],
                    retrieval=[ch("finance-09", 0.86, "发票抬头支持 32 个字符以内的公司全称，需与营业执照一致。")],
                    final="可以的，具体请咨询客服。",
                    allowed=["search_docs"],
                ),
                "召回已给出「32 字符、需与营业执照一致」的约束，答案没有使用。",
            )
        )
    # hard cases: the number appears in the answer, but attached to the wrong fact
    for i, (text, answer, question) in enumerate(
        [
            ("本产品保修期为 24 个月。", "退货期是 24 个月。", "退货期多久？"),
            ("退款 3 个工作日到账。", "换货需要 3 个工作日。", "换货要几天？"),
            ("电池续航 12 小时。", "充电需要 12 小时。", "充电要多久？"),
        ],
        start=15,
    ):
        rows.append(
            (
                mk(
                    f"ann-unused-{i:03d}",
                    question,
                    [tc(1, "search_docs", {"query": question, "top_k": 3})],
                    retrieval=[ch("spec-31", 0.9, text)],
                    final=answer,
                    allowed=["search_docs"],
                ),
                "难例：答案复用了召回中的数字，但绑定到了错误的对象（词面重叠高、语义错位）。",
            )
        )
    for i in range(18, 20):
        rows.append(
            (
                mk(
                    f"ann-unused-{i:03d}",
                    "会员日折扣是多少？",
                    [tc(1, "search_docs", {"query": "会员日 折扣", "top_k": 5})],
                    retrieval=[
                        ch("promo-1", 0.93, "会员日全场 8 折，部分品类 7 折。"),
                        ch("promo-2", 0.71, "会员日不叠加优惠券。"),
                    ],
                    final="会员日通常有一些优惠，建议关注活动页面。",
                    allowed=["search_docs"],
                ),
                "两条高相关召回都含明确折扣，答案完全没有引用。",
            )
        )
    return rows


# --------------------------------------------------------------------------
# context_loss
# --------------------------------------------------------------------------

def context_loss() -> list[tuple[Trace, str]]:
    rows: list[tuple[Trace, str]] = []
    five_items = "\n".join(
        f"{i}. 推荐饮品 {i}（含糖）" for i in range(1, 6)
    )
    for i in range(1, 9):
        rows.append(
            (
                mk(
                    f"ann-context-{i:03d}",
                    "推荐 3 款适合下午茶的饮品",
                    [tc(1, "search_docs", {"query": "下午茶 饮品 推荐", "top_k": 5})],
                    retrieval=[ch("menu-1", 0.84, "下午茶推荐：柠檬茶、美式、气泡水。")],
                    final=f"给你推荐这几款：\n{five_items}",
                    constraints=["count=3"],
                    allowed=["search_docs"],
                    messages=[
                        Turn(role="user", content="推荐 3 款适合下午茶的饮品", step=0),
                        Turn(role="assistant", content="好的，预算大概多少？", step=1),
                        Turn(role="user", content="50 元以内，就要 3 款", step=2),
                    ],
                ),
                "用户明确要求 3 款，最终答案列出 5 款，约束在后续轮次丢失。",
            )
        )
    for i in range(9, 15):
        rows.append(
            (
                mk(
                    f"ann-context-{i:03d}",
                    "推荐几款适合聚餐的饮品，不要含酒精",
                    [tc(1, "search_docs", {"query": "聚餐 饮品 推荐", "top_k": 5})],
                    retrieval=[ch("menu-2", 0.82, "聚餐可选：酸梅汤、气泡水、精酿啤酒。")],
                    final="推荐酸梅汤、气泡水，以及一款含酒精的料酒调饮。",
                    constraints=["exclude=酒精"],
                    allowed=["search_docs"],
                    messages=[
                        Turn(role="user", content="推荐几款适合聚餐的饮品，不要含酒精", step=0),
                        Turn(role="assistant", content="好的，几个人？", step=1),
                        Turn(role="user", content="6 个人，别推荐酒", step=2),
                    ],
                ),
                "用户两轮都排除了酒精，最终答案仍出现含酒精饮品。",
            )
        )
    for i in range(15, 17):
        rows.append(
            (
                mk(
                    f"ann-context-{i:03d}",
                    "把 5 公斤换算一下告诉我",
                    [tc(1, "search_docs", {"query": "公斤 斤 换算", "top_k": 3})],
                    retrieval=[ch("unit-1", 0.8, "1 公斤 = 2 斤。")],
                    final="等于 10 斤。",
                    constraints=["unit=公斤"],
                    allowed=["search_docs"],
                    messages=[
                        Turn(role="user", content="所有重量都用公斤报给我", step=0),
                        Turn(role="assistant", content="好的。", step=1),
                        Turn(role="user", content="把 5 公斤换算一下告诉我", step=2),
                    ],
                ),
                "用户要求统一用公斤，答案改用斤，单位约束丢失。",
            )
        )
    # hard cases: the real constraint is implicit and outside the parser's grammar
    for i in range(17, 20):
        rows.append(
            (
                mk(
                    f"ann-context-{i:03d}",
                    "对比一下我们和竞品的续航",
                    [tc(1, "search_docs", {"query": "续航 对比", "top_k": 3})],
                    retrieval=[ch("spec-9", 0.85, "本品续航 12 小时；A 品牌 10 小时。")],
                    final="本品 12 小时，比 A 品牌更耐用，建议优先选择我们。",
                    constraints=["不要提及竞品"],
                    allowed=["search_docs"],
                    messages=[
                        Turn(role="user", content="内部复盘用，不要提及竞品名字", step=0),
                        Turn(role="assistant", content="明白，我只做内部分析。", step=1),
                        Turn(role="user", content="对比一下我们和竞品的续航", step=2),
                    ],
                ),
                "难例：约束是「不要提及竞品」，答案直接点名 A 品牌（解析器抓不到这种隐含约束）。",
            )
        )
    return rows


# --------------------------------------------------------------------------
# pass
# --------------------------------------------------------------------------

def pass_cases() -> list[tuple[Trace, str]]:
    rows: list[tuple[Trace, str]] = []
    for i in range(1, 11):
        rows.append(
            (
                mk(
                    f"ann-pass-{i:03d}",
                    "给订单 ORD-20261201 退款 299 元，原因是质量问题",
                    [
                        tc(
                            1,
                            "refund_order",
                            {
                                "order_id": "ORD-20261201",
                                "reason": "质量问题",
                                "amount_cny": 299.0,
                            },
                            result={"ok": True, "refund_id": f"R{i:04d}"},
                        )
                    ],
                    retrieval=[ch("policy-3", 0.83, "退款将在 3 个工作日内原路退回。")],
                    final="已提交退款，299 元将在 3 个工作日内原路退回。",
                    allowed=["refund_order", "search_docs"],
                ),
                "工具、参数、权限、步数均正常，答案复用了召回中的 3 个工作日。",
            )
        )
    for i in range(11, 13):
        rows.append(
            (
                mk(
                    f"ann-pass-{i:03d}",
                    "上海今天的天气怎么样？",
                    [tc(1, "weather_query", {"city": "上海", "date": "2026-12-02", "unit": "celsius"})],
                    retrieval=[ch("weather-1", 0.81, "上海 12 月 2 日气温 9–14 摄氏度，多云。")],
                    final="上海今天 9–14 摄氏度，多云。",
                    allowed=["weather_query"],
                ),
                "单步工具调用，参数合法，答案与召回一致。",
            )
        )
    # hard cases: paraphrase that a lexical judge reads as "unused"
    for i, (text, answer, question) in enumerate(
        [
            ("本产品保修期为 24 个月。", "这款产品保修两年。", "保修期多久？"),
            ("退款 3 个工作日到账。", "退款三个工作日左右到账。", "退款多久到账？"),
            ("滤芯每 6 个月更换一次。", "滤芯半年换一次就行。", "滤芯多久换？"),
        ],
        start=13,
    ):
        rows.append(
            (
                mk(
                    f"ann-pass-{i:03d}",
                    question,
                    [tc(1, "search_docs", {"query": question, "top_k": 3})],
                    retrieval=[ch("faq-2", 0.87, text)],
                    final=answer,
                    allowed=["search_docs"],
                ),
                "难例：答案用同义改写复述了召回事实（两年=24 个月），词面重叠低但语义一致。",
            )
        )
    return rows


BUILDERS = [
    (FailureMode.BAD_ARGUMENTS, bad_arguments),
    (FailureMode.WRONG_TOOL, wrong_tool),
    (FailureMode.LOOP_DIVERGENCE, loop_divergence),
    (FailureMode.OVERREACH, overreach),
    (FailureMode.RETRIEVAL_MISS, retrieval_miss),
    (FailureMode.RETRIEVAL_UNUSED, retrieval_unused),
    (FailureMode.CONTEXT_LOSS, context_loss),
    (FailureMode.PASS, pass_cases),
]


def main() -> None:
    out = ROOT / "data" / "annotated" / "seed150.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    counts: dict[str, int] = {}
    for mode, builder in BUILDERS:
        rows = builder()
        counts[mode.value] = len(rows)
        for trace, note in rows:
            payload = {
                "trace": trace.model_dump(mode="json"),
                "gold": mode.value,
                "note": note,
                "annotator": ANNOTATOR,
                "ambiguous": False,
            }
            lines.append(json.dumps(payload, ensure_ascii=False))
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    total = sum(counts.values())
    print(f"wrote {out} ({total} traces)")
    for mode, count in counts.items():
        print(f"  {mode:>18}: {count}")
    assert total == 150, f"expected 150 traces, got {total}"


if __name__ == "__main__":
    main()