"""Failure-distribution report generation (Markdown + JSON)."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime
from typing import Any, Callable

from agenttrace.calibrate import KAPPA_THRESHOLD, wilson_ci
from agenttrace.classify import Diagnoser
from agenttrace.schema import FAILURE_MODES, FailureMode, Trace


def _pct(x: float) -> str:
    return f"{x * 100:.1f}%"


def summarize(name: str, traces: list[Trace], diagnoser: Diagnoser) -> dict[str, Any]:
    results = diagnoser.diagnose_many(traces)
    n = len(results)
    failed = [r for r in results if r.mode is not None]
    by_mode: Counter[FailureMode] = Counter(r.mode for r in failed if r.mode)
    examples: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in failed:
        if r.mode and len(examples[r.mode.value]) < 2:
            examples[r.mode.value].append(
                {
                    "trace_id": r.trace_id,
                    "source": r.source,
                    "confidence": round(r.confidence, 3),
                    "rationale": r.rationale,
                    "evidence": r.evidence[:3],
                }
            )
    lo, hi = wilson_ci(len(failed), n)
    distribution = {}
    for mode in FAILURE_MODES:
        count = by_mode.get(mode, 0)
        clo, chi = wilson_ci(count, n)
        distribution[mode.value] = {
            "label_zh": mode.label_zh,
            "count": count,
            "share_of_all": round(count / n, 4) if n else 0.0,
            "share_of_failures": round(count / len(failed), 4) if failed else 0.0,
            "ci95": [round(clo, 4), round(chi, 4)],
        }
    return {
        "name": name,
        "n": n,
        "n_failed": len(failed),
        "n_pass": n - len(failed),
        "failure_rate": round(len(failed) / n, 4) if n else 0.0,
        "failure_rate_ci95": [round(lo, 4), round(hi, 4)],
        "distribution": distribution,
        "by_mode": {m.value: by_mode.get(m, 0) for m in FAILURE_MODES},
        "examples": dict(examples),
        "coverage": diagnoser.coverage(),
        "source_mix": dict(Counter(r.source for r in results)),
    }


def build_report(
    collections: dict[str, list[Trace]],
    factory: Callable[[], Diagnoser],
    metrics: dict[str, Any] | None = None,
    provenance: dict[str, str] | None = None,
) -> dict[str, Any]:
    projects = {name: summarize(name, traces, factory()) for name, traces in collections.items()}
    all_traces = [t for traces in collections.values() for t in traces]
    overall = summarize("__overall__", all_traces, factory())
    overall.pop("examples", None)
    return {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "projects": projects,
        "overall": overall,
        "metrics": metrics,
        "provenance": provenance or {},
        "kappa_threshold": KAPPA_THRESHOLD,
    }


def _tldr(report: dict[str, Any]) -> list[str]:
    overall = report["overall"]
    dist = overall["distribution"]
    ranked = sorted(dist.items(), key=lambda kv: -kv[1]["count"])
    top_mode, top = ranked[0]
    top_count = top["count"]
    tied = [v["label_zh"] for m, v in ranked if v["count"] == top_count]
    top_label = " / ".join(tied) if len(tied) > 1 else top["label_zh"]
    lines = [
        f"总体：{overall['n']} 条轨迹中 {overall['n_failed']} 条失败"
        f"（{_pct(overall['failure_rate'])}，95% CI {_pct(overall['failure_rate_ci95'][0])}–"
        f"{_pct(overall['failure_rate_ci95'][1])}）。",
        f"最大失败类：**{top_label}**（各 {top_count} 条，占失败 "
        f"{_pct(top['share_of_failures'])}）。"
        if len(tied) > 1
        else f"最大失败类：**{top_label}**（{top_count} 条，占失败 "
        f"{_pct(top['share_of_failures'])}）。",
    ]
    project_names = list(report["projects"])
    if len(project_names) >= 2:
        a, b = project_names[0], project_names[1]
        diffs = []
        for mode in FAILURE_MODES:
            sa = report["projects"][a]["distribution"][mode.value]["share_of_all"]
            sb = report["projects"][b]["distribution"][mode.value]["share_of_all"]
            diffs.append((abs(sa - sb), mode, sa, sb))
        _, mode, sa, sb = max(diffs)
        lines.append(
            f"项目差异最大：**{mode.label_zh}** —— {a} {_pct(sa)} vs {b} {_pct(sb)}，"
            f"说明两个 Agent 的薄弱环节不同，通用“通过率”会把它们平均掉。"
        )
    judge = (report.get("metrics") or {}).get("judge") or {}
    if judge.get("kappa") is not None:
        ref = "、".join(judge.get("reference_only") or []) or "无"
        lines.append(
            f"judge 校准：Cohen's kappa = **{judge['kappa']:.2f}**"
            f"（n={judge['scope_n']}，仅规则弃权子集）；降级为参考的类：{ref}。"
        )
    return lines


def render_markdown(report: dict[str, Any]) -> str:
    overall = report["overall"]
    projects: dict[str, Any] = report["projects"]
    metrics = report.get("metrics") or {}
    out: list[str] = []
    add = out.append

    add("# Agent 失败分布报告")
    add("")
    add(f"生成时间：`{report['generated_at']}` · 分类器：`agenttrace` · "
        f"规模：{overall['n']} 条轨迹 / {len(projects)} 个项目")
    add("")
    add("> 本报告由 `make report` 从仓库内 fixture 一键生成，所有数字可复算。"
        "轨迹为脱敏重放样本，不含第三方用户数据。")
    add("")
    add("## TL;DR")
    add("")
    for line in _tldr(report):
        add(f"- {line}")
    add("")

    add("## 数据来源与边界")
    add("")
    prov = report.get("provenance") or {}
    if prov:
        for key, value in prov.items():
            add(f"- **{key}**：{value}")
    else:
        add("- 轨迹由 `scripts/build_traces.py` 生成，属于可复现的重放 fixture。")
    add("- 分类器无法判断的证据（召回分数缺失、未声明 allow/deny 列表）在报告中按 `unknown` 处理，不作推断。")
    add(f"- judge 仅在规则层弃权的子集上计算 kappa；阈值 κ ≥ {report.get('kappa_threshold', KAPPA_THRESHOLD)}，"
        "低于阈值的类只作参考，不进入门禁。")
    add("")

    add("## 方法与覆盖")
    add("")
    cov = overall["coverage"]
    add(f"- 规则层命中 **{cov['rule']}** 条（{_pct(cov['rule_share'])}），"
        f"judge 判定 **{cov['judge']}** 条（{_pct(cov['judge_share'])}），"
        f"弃权 **{cov['abstain']}** 条。")
    if metrics:
        add(f"- 标注集上七类 macro-F1 = **{metrics['macro_f1_seven']:.3f}**，"
            f"F1 ≥ 0.7 的类数 = **{metrics['classes_at_or_above_0_7']}/7**。")
        judge = metrics.get("judge") or {}
        if judge.get("kappa") is not None:
            add(f"- judge：`{judge['backend']}`，κ = **{judge['kappa']:.3f}**"
                f"（n={judge['scope_n']}，agreement={_pct(judge['agreement'] or 0)}）。")
        ref = judge.get("reference_only") or []
        if ref:
            add(f"- 已降级为参考的模式：{', '.join(f'`{r}`' for r in ref)}。")
    add("")

    add("## 七类失败分布（合并）")
    add("")
    add("| 失败类型 | 数量 | 占全部 | 占失败 | 95% CI（占全部） |")
    add("|---|---:|---:|---:|---|")
    for mode in FAILURE_MODES:
        d = overall["distribution"][mode.value]
        add(
            f"| {d['label_zh']} `{mode.value}` | {d['count']} | {_pct(d['share_of_all'])} | "
            f"{_pct(d['share_of_failures'])} | {_pct(d['ci95'][0])}–{_pct(d['ci95'][1])} |"
        )
    add(f"| **失败合计** | **{overall['n_failed']}** | **{_pct(overall['failure_rate'])}** | 100% | "
        f"{_pct(overall['failure_rate_ci95'][0])}–{_pct(overall['failure_rate_ci95'][1])} |")
    add("")

    add("## 项目对比")
    add("")
    header = "| 失败类型 | " + " | ".join(f"{name} (n={p['n']})" for name, p in projects.items()) + " |"
    add(header)
    add("|---|" + "---:|" * len(projects))
    for mode in FAILURE_MODES:
        cells = []
        for p in projects.values():
            d = p["distribution"][mode.value]
            cells.append(f"{d['count']} ({_pct(d['share_of_all'])})")
        add(f"| {mode.label_zh} | " + " | ".join(cells) + " |")
    add("| **失败率** | " + " | ".join(
        f"**{_pct(p['failure_rate'])}**" for p in projects.values()) + " |")
    add("")

    add("## 证据样例")
    add("")
    for name, project in projects.items():
        add(f"### {name}")
        add("")
        ranked = sorted(
            project["distribution"].items(), key=lambda kv: -kv[1]["count"]
        )
        shown = 0
        for mode_value, d in ranked:
            if d["count"] == 0 or shown >= 3:
                continue
            example = (project["examples"].get(mode_value) or [None])[0]
            if not example:
                continue
            shown += 1
            add(f"- **{d['label_zh']}** ×{d['count']} — `{example['trace_id']}`"
                f"（{example['source']}，conf {example['confidence']}）：{example['rationale']}")
            for ev in example["evidence"]:
                add(f"  - {ev}")
        add("")

    add("## 可执行结论")
    add("")
    for name, project in projects.items():
        ranked = sorted(project["distribution"].items(), key=lambda kv: -kv[1]["count"])
        top_value, top = ranked[0]
        if top["count"] == 0:
            continue
        reduction = top["count"] / project["n"] if project["n"] else 0
        share_of_fail = top["count"] / project["n_failed"] if project["n_failed"] else 0
        add(f"- **{name}**：先修 `{top_value}`（{top['label_zh']}，{top['count']} 条，"
            f"占全部 {_pct(reduction)}、占该项目失败 {_pct(share_of_fail)}）。若该类全部修复，失败率从 "
            f"{_pct(project['failure_rate'])} 降至约 {_pct(project['failure_rate'] - reduction)}。")
    add("- 修复顺序应按“占比 × 修复成本”排，而不是按失败总数排；参数类问题通常改 schema/提示词即可，"
        "循环类往往要先改控制器。")
    add("")

    add("## 局限")
    add("")
    add("- 规则层依赖 `allowed_tools` / `forbidden_tools` / `granted_scopes` 声明；缺失时只能降级为弱信号。")
    add("- 离线 judge 只做词面重叠与显式约束解析，同义改写会误判，这正是需要 kappa 的原因。")
    add("- 轨迹 fixture 规模为百条量级，置信区间较宽；结论应读作方向性而非精确值。")
    add("- 七类之外仍有长尾（规划错误、工具返回被误读等），当前版本不覆盖。")
    add("")

    add("## 复现")
    add("")
    add("```bash")
    add("make install   # pip install -e \".[dev]\"")
    add("make data      # 重建标注集 / 中文用例集 / 轨迹 fixture")
    add("make report    # 重新生成本报告与 reports/metrics.json")
    add("```")
    add("")
    return "\n".join(out)