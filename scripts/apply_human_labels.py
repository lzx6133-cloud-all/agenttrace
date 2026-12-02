"""把人工复核结果和机器判定对比，算一致性。

    python scripts/apply_human_labels.py

读 data/human_audit/labels.tsv（human_gold 为空时沿用 machine_mode），
用**当前**分类器重跑一遍，输出 reports/human_audit.json。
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

from agenttrace.calibrate import cohen_kappa  # noqa: E402
from agenttrace.classify import Diagnoser  # noqa: E402
from agenttrace.judge import make_judge  # noqa: E402
from agenttrace.schema import Trace  # noqa: E402
from collect_traces import REGISTRY  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--judge", default="llm")
    ap.add_argument("--labels", default=str(ROOT / "data" / "human_audit" / "labels.tsv"))
    ap.add_argument("--traces", default=str(ROOT / "traces" / "collected" / "traces.jsonl"))
    ap.add_argument("--out", default=str(ROOT / "reports" / "human_audit.json"))
    args = ap.parse_args()

    human: dict[str, str] = {}
    for i, line in enumerate(Path(args.labels).read_text(encoding="utf-8").splitlines()):
        if i == 0 or not line.strip():
            continue
        cols = line.split("\t")
        human[cols[0]] = (cols[3] or cols[2]).strip()

    traces = [Trace.model_validate_json(line) for line in
              Path(args.traces).read_text(encoding="utf-8").splitlines() if line.strip()]
    diagnoser = Diagnoser(registry=REGISTRY, judge=make_judge(args.judge), use_judge=True)

    y_true, y_pred, rows = [], [], []
    for trace in traces:
        if trace.trace_id not in human:
            continue
        res = diagnoser.diagnose(trace)
        pred = res.mode.value if res.mode else "pass"
        gold = human[trace.trace_id]
        y_true.append(gold)
        y_pred.append(pred)
        rows.append({
            "trace_id": trace.trace_id,
            "human_gold": gold,
            "machine": pred,
            "agree": gold == pred,
            "source": res.source,
            "evidence": res.evidence[:2],
        })

    agree = sum(1 for r in rows if r["agree"])
    n = len(rows)
    kappa = cohen_kappa(y_true, y_pred)

    # 只看失败/通过的二分类一致性 —— 面试里更常问的是「能不能识别出这是一次失败」
    binary_true = ["pass" if g == "pass" else "fail" for g in y_true]
    binary_pred = ["pass" if p == "pass" else "fail" for p in y_pred]
    kappa_binary = cohen_kappa(binary_true, binary_pred)

    out = {
        "scope": "collected",
        "n": n,
        "agreement": round(agree / n, 4) if n else 0.0,
        "kappa_multiclass": round(kappa, 4),
        "kappa_fail_vs_pass": round(kappa_binary, 4),
        "human_distribution": dict(Counter(y_true)),
        "machine_distribution": dict(Counter(y_pred)),
        "disagreements": [r for r in rows if not r["agree"]],
        "rows": rows,
    }
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"n={n}  agreement={out['agreement']:.3f}  kappa(multi)={out['kappa_multiclass']:.4f}  "
          f"kappa(fail/pass)={out['kappa_fail_vs_pass']:.4f}")
    for row in out["disagreements"]:
        print(f"  [x] {row['trace_id']}: 人工={row['human_gold']} 机器={row['machine']}")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())