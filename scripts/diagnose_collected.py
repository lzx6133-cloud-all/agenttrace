"""对采集到的真实轨迹跑一遍诊断，输出分布与证据。

    python scripts/diagnose_collected.py              # 默认启发式 judge
    python scripts/diagnose_collected.py --judge llm  # 真模型 judge
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from agenttrace.classify import Diagnoser  # noqa: E402
from agenttrace.judge import make_judge  # noqa: E402
from agenttrace.schema import Trace  # noqa: E402
from agenttrace.taxonomy import TAXONOMY, label  # noqa: E402
from collect_traces import REGISTRY  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--judge", default="heuristic", choices=["heuristic", "llm"])
    ap.add_argument("--traces", default=str(ROOT / "traces" / "collected" / "traces.jsonl"))
    ap.add_argument("--out", default=str(ROOT / "reports" / "collected_diagnosis.md"))
    args = ap.parse_args()

    traces = [Trace.model_validate_json(line) for line in
              Path(args.traces).read_text(encoding="utf-8").splitlines() if line.strip()]
    diagnoser = Diagnoser(registry=REGISTRY, judge=make_judge(args.judge), use_judge=True)
    results = [(t, diagnoser.diagnose(t)) for t in traces]

    counts = Counter((r.mode or "pass") for _, r in results)
    counts = Counter({(k.value if hasattr(k, "value") else k): v for k, v in counts.items()})
    sources = Counter(r.source for _, r in results)

    lines = [
        "# 真实采集轨迹的失败分布",
        "",
        f"- 轨迹：{len(traces)} 条（`scripts/collect_traces.py` 现场生成）",
        f"- judge：{args.judge}",
        f"- 判定来源：" + "、".join(f"`{k}` {v}" for k, v in sources.items()),
        "",
        "| 失败类型 | 条数 | 占比 |",
        "|---|---:|---:|",
    ]
    for mode in list(TAXONOMY) + ["pass"]:
        n = counts.get(mode, 0)
        label_zh = label(mode) if mode in TAXONOMY else "通过"
        lines.append(f"| {label_zh} | {n} | {n / len(traces):.1%} |")

    lines += ["", "## 逐条结果", "", "| id | 步数 | 判定 | 来源 | 依据 |", "|---|---:|---|---|---|"]
    for trace, res in results:
        ev = "；".join(res.evidence[:2]).replace("|", "\\|")[:120] or "-"
        mode_txt = res.mode.value if res.mode else "pass"
        lines.append(
            f"| {trace.trace_id} | {len(trace.tool_calls)} | {mode_txt} | {res.source} | {ev} |"
        )

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {out}")
    print(json.dumps(dict(counts), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())