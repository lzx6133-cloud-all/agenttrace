"""Command line interface.

    agenttrace taxonomy
    agenttrace classify --trace trace.json
    agenttrace eval --dataset data/annotated/seed150.jsonl
    agenttrace report --traces traces --out reports
"""

import json
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from agenttrace import __version__
from agenttrace.calibrate import KAPPA_THRESHOLD, evaluate
from agenttrace.classify import Diagnoser
from agenttrace.judge import JUDGE_MODES, JudgeUnavailable, make_judge
from agenttrace.loaders import load_annotated, load_collection, load_trace
from agenttrace.registry import ToolRegistry, default_registry
from agenttrace.report import build_report, render_markdown
from agenttrace.schema import FAILURE_MODES, FailureMode
from agenttrace.taxonomy import render_markdown_table

app = typer.Typer(
    no_args_is_help=True,
    add_completion=False,
    help="AgentTrace：把 Agent 运行轨迹归入七类失败模式。",
)
console = Console()


def _version_callback(value: bool) -> None:
    if value:
        console.print(f"agenttrace {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: bool = typer.Option(
        False, "--version", callback=_version_callback, is_eager=True, help="打印版本并退出"
    ),
) -> None:
    """AgentTrace CLI."""


def _registry(path: Optional[str]) -> ToolRegistry:
    return ToolRegistry.from_json(path) if path else default_registry()


def _make_diagnoser(
    judge_kind: str,
    registry: ToolRegistry,
    use_judge: bool,
    reference_only: set[FailureMode],
    votes: int = 1,
) -> Diagnoser:
    judge = None
    if use_judge:
        try:
            judge = make_judge(judge_kind, votes=votes)
        except JudgeUnavailable as exc:
            console.print(f"[yellow]judge 不可用，降级为 heuristic：{exc}[/yellow]")
            judge = make_judge("heuristic")
    return Diagnoser(
        registry=registry,
        judge=judge,
        use_judge=use_judge,
        reference_only_modes=reference_only,
    )


def _reference_only_from(metrics: dict, threshold: float = KAPPA_THRESHOLD) -> set[FailureMode]:
    found: set[FailureMode] = set()
    per_class = (metrics.get("judge") or {}).get("kappa_per_class") or {}
    for mode in JUDGE_MODES:
        entry = per_class.get(mode.value) or {}
        kappa = entry.get("kappa")
        if kappa is not None and kappa < threshold:
            found.add(mode)
    return found


@app.command()
def taxonomy() -> None:
    """打印七类失败分类体系。"""
    console.print(Panel(render_markdown_table(), title="七类失败模式", expand=False))


@app.command()
def classify(
    trace: str = typer.Option(..., "--trace", "-t", help="单条轨迹 JSON 文件"),
    fmt: str = typer.Option("auto", "--format", help="auto|openai|langfuse|generic"),
    judge_kind: str = typer.Option("heuristic", "--judge", help="heuristic|llm"),
    registry_path: Optional[str] = typer.Option(None, "--registry", help="自定义工具注册表 JSON"),
    no_judge: bool = typer.Option(False, "--no-judge", help="只用规则层，弃权即通过"),
    as_json: bool = typer.Option(False, "--json", help="输出 JSON"),
) -> None:
    """诊断一条轨迹。"""
    payload = json.loads(Path(trace).read_text(encoding="utf-8"))
    item = load_trace(payload, fmt)
    diagnoser = _make_diagnoser(judge_kind, _registry(registry_path), not no_judge, set())
    result = diagnoser.diagnose(item)
    if as_json:
        console.print_json(json.dumps(result.model_dump(mode="json"), ensure_ascii=False))
        return
    mode = result.mode.label_zh if result.mode else "通过 / 未发现失败"
    table = Table(title=f"{item.trace_id} → {mode}", show_header=False, box=None)
    table.add_row("来源", result.source)
    table.add_row("置信度", f"{result.confidence:.2f}")
    table.add_row("判定理由", result.rationale)
    table.add_row("证据", "\n".join(f"• {e}" for e in result.evidence) or "—")
    console.print(table)


@app.command("eval")
def eval_command(
    dataset: str = typer.Option("data/annotated/seed150.jsonl", "--dataset", help="标注集 JSONL"),
    judge_kind: str = typer.Option("heuristic", "--judge", help="heuristic|llm"),
    registry_path: Optional[str] = typer.Option(None, "--registry"),
    out: str = typer.Option("reports/metrics.json", "--out"),
    enforce_reference: bool = typer.Option(
        True, "--enforce-reference/--no-enforce-reference", help="kappa<0.6 的类降级为参考"
    ),
    kappa_threshold: float = typer.Option(
        KAPPA_THRESHOLD, "--kappa-threshold", help="降级门槛，默认 0.6"
    ),
    votes: int = typer.Option(
        1, "--votes", help="LLM judge 采样次数，>1 时多数投票（单次调用不稳定）"
    ),
) -> None:
    """在人工标注集上评估分类器，计算 F1 与 Cohen's kappa。"""
    traces, annotations = load_annotated(dataset)
    registry = _registry(registry_path)

    relaxed = evaluate(
        traces, annotations, _make_diagnoser(judge_kind, registry, True, set(), votes)
    )
    reference_only = (
        _reference_only_from(relaxed, kappa_threshold) if enforce_reference else set()
    )
    metrics = (
        evaluate(
            traces,
            annotations,
            _make_diagnoser(judge_kind, registry, True, reference_only, votes),
            kappa_threshold,
        )
        if reference_only
        else relaxed
    )
    metrics["relaxed_judge"] = relaxed["judge"]
    metrics["reference_only_modes"] = sorted(m.value for m in reference_only)
    if reference_only:
        # 降级后该类不再参与 judge 判定，故 judge 域的 per-class kappa 里不再出现它；
        # 这里显式记录「它是因为 kappa 低才消失的」，避免读者误读成「kappa 变好了」。
        metrics["degradation"] = {
            "threshold": kappa_threshold,
            "modes": sorted(m.value for m in reference_only),
            "kappa_before_degrade": {
                m.value: relaxed["judge"]["kappa_per_class"].get(m.value, {}).get("kappa")
                for m in reference_only
            },
            "note": "被降级的类不再进入 judge 域，因此 judge.reference_only 为空是预期结果",
        }

    table = Table(title=f"标注集评估（n={metrics['dataset']['n']}）")
    table.add_column("失败类型")
    table.add_column("support", justify="right")
    table.add_column("precision", justify="right")
    table.add_column("recall", justify="right")
    table.add_column("F1", justify="right")
    for mode in FAILURE_MODES:
        row = metrics["per_class"][mode.value]
        style = "green" if row["f1"] >= 0.7 else ("yellow" if row["f1"] >= 0.5 else "red")
        table.add_row(
            f"{mode.label_zh} `{mode.value}`",
            str(row["support"]),
            f"{row['precision']:.3f}",
            f"{row['recall']:.3f}",
            f"[{style}]{row['f1']:.3f}[/{style}]",
        )
    console.print(table)

    judge = metrics["judge"]
    console.print(
        f"\nmacro-F1(7) = [bold]{metrics['macro_f1_seven']:.3f}[/bold] · "
        f"F1≥0.7 的类 = [bold]{metrics['classes_at_or_above_0_7']}/7[/bold] · "
        f"judge = {judge['backend']} · kappa = "
        f"[bold]{judge['kappa'] if judge['kappa'] is not None else 'n/a'}[/bold] "
        f"(n={judge['scope_n']})"
    )
    if reference_only:
        console.print(
            f"[yellow]已降级为参考（kappa<{kappa_threshold:.2f}）："
            f"{', '.join(m.value for m in reference_only)}[/yellow]"
        )
    if metrics.get("coverage"):
        cov = metrics["coverage"]
        console.print(
            f"覆盖：规则 {cov['rule']} / judge {cov['judge']} / 弃权 {cov['abstain']} "
            f"(rule share {cov['rule_share']:.0%})"
        )

    out_path = Path(out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    console.print(f"指标已写入 [green]{out_path}[/green]")


@app.command()
def report(
    traces: str = typer.Option("traces", "--traces", help="轨迹目录或 JSONL 文件"),
    out: str = typer.Option("reports", "--out", help="报告输出目录"),
    dataset: str = typer.Option("data/annotated/seed150.jsonl", "--dataset", help="标注集（用于校准）"),
    judge_kind: str = typer.Option("heuristic", "--judge", help="heuristic|llm"),
    registry_path: Optional[str] = typer.Option(None, "--registry"),
    provenance: Optional[str] = typer.Option(None, "--provenance", help="数据来源说明 JSON"),
) -> None:
    """对多个 Agent 轨迹集生成失败分布报告。"""
    collections = load_collection(traces)
    if not collections:
        raise typer.BadParameter(f"{traces} 下没有找到 .jsonl 轨迹")
    registry = _registry(registry_path)

    metrics = None
    reference_only: set[FailureMode] = set()
    if Path(dataset).exists():
        ds_traces, annotations = load_annotated(dataset)
        relaxed = evaluate(ds_traces, annotations, _make_diagnoser(judge_kind, registry, True, set()))
        reference_only = _reference_only_from(relaxed)
        metrics = (
            evaluate(ds_traces, annotations, _make_diagnoser(judge_kind, registry, True, reference_only), KAPPA_THRESHOLD)
            if reference_only
            else relaxed
        )
        metrics["relaxed_judge"] = relaxed["judge"]
        metrics["reference_only_modes"] = sorted(m.value for m in reference_only)

    prov: dict[str, str] = {}
    if provenance:
        prov = json.loads(Path(provenance).read_text(encoding="utf-8"))
    else:
        prov = {
            "轨迹来源": "公开 demo / issue 中描述的失败场景重放（脱敏 fixture），"
            "由 scripts/build_traces.py 生成；不含第三方用户数据。",
            "可复现性": "换用自己的轨迹只需 `--traces <dir>`，分类逻辑与报告结构不变。",
        }

    def factory() -> Diagnoser:
        return _make_diagnoser(judge_kind, registry, True, reference_only)

    payload = build_report(collections, factory, metrics, prov)
    out_dir = Path(out)
    out_dir.mkdir(parents=True, exist_ok=True)
    report_path = out_dir / "FAILURE_REPORT.md"
    report_path.write_text(render_markdown(payload), encoding="utf-8")
    metrics_path = out_dir / "metrics.json"
    metrics_path.write_text(
        json.dumps(metrics or {}, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    overall = payload["overall"]
    console.print(
        f"[green]报告已生成[/green] {report_path} · {overall['n']} 条轨迹 · "
        f"失败率 {overall['failure_rate']:.1%}"
    )
    for name, project in payload["projects"].items():
        console.print(
            f"  - {name}: n={project['n']}, failure={project['failure_rate']:.1%}, "
            f"rule_share={project['coverage']['rule_share']:.0%}"
        )


if __name__ == "__main__":
    app()