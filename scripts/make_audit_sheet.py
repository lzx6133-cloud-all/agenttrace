"""生成人工复核表：把每条轨迹摊开，留出 human_gold 空白。

产物：
    data/human_audit/review.md    可读版（任务 / 工具链 / 答案 / 机器判定 / 依据）
    data/human_audit/labels.tsv   要你填的版本（只在有异议时改 human_gold）

填完跑：
    python scripts/apply_human_labels.py
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from agenttrace.classify import Diagnoser  # noqa: E402
from agenttrace.judge import make_judge  # noqa: E402
from agenttrace.schema import Trace  # noqa: E402
from agenttrace.taxonomy import label  # noqa: E402
from collect_traces import REGISTRY  # noqa: E402

MODES = [
    ("retrieval_miss", "检索未召回：该找到的没找到"),
    ("retrieval_unused", "召回未使用：找到了但没用"),
    ("wrong_tool", "工具选错：该调 A 调了 B"),
    ("bad_arguments", "参数非法：工具对、参数错"),
    ("context_loss", "上下文丢失：忘了前面的约束"),
    ("loop_divergence", "循环/发散：反复重试同一动作"),
    ("overreach", "越权/越界：超出权限或任务边界"),
    ("pass", "通过：没有失败"),
]


def clip(text: str, n: int = 320) -> str:
    text = (text or "").replace("\n", " ").strip()
    return text if len(text) <= n else text[:n] + "…"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--judge", default="llm")
    ap.add_argument("--traces", default=str(ROOT / "traces" / "collected" / "traces.jsonl"))
    ap.add_argument("--out", default=str(ROOT / "data" / "human_audit"))
    args = ap.parse_args()

    traces = [Trace.model_validate_json(line) for line in
              Path(args.traces).read_text(encoding="utf-8").splitlines() if line.strip()]
    diagnoser = Diagnoser(registry=REGISTRY, judge=make_judge(args.judge), use_judge=True)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    md = [
        "# 人工复核表",
        "",
        "机器判定来自 `agenttrace classify`（judge = llm）。**你的任务：只改你不同意的那些行。**",
        "",
        "改法：在 `labels.tsv` 的 `human_gold` 列填类别代码；同意的行留空（脚本会沿用机器判定）。",
        "",
        "类别代码：" + "；".join(f"`{k}` = {v.split('：')[0]}" for k, v in MODES),
        "",
        "---",
        "",
    ]
    rows = ["trace_id\ttask\tmachine_mode\thuman_gold\thuman_note"]

    for trace in traces:
        res = diagnoser.diagnose(trace)
        mode = res.mode.value if res.mode else "pass"
        label_zh = label(res.mode) if res.mode else "通过"
        md.append(f"## {trace.trace_id} · {trace.task}")
        md.append("")
        md.append(f"**机器判定：** `{mode}`（{label_zh}，来源 `{res.source}`，置信 {res.confidence:.2f}）")
        if res.evidence:
            md.append("")
            md.append("**依据：**")
            for item in res.evidence[:3]:
                md.append(f"- {clip(item, 200)}")
        md.append("")
        md.append("**工具链：**")
        md.append("")
        if trace.tool_calls:
            md.append("| step | 工具 | 参数 | 状态 | 返回 |")
            md.append("|---:|---|---|---|---|")
            for call in trace.tool_calls:
                args_txt = clip(json.dumps(call.arguments, ensure_ascii=False), 120).replace("|", "\\|")
                result_txt = clip(call.result_text(limit=200), 160).replace("|", "\\|")
                md.append(f"| {call.step} | `{call.tool}` | {args_txt} | {call.status} | {result_txt} |")
        else:
            md.append("_（没有调用任何工具）_")
        md.append("")
        md.append(f"**最终答案：** {clip(trace.answer(), 600) or '（空）'}")
        md.append("")
        md.append("---")
        md.append("")

        rows.append(
            "\t".join([
                trace.trace_id,
                trace.task.replace("\t", " "),
                mode,
                "",
                "",
            ])
        )

    (out / "review.md").write_text("\n".join(md), encoding="utf-8")
    (out / "labels.tsv").write_text("\n".join(rows) + "\n", encoding="utf-8")

    from collections import Counter

    dist = Counter(r.split("\t")[2] for r in rows[1:])
    print(f"wrote {out / 'review.md'}（{len(traces)} 条）")
    print(f"wrote {out / 'labels.tsv'}")
    print("机器分布：" + "、".join(f"{k} {v}" for k, v in dist.most_common()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())