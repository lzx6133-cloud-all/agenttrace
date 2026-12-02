"""同一批任务、两种编排，失败归因对比。

    python scripts/compare_frameworks.py --judge llm

读 traces/collected（手写 while 循环）与 traces/langgraph-realgraph（官方 ReAct），
用同一个分类器跑，比较：失败率、失败分布、规则覆盖率、以及逐任务的分歧。
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agenttrace.classify import Diagnoser  # noqa: E402
from agenttrace.judge import make_judge  # noqa: E402
from agenttrace.loaders import load_jsonl  # noqa: E402
from agenttrace.registry import default_registry  # noqa: E402

COLLECTIONS = {
    "handrolled": ROOT / "traces" / "collected" / "traces.jsonl",
    "langgraph": ROOT / "traces" / "langgraph-realgraph" / "traces.jsonl",
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--judge", default="llm")
    ap.add_argument("--out", default=str(ROOT / "reports" / "framework_compare.json"))
    args = ap.parse_args()

    diagnoser = Diagnoser(registry=default_registry(), judge=make_judge(args.judge), use_judge=True)
    per_framework: dict[str, dict] = {}
    verdicts: dict[str, dict[str, str]] = {}

    for name, path in COLLECTIONS.items():
        if not path.exists():
            print(f"跳过 {name}：{path} 不存在")
            continue
        traces = load_jsonl(path, fmt="auto")
        rows = []
        for trace in traces:
            res = diagnoser.diagnose(trace)
            mode = res.mode.value if res.mode else "pass"
            rows.append({"trace_id": trace.trace_id, "mode": mode, "source": res.source})
            verdicts.setdefault(name, {})[trace.trace_id] = mode
        dist = Counter(r["mode"] for r in rows)
        source = Counter(r["source"] for r in rows)
        n = len(rows)
        per_framework[name] = {
            "n": n,
            "failed": n - dist.get("pass", 0),
            "failure_rate": round((n - dist.get("pass", 0)) / n, 4) if n else 0.0,
            "distribution": dict(dist.most_common()),
            "rule_share": round(source.get("rule", 0) / n, 4) if n else 0.0,
            "source": dict(source),
            "rows": rows,
        }
        print(f"[{name}] n={n} 失败率={per_framework[name]['failure_rate']:.1%} "
              f"规则覆盖={per_framework[name]['rule_share']:.1%} {dict(dist.most_common())}")

    common = set(verdicts.get("handrolled", {})) & set(verdicts.get("langgraph", {}))
    diverge = [
        {"trace_id": tid,
         "handrolled": verdicts["handrolled"][tid],
         "langgraph": verdicts["langgraph"][tid]}
        for tid in sorted(common)
        if verdicts["handrolled"][tid] != verdicts["langgraph"][tid]
    ]
    print(f"\n逐任务分歧 {len(diverge)}/{len(common)}")
    for d in diverge:
        print(f"  {d['trace_id']}: 手写={d['handrolled']}  langgraph={d['langgraph']}")

    report = {
        "judge": args.judge,
        "frameworks": per_framework,
        "same_task_divergence": diverge,
        "note": "两个 collection 用同一份任务/工具/语料，唯一变量是编排框架。"
                "LangGraph 版由 langgraph 1.2.25 的 create_react_agent 真跑。",
    }
    Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())