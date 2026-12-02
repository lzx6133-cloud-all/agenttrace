"""把 lab/out/langgraph.jsonl 转成 agenttrace 的 trace 集合。

    python scripts/ingest_langgraph.py
    -> traces/langgraph-realgraph/traces.jsonl
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agenttrace.loaders import load_jsonl  # noqa: E402

SRC = ROOT / "lab" / "out" / "langgraph.jsonl"
OUT = ROOT / "traces" / "langgraph-realgraph"


def main() -> int:
    if not SRC.exists():
        print(f"缺少 {SRC}；先跑 lab/run_langgraph.py", file=sys.stderr)
        return 2
    traces = load_jsonl(SRC, fmt="langgraph")
    OUT.mkdir(parents=True, exist_ok=True)
    target = OUT / "traces.jsonl"
    with target.open("w", encoding="utf-8") as fh:
        for trace in traces:
            fh.write(trace.model_dump_json() + "\n")
    (OUT / "source.json").write_text(json.dumps({
        "framework": "langgraph",
        "version": "1.2.25",
        "model": "qwen-plus",
        "tools": ["search_docs", "calc", "get_order", "list_customers"],
        "how": "langgraph.prebuilt.create_react_agent + langchain_openai.ChatOpenAI（DashScope 兼容端点）",
        "caveat": "工具是本地仿真实现（内存语料 + 字典订单表），不是真实业务系统；"
                  "框架与消息流是真实的，失败分布只对本环境成立。",
        "retrieval_scores": "unavailable —— LangGraph 只给工具结果，不给检索分数，"
                            "所以检索类失败在这批轨迹上无法用规则判，只能靠 judge。",
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {target} ({len(traces)} traces)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())