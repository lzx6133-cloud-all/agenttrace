"""把 reports/human_audit.json 渲染成一页可公开的复核记录。

    python scripts/render_human_audit.py
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "reports" / "human_audit.json"
OUT = ROOT / "reports" / "HUMAN_AUDIT.md"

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


def main() -> int:
    data = json.loads(SRC.read_text(encoding="utf-8"))
    rows = data["rows"]
    human_dist = data["human_distribution"]
    machine_dist = data["machine_distribution"]

    lines = [
        "# 30 条真实轨迹：人工复核记录",
        "",
        f"数据范围：`{data['scope']}`（`scripts/collect_traces.py` 让 qwen-plus 真跑出来的轨迹，"
        "不是构造样本）。",
        "",
        "| 指标 | 值 |",
        "| --- | --- |",
        f"| 样本数 | {data['n']} |",
        f"| 人工与机器一致率 | {data['agreement']:.3f} |",
        f"| Cohen's κ（八类多分类） | {data['kappa_multiclass']:.4f} |",
        f"| Cohen's κ（失败 / 正常 二分） | {data['kappa_fail_vs_pass']:.4f} |",
        "",
        "## 一个必须说明的限制：这 30 条被用来改过规则",
        "",
        "这 30 条的一致率是 **1.000**，看起来很漂亮，但它是**前视的**：",
        "`arguments.entity_not_found`、`retrieval.low_score` 的门、`wrong_tool.tool_mismatch` "
        "这三条规则，正是看了这 30 条里 c13 / c15 / c30 的误判之后写的。",
        "所以这个数字证明的是「规则能表达人的判断」，**不能**当作「在没见过的数据上也能到 1.0」。",
        "要验证泛化，得用留出的轨迹做，这件事还没做。",
        "",
        "## 分布",
        "",
        "| 类型 | 人工 | 机器 |",
        "| --- | ---: | ---: |",
    ]
    for mode in MODE_ZH:
        h = human_dist.get(mode, 0)
        m = machine_dist.get(mode, 0)
        if h or m:
            lines.append(f"| {MODE_ZH[mode]}（`{mode}`） | {h} | {m} |")

    lines += [
        "",
        "## 逐条",
        "",
        "| trace | 人工判定 | 机器判定 | 判定来源 | 依据（截断） |",
        "| --- | --- | --- | --- | --- |",
    ]
    for row in rows:
        gold = row["human_gold"]
        machine = row["machine"]
        ev = "；".join(row.get("evidence") or [])[:90].replace("|", "\\|")
        mark = "" if row["agree"] else " ⚠"
        lines.append(
            f"| `{row['trace_id']}` | {MODE_ZH.get(gold, gold)} | {MODE_ZH.get(machine, machine)}{mark} "
            f"| {row.get('source', '')} | {ev} |"
        )

    disagree = data.get("disagreements") or []
    lines += ["", "## 分歧", ""]
    if disagree:
        for d in disagree:
            lines.append(f"- `{d}`")
    else:
        lines.append("无。所有样本人工与机器判定一致（原因见上面的前视说明）。")

    lines += [
        "",
        "## 复现",
        "",
        "```bash",
        "python scripts/make_audit_sheet.py      # 生成 data/human_audit/review.md + labels.tsv",
        "python scripts/apply_human_labels.py    # 用当前分类器重跑，算 κ",
        "python scripts/render_human_audit.py    # 生成本文件",
        "```",
        "",
        "原始标注在 `data/human_audit/labels_final.tsv`，判定理由写在 `note` 列。",
        "",
    ]
    OUT.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {OUT} ({len(lines)} lines)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())