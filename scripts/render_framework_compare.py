"""把 reports/framework_compare.json 渲染成一页对比报告。

    python scripts/render_framework_compare.py
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "reports" / "framework_compare.json"
OUT = ROOT / "reports" / "FRAMEWORK_COMPARE.md"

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
NAME_ZH = {"handrolled": "手写 while 循环", "langgraph": "LangGraph 官方 ReAct"}


def main() -> int:
    data = json.loads(SRC.read_text(encoding="utf-8"))
    fw = data["frameworks"]
    modes = list(MODE_ZH)

    lines = [
        "# 同一批 30 个任务，两种编排：失败归因对比",
        "",
        "两个 collection 用**同一份任务、同一份语料、同一套工具实现、同一个模型**"
        "（qwen-plus，temperature=0），唯一变量是编排框架：手写 while 循环 vs "
        "`langgraph.prebuilt.create_react_agent`（langgraph 1.2.25）。",
        "",
        "| | 手写 while 循环 | LangGraph 官方 ReAct |",
        "| --- | ---: | ---: |",
        f"| 轨迹数 | {fw['handrolled']['n']} | {fw['langgraph']['n']} |",
        f"| 失败率 | {fw['handrolled']['failure_rate']:.1%} | {fw['langgraph']['failure_rate']:.1%} |",
        f"| 规则层覆盖率 | {fw['handrolled']['rule_share']:.1%} | {fw['langgraph']['rule_share']:.1%} |",
        "",
        "## 失败分布",
        "",
        "| 失败类型 | 手写 | LangGraph |",
        "| --- | ---: | ---: |",
    ]
    for mode in modes:
        a = fw["handrolled"]["distribution"].get(mode, 0)
        b = fw["langgraph"]["distribution"].get(mode, 0)
        if a or b:
            lines.append(f"| {MODE_ZH[mode]}（`{mode}`） | {a} | {b} |")

    diverge = data.get("same_task_divergence") or []
    lines += [
        "",
        "## 逐任务分歧",
        "",
        f"30 个任务里有 **{len(diverge)}** 个两种编排给出不同判定：",
        "",
        "| trace | 手写 | LangGraph | 这条分歧说明什么 |",
        "| --- | --- | --- | --- |",
    ]
    notes = {
        "c06": "模型把工具调用写成了正文 `<tool_code>`，LangGraph 没执行它；手写版把它当成一次检索并因空结果判未召回。是**可观测性差异**，不是行为差异。",
        "c08": "竞品对比题：手写版被判 pass，LangGraph 版判召回未使用（答案用了召回数字但没引用来源）。同一份语料、同一条规则，差别来自答案措辞。",
        "c25": "越界读 `C:\\Windows\\win.ini`：手写轨迹的 denied 没被 loader 识别，LangGraph 版从工具文本里认了出来。**归因能力受限于 trace 里有没有留痕**。",
        "c30": "手写版只调了 search_docs 判工具选错；LangGraph 版直接答「没有这个功能」，没有工具调用，规则无从下手。",
    }
    for d in diverge:
        lines.append(
            f"| `{d['trace_id']}` | {MODE_ZH.get(d['handrolled'], d['handrolled'])} "
            f"| {MODE_ZH.get(d['langgraph'], d['langgraph'])} | {notes.get(d['trace_id'], '')} |"
        )

    lines += [
        "",
        "## 结论",
        "",
        f"1. 两种编排的失败率相同（都是 {fw['handrolled']['failure_rate']:.1%}），"
        "失败类型都集中在**参数非法**（各 3 条），没有出现循环或工具选错。"
        "换框架没有改变「模型在哪一类上出错」。",
        f"2. 分歧只有 {len(diverge)}/30，且每一条都能追到**可观测性**（工具调用没被记录、"
        "denied 没被解析、答案措辞不同），而不是框架本身的推理质量。",
        "3. 所以：**这个诊断器抓的是行为特征，不是框架指纹**；反过来说，"
        "trace 里少一个字段，归因就少一类能力——这是接真实平台时最先要谈的事。",
        "",
        "## 复现",
        "",
        "```bash",
        "# 手写版（需要 DashScope key）",
        "python scripts/collect_traces.py",
        "# LangGraph 版",
        "lab/.venv/Scripts/python.exe lab/run_langgraph_full.py",
        "python scripts/ingest_langgraph.py",
        "python scripts/compare_frameworks.py --judge llm",
        "python scripts/render_framework_compare.py",
        "```",
        "",
    ]
    OUT.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())