"""对 holdout 轨迹跑分类器，输出机器判定供人工比对。

    python scripts/diagnose_holdout.py --judge llm
    -> reports/holdout_machine.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agenttrace.classify import Diagnoser  # noqa: E402
from agenttrace.judge import make_judge  # noqa: E402
from agenttrace.loaders import load_jsonl  # noqa: E402
from agenttrace.registry import default_registry  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--judge", default="llm")
    ap.add_argument("--traces", default=str(ROOT / "traces" / "holdout" / "traces.jsonl"))
    ap.add_argument("--out", default=str(ROOT / "reports" / "holdout_machine.json"))
    args = ap.parse_args()

    traces = load_jsonl(args.traces, fmt="auto")
    diagnoser = Diagnoser(registry=default_registry(), judge=make_judge(args.judge), use_judge=True)
    rows = []
    for trace in traces:
        res = diagnoser.diagnose(trace)
        rows.append({
            "trace_id": trace.trace_id,
            "task": trace.task,
            "machine": res.mode.value if res.mode else "pass",
            "source": res.source,
            "rule_id": (res.rationale or "").split("：")[0] if res.source == "rule" else "",
            "evidence": res.evidence[:4],
            "rationale": (res.rationale or "")[:300],
            "answer": (trace.answer() or "")[:200],
            "tools": [c.tool for c in trace.tool_calls],
            "n_steps": len(trace.tool_calls),
        })
        print(f"{trace.trace_id}  {rows[-1]['machine']:<18} {rows[-1]['source']:<6} "
              f"{'->'.join(rows[-1]['tools']) or 'no-tool'}  {rows[-1]['answer'][:40]!r}")

    Path(args.out).write_text(json.dumps({"judge": args.judge, "rows": rows},
                                         ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())