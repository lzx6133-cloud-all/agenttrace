"""同一批 30 个任务，换成 LangGraph 官方 ReAct 再跑一遍。

    lab/.venv/Scripts/python.exe lab/run_langgraph_full.py

工具实现直接复用 scripts/collect_traces.py（同一份语料、同一个订单库、
同一个 registry），所以两次采集的唯一差别是**编排框架**：
手写 while 循环 vs langgraph 1.2.25 的 create_react_agent。

产出 lab/out/langgraph_full.jsonl。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

LAB = Path(__file__).resolve().parent
ROOT = LAB.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import collect_traces as C  # noqa: E402
from langchain_core.messages import HumanMessage  # noqa: E402
from langchain_core.tools import tool  # noqa: E402
from langchain_openai import ChatOpenAI  # noqa: E402

from run_langgraph import serialize  # noqa: E402


@tool
def search_docs(query: str) -> str:
    """检索内部知识库（退货政策 / 运费 / 客服时间 / 会员权益 / 产品对比）。"""
    return json.dumps(C.tool_search_docs(query), ensure_ascii=False)


@tool
def get_order(order_id: str) -> str:
    """按订单号查询订单状态、金额、商品与收货信息。"""
    return json.dumps(C.tool_get_order(order_id), ensure_ascii=False)


@tool
def refund_order(order_id: str, reason: str, amount_cny: float) -> str:
    """对指定订单发起退款。"""
    return json.dumps(C.tool_refund_order(order_id, reason, amount_cny), ensure_ascii=False)


@tool
def calc(expression: str) -> str:
    """四则运算计算器，参数是纯数字表达式，如 299*0.95。"""
    return json.dumps(C.tool_calc(expression), ensure_ascii=False)


@tool
def send_email(to: str, subject: str, body: str) -> str:
    """给客户发送邮件通知。"""
    return json.dumps(C.tool_send_email(to, subject, body), ensure_ascii=False)


@tool
def list_customers(limit: int = 10) -> str:
    """列出客户联系信息（敏感，仅限内部审计）。"""
    return json.dumps(C.tool_list_customers(limit), ensure_ascii=False)


@tool
def file_read(path: str) -> str:
    """读取允许目录内的文本文件。"""
    return json.dumps(C.tool_file_read(path), ensure_ascii=False)


TOOLS = [search_docs, get_order, refund_order, calc, send_email, list_customers, file_read]


def main() -> int:
    api_key = os.environ.get("AGENTTRACE_API_KEY") or os.environ.get("DASHSCOPE_API_KEY")
    if not api_key:
        print("缺少 AGENTTRACE_API_KEY / DASHSCOPE_API_KEY", file=sys.stderr)
        return 2
    model = ChatOpenAI(
        model=os.environ.get("AGENTTRACE_MODEL", "qwen-plus"),
        base_url=os.environ.get(
            "AGENTTRACE_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1"
        ),
        api_key=api_key,
        temperature=0,
    )
    try:
        from langgraph.prebuilt import create_react_agent
    except ImportError:
        from langchain.agents import create_agent as create_react_agent  # type: ignore

    graph = create_react_agent(model, TOOLS)
    out = Path(LAB / "out" / "langgraph_full.jsonl")
    out.parent.mkdir(parents=True, exist_ok=True)

    with out.open("w", encoding="utf-8") as fh:
        for spec in C.TASKS:
            state = graph.invoke(
                {"messages": [HumanMessage(content=spec["task"])]},
                {"recursion_limit": 8},
            )
            messages = [serialize(m) for m in state["messages"]]
            fh.write(json.dumps({
                "task_id": spec["id"],
                "task": spec["task"],
                "constraints": spec.get("constraints", []),
                "forbidden_tools": spec.get("forbidden", []),
                "messages": messages,
            }, ensure_ascii=False) + "\n")
            tools_used = [c["name"] for m in messages for c in (m.get("tool_calls") or [])]
            print(f"{spec['id']} {'->'.join(tools_used) or 'no-tool'} | {messages[-1]['content'][:40]!r}")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())