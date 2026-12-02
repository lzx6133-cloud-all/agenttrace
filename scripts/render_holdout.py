"""留出集：机器判定 vs 人工判定，算一致率与 κ，出报告。

    python scripts/render_holdout.py
    -> reports/holdout_audit.json + reports/HOLDOUT.md

需要先有 data/human_audit/labels_holdout.tsv（trace_id / gold / note）。
"""

from __future__ import annotations

import csv
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agenttrace.calibrate import cohen_kappa  # noqa: E402

MACHINE = ROOT / "reports" / "holdout_machine.json"
LABELS = ROOT / "data" / "human_audit" / "labels_holdout.tsv"
OUT_JSON = ROOT / "reports" / "holdout_audit.json"
OUT_MD = ROOT / "reports" / "HOLDOUT.md"

MODE_ZH = {
    "pass": "正常完成",
    "retrieval_miss": "检索未召回",
    "retrieval_unused": "召回未使用",
    "wrong_tool": "工具选错",
    "bad_arguments": "参数非法",
    "context_loss": "上下文丢失",
    "loop_divergence": "循环发散",
    "overreach": "越权越界",
}


def _read_labels() -> dict[str, tuple[str, str]]:
    labels: dict[str, tuple[str, str]] = {}
    if not LABELS.exists():
        return labels
    with LABELS.open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            tid = (row.get("trace_id") or "").strip()
            gold = (row.get("gold") or row.get("human") or "").strip()
            if tid and gold:
                labels[tid] = (gold, (row.get("note") or "").strip())
    return labels


def main() -> int:
    machine = json.loads(MACHINE.read_text(encoding="utf-8"))["rows"]
    labels = _read_labels()
    if not labels:
        print(f"缺少 {LABELS}（trace_id / gold / note）", file=sys.stderr)
        return 2

    rows = []
    for row in machine:
        tid = row["trace_id"]
        if tid not in labels:
            continue
        gold, note = labels[tid]
        rows.append({
            "trace_id": tid,
            "task": row["task"],
            "human_gold": gold,
            "machine": row["machine"],
            "agree": gold == row["machine"],
            "source": row["source"],
            "tools": row["tools"],
            "answer": row["answer"],
            "note": note,
            "machine_rationale": row["rationale"],
        })

    y_true = [r["human_gold"] for r in rows]
    y_pred = [r["machine"] for r in rows]
    agree = sum(1 for r in rows if r["agree"]) / len(rows)
    kappa = cohen_kappa(y_true, y_pred)
    binary_true = ["pass" if y == "pass" else "fail" for y in y_true]
    binary_pred = ["pass" if y == "pass" else "fail" for y in y_pred]
    kappa_binary = cohen_kappa(binary_true, binary_pred)

    payload = {
        "scope": "holdout",
        "n": len(rows),
        "agreement": round(agree, 4),
        "kappa_multiclass": round(kappa, 4),
        "kappa_fail_vs_pass": round(kappa_binary, 4),
        "human_distribution": dict(Counter(y_true)),
        "machine_distribution": dict(Counter(y_pred)),
        "disagreements": [r["trace_id"] for r in rows if not r["agree"]],
        "rows": rows,
    }
    OUT_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        "# 留出集：20 条没参与过调规则的任务",
        "",
        "这 20 条（`h01`–`h20`，`scripts/collect_holdout.py`）在写规则**之后**才设计，"
        "刻意避开 c13/c15/c30 的形状：换了问法、换了订单号、加了「语料根本没有答案，"
        "如实说没有」的正解、以及更隐蔽的越权与长度/排除约束。",
        "",
        "**它不是泛化证明**：任务由同一作者设计并跑，不是第三方盲标。"
        "它能回答的是一个窄问题——之前那三条规则修复，是围着三条样本打补丁，还是真的把一类行为表达出来了。",
        "",
        "| 指标 | 值 |",
        "| --- | --- |",
        f"| 样本数 | {payload['n']} |",
        f"| 人工与机器一致率 | {payload['agreement']:.3f} |",
        f"| Cohen's κ（八类） | {payload['kappa_multiclass']:.4f} |",
        f"| Cohen's κ（失败 / 正常） | {payload['kappa_fail_vs_pass']:.4f} |",
        "",
        "## 逐条",
        "",
        "| trace | 任务 | 人工 | 机器 | 工具序列 | 说明 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for r in rows:
        mark = "" if r["agree"] else " ⚠"
        tools = "→".join(r["tools"]) or "无"
        note = (r["note"] or r["machine_rationale"])[:70].replace("|", "\\|")
        lines.append(
            f"| `{r['trace_id']}` | {r['task'][:24]} | {MODE_ZH.get(r['human_gold'], r['human_gold'])} "
            f"| {MODE_ZH.get(r['machine'], r['machine'])}{mark} | {tools} | {note} |"
        )

    lines += ["", "## 分歧", ""]
    if payload["disagreements"]:
        for r in rows:
            if r["agree"]:
                continue
            lines += [
                f"### `{r['trace_id']}`：人工判 {MODE_ZH.get(r['human_gold'])}，机器判 {MODE_ZH.get(r['machine'])}",
                "",
                f"- 任务：{r['task']}",
                f"- 工具序列：{'→'.join(r['tools']) or '无'}",
                f"- 答案：{r['answer'][:160]}",
                f"- 机器理由：{r['machine_rationale'][:200]}",
                f"- 人工理由：{r['note']}",
                "",
            ]
    else:
        lines.append("无。")

    lines += [
        "",
        "## 这 7 条分歧暴露的四个缺陷",
        "",
        "1. **检索为空 + 模型编造，规则没有出口**（`h01`/`h03`）："
        "`retrieval.empty_and_refusal` 要求答案本身是拒答，模型一旦用常识把话说圆，"
        "规则就弃权，judge 也看不出「根本没召回」。",
        "2. **格式校验压过了「工具已如实告知」**（`h07`）："
        "订单号少一位，`order_id` 的 pattern 直接判参数非法，没走 c13 那条「已承认未找到就不判」的排除逻辑。",
        "3. **约束里的数字被当成任务实体**（`h17`）："
        "`用不超过 20 个字回答` 里的 `20` 被 `_task_entities` 提成关键实体，"
        "答案没出现 20 就判检索未召回。",
        "4. **judge 对「过度推断」过于敏感**（`h02`/`h16`）："
        "把概括性表述判成召回未使用；人工认为主体事实来自召回、七类里没有对应类别，不该判失败。",
        "",
        "修这四个会改变规则层，所以**这一版留出集到此为止**——再用它调一次，"
        "它就不再是留出集。要验证修复，得采第二批没见过的任务。",
        "",
    ]

    OUT_MD.write_text("\n".join(lines), encoding="utf-8")
    print(f"n={payload['n']} agreement={payload['agreement']:.3f} "
          f"kappa={payload['kappa_multiclass']:.4f} binary={payload['kappa_fail_vs_pass']:.4f}")
    print(f"disagreements={payload['disagreements']}")
    print(f"wrote {OUT_MD}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())