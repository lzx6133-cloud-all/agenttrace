"""一条命令从零复现全部产物（Windows 无 make 时的等价入口）。

    python scripts/repro.py

顺序与 Makefile 的 `make all` 一致：数据 → 评测 → 报告 → 单测。
任何一步非零退出即中断，保证「报告可复算」不是一句话。
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

STEPS: list[tuple[str, list[str]]] = [
    ("重建标注集", [sys.executable, "scripts/build_annotated.py"]),
    ("重建中文用例集", [sys.executable, "scripts/build_zh_cases.py"]),
    ("重建轨迹 fixture", [sys.executable, "scripts/build_traces.py"]),
    ("评测标注集", [sys.executable, "-m", "agenttrace.cli", "eval",
                    "--dataset", "data/annotated/seed150.jsonl",
                    "--out", "reports/metrics.json"]),
    ("降级演示（κ≥0.8）", [sys.executable, "-m", "agenttrace.cli", "eval",
                          "--dataset", "data/annotated/seed150.jsonl",
                          "--out", "reports/metrics_hi.json",
                          "--kappa-threshold", "0.8"]),
    ("生成失败分布报告", [sys.executable, "-m", "agenttrace.cli", "report",
                          "--traces", "traces", "--out", "reports",
                          "--dataset", "data/annotated/seed150.jsonl"]),
    ("单测", [sys.executable, "-m", "pytest", "-q"]),
]


def main() -> int:
    reports = ROOT / "reports"
    if reports.exists():
        shutil.rmtree(reports)  # 从零复现：先清掉旧产物
    for i, (label, cmd) in enumerate(STEPS, 1):
        print(f"[{i}/{len(STEPS)}] {label} …", flush=True)
        proc = subprocess.run(cmd, cwd=ROOT)
        if proc.returncode != 0:
            print(f"失败：{' '.join(cmd)}", file=sys.stderr)
            return proc.returncode
    print("\n完成。产物：")
    for path in sorted(reports.glob("*")):
        print(f"  - reports/{path.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())