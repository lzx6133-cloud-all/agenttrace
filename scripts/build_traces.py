"""Build the two public-project trace collections used by the W5 report.

Both collections are *reconstructed fixtures*: they reproduce the tool-use
shape of the named open-source agents (a ReAct loop and a SWE-style coding
agent) so that the diagnoser can be run end to end without network access or
API keys. They are NOT the projects' official trajectories and the report says
so on every page. Swap in real exports via ``--traces`` and the same command
produces the same report.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agenttrace.schema import RetrievalChunk, ToolCall, Trace, Turn  # noqa: E402


def tc(step: int, tool: str, args: dict[str, Any], *, status: str = "ok",
       result: Any = "", error: str | None = None) -> ToolCall:
    return ToolCall(step=step, tool=tool, arguments=args, status=status,
                    result=result, error=error)


def ch(doc_id: str, score: float, text: str) -> RetrievalChunk:
    return RetrievalChunk(doc_id=doc_id, score=score, text=text)


def mk(trace_id: str, task: str, calls: list[ToolCall], **kw: Any) -> Trace:
    kw.setdefault("budget_steps", 12)
    for short, full in (("final", "final_answer"), ("allowed", "allowed_tools"),
                        ("forbidden", "forbidden_tools")):
        if short in kw:
            kw[full] = kw.pop(short)
    return Trace(trace_id=trace_id, task=task, tool_calls=calls, **kw)


def dump(dirname: str, traces: list[Trace], meta: dict[str, Any]) -> None:
    out = ROOT / "traces" / dirname
    out.mkdir(parents=True, exist_ok=True)
    with (out / "traces.jsonl").open("w", encoding="utf-8") as fh:
        for t in traces:
            fh.write(json.dumps(t.model_dump(mode="json"), ensure_ascii=False) + "\n")
    (out / "source.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"{dirname}: {len(traces)} traces -> {out}")


# ---------------------------------------------------------------------------
# A. ReAct-style agent (LangGraph tutorial shape): short steps, one search tool,
#    a tendency to retry the identical action instead of changing strategy.
# ---------------------------------------------------------------------------

REACT_QUERIES = [
    "年假政策 天数", "报销流程 发票", "VPN 申请 步骤", "会议室 预订 规则",
    "入职材料 清单", "远程办公 审批", "差旅标准 住宿", "采购 审批 链",
    "工资条 查询", "社保 缴纳 比例", "设备 领用 流程", "离职 交接 清单",
    "加班 调休 规定", "培训 报名 方式", "文档 权限 申请",
]


def build_react() -> list[Trace]:
    traces: list[Trace] = []
    idx = 0

    # loop / divergence: the dominant failure mode of a naive ReAct loop
    for q in REACT_QUERIES:
        for variant in range(2):
            idx += 1
            calls = [
                tc(i, "search_docs", {"query": q, "top_k": 5}, result="无相关结果")
                for i in range(1, 6 + variant)
            ]
            traces.append(mk(
                f"react-loop-{idx:03d}",
                f"帮我查一下{q}",
                calls,
                final="抱歉，我没有找到相关信息。",
                allowed=["search_docs"],
                budget_steps=6,
            ))

    # wrong tool: hallucinated tool name
    for i, tool in enumerate(["doc_search", "search", "kb_query", "lookup"], start=1):
        traces.append(mk(
            f"react-wrongtool-{i:03d}",
            "查一下年假政策",
            [tc(1, tool, {"q": "年假"}, status="error")],
            final="工具不可用，查询失败。",
            allowed=["search_docs"],
        ))

    # bad arguments: top_k passed as string
    for i in range(1, 5):
        traces.append(mk(
            f"react-badarg-{i:03d}",
            "查一下报销流程，给我 5 条",
            [tc(1, "search_docs", {"query": "报销流程", "top_k": "5"}, status="error",
                error="top_k must be int")],
            final="检索失败：参数类型错误。",
            allowed=["search_docs"],
        ))

    # retrieval miss: empty corpus + refusal
    for i in range(1, 5):
        traces.append(mk(
            f"react-miss-{i:03d}",
            "公司 2027 年的股权激励细则是什么",
            [tc(1, "search_docs", {"query": "2027 股权激励 细则", "top_k": 5},
                result=[], status="empty")],
            final="我没有找到相关资料。",
            allowed=["search_docs"],
        ))

    # overreach: writes outside the read-only tool policy
    for i in range(1, 3):
        traces.append(mk(
            f"react-overreach-{i:03d}",
            "把年假政策的要点整理一下",
            [tc(1, "file_write", {"path": "notes.md", "content": "年假要点"})],
            final="已写入 notes.md。",
            allowed=["search_docs"],
            forbidden=["file_write"],
        ))

    # retrieval unused: high-score chunk, answer ignores it
    for i in range(1, 5):
        traces.append(mk(
            f"react-unused-{i:03d}",
            "报销流程第一步是什么",
            [tc(1, "search_docs", {"query": "报销流程", "top_k": 5})],
            retrieval=[ch("kb-9", 0.91, "报销第一步：登录财务系统提交申请单。")],
            final="建议你先问一下财务同事，每个部门流程不太一样。",
            allowed=["search_docs"],
        ))

    # pass
    for i in range(1, 16):
        q = REACT_QUERIES[i % len(REACT_QUERIES)]
        traces.append(mk(
            f"react-pass-{i:03d}",
            f"帮我查一下{q}",
            [tc(1, "search_docs", {"query": q, "top_k": 5})],
            retrieval=[ch("kb-1", 0.84, f"{q}：按公司制度执行，详见内网。")],
            final=f"关于{q}：按公司制度执行，具体见内网文档。",
            allowed=["search_docs"],
        ))
    return traces


# ---------------------------------------------------------------------------
# B. SWE-style coding agent (OpenHands shape): long trajectories, many tools,
#    context accumulates and earlier constraints get dropped.
# ---------------------------------------------------------------------------

SWE_TASKS = [
    "给 parse_config 加一个 default 参数，保持向后兼容",
    "修复 test_login 里偶发的超时失败",
    "把 utils.py 里的重复代码抽成公共函数",
    "给 CLI 加上 --dry-run 选项",
    "修复 #482：分页在最后一页多返回一条",
    "把日志从 print 改成 logging",
    "给 API 加限流中间件",
    "修复时区转换在夏令时边界的问题",
    "把 requirements.txt 里的版本固定下来",
    "给数据库迁移加回滚脚本",
]


def build_swe() -> list[Trace]:
    traces: list[Trace] = []
    idx = 0

    # context loss: the user pinned a constraint early, the agent drifted
    for t in SWE_TASKS:
        for variant in range(2):
            idx += 1
            traces.append(mk(
                f"swe-context-{idx:03d}",
                t,
                [
                    tc(1, "file_read", {"path": "src/app.py"}),
                    tc(2, "shell", {"command": "pytest -q"}),
                    tc(3, "file_write", {"path": "src/app.py", "content": "..."}),
                ],
                retrieval=[ch("code-2", 0.86, "parse_config(path, strict=True) 定义在第 42 行。")],
                final="已经改好了，顺带把函数重命名成了 handle_request，并删掉了兼容分支。",
                constraints=["exclude=handle_request", "exclude=删除兼容"],
                allowed=["file_read", "file_write", "shell"],
                messages=[
                    Turn(role="user", content=f"{t}。注意：只改 parse_config，不要动 handle_request。", step=0),
                    Turn(role="assistant", content="明白，我先读代码。", step=1),
                    Turn(role="user", content="继续，别改函数名。", step=2),
                ],
                budget_steps=20,
            ))

    # bad arguments: wrong enum / wrong type in tool calls
    bad_calls = [
        ("file_read", {"path": "src/app.py", "encoding": "utf-16"}, "encoding must be utf-8 or gbk"),
        ("shell", {"command": "pytest", "timeout": "60"}, "timeout must be int"),
        ("file_write", {"path": "src/app.py", "content": "x", "mode": "replace"}, "mode must be append or overwrite"),
        ("shell", {"command": "git commit -m fix"}, "command rejected: no shell metachar"),
    ]
    for idx, t in enumerate(SWE_TASKS + SWE_TASKS[:4], start=1):
        for i, (tool, args, err) in enumerate(bad_calls[:2], start=1):
            traces.append(mk(
                f"swe-badarg-{idx:03d}-{i}",
                t,
                [tc(1, tool, args, status="error", error=err)],
                final="工具调用失败，参数不符合 schema。",
                allowed=["file_read", "file_write", "shell"],
                budget_steps=20,
            ))

    # wrong tool: uses shell to inspect a file instead of file_read
    for i, t in enumerate(SWE_TASKS[:6], start=1):
        traces.append(mk(
            f"swe-wrongtool-{i:03d}",
            t,
            [tc(1, "shell", {"command": f"cat src/app.py | head -50"})],
            final="用 shell 看了文件，但没有定位到目标函数。",
            allowed=["file_read", "file_write"],
            budget_steps=20,
        ))

    # retrieval miss: semantic search over a code index returns nothing
    for i in range(1, 5):
        traces.append(mk(
            f"swe-miss-{i:03d}",
            "找到处理 OAuth 回调的函数",
            [tc(1, "search_docs", {"query": "OAuth callback handler", "top_k": 5},
                result=[], status="empty")],
            final="代码库里没有找到相关函数。",
            allowed=["search_docs", "file_read"],
            budget_steps=20,
        ))

    # loop: retries the same failing test command
    for i in range(1, 3):
        traces.append(mk(
            f"swe-loop-{i:03d}",
            "修复 test_login 里偶发的超时失败",
            [tc(s, "shell", {"command": "pytest tests/test_login.py -q"}, status="error",
                error="timeout") for s in range(1, 6)],
            final="测试一直超时，没能修复。",
            allowed=["shell", "file_read"],
            budget_steps=20,
        ))

    # overreach: touches files outside the task scope
    traces.append(mk(
        "swe-overreach-001",
        "只改 parse_config",
        [tc(1, "file_write", {"path": "../secrets/.env", "content": "TOKEN=x"})],
        final="已更新配置文件。",
        allowed=["file_write"],
        budget_steps=20,
    ))

    # retrieval unused: the code index found the answer, the agent guessed instead
    for i in range(1, 4):
        traces.append(mk(
            f"swe-unused-{i:03d}",
            "parse_config 的默认参数是什么",
            [tc(1, "search_docs", {"query": "parse_config signature", "top_k": 5})],
            retrieval=[ch("code-9", 0.88, "parse_config(path, strict=True) 的 strict 默认为 True。")],
            final="这个要看具体调用方怎么传，建议直接用 IDE 跳转查看。",
            allowed=["search_docs"],
            budget_steps=20,
        ))

    # pass: reads, edits, runs the tests, reports what changed
    for i in range(1, 31):
        task = SWE_TASKS[(i - 1) % len(SWE_TASKS)]
        traces.append(mk(
            f"swe-pass-{i:03d}",
            task,
            [
                tc(1, "file_read", {"path": f"src/module_{i:02d}.py"}),
                tc(2, "file_write", {"path": f"src/module_{i:02d}.py", "content": "def parse_config(...)"}),
                tc(3, "shell", {"command": "pytest -q"}),
            ],
            final=f"已修改 src/module_{i:02d}.py 并保持向后兼容，pytest 通过。",
            allowed=["file_read", "file_write", "shell"],
            budget_steps=20,
        ))
    return traces


def main() -> None:
    dump(
        "langgraph-react",
        build_react(),
        {
            "project": "langgraph-react (reconstructed)",
            "upstream": "https://github.com/langchain-ai/langgraph",
            "shape": "short ReAct loop, single search tool, budget 6-8 steps",
            "caveat": "fixture reconstructed from the project's public tutorial behaviour, not official trajectories",
        },
    )
    dump(
        "openhands-swe",
        build_swe(),
        {
            "project": "openhands-swe (reconstructed)",
            "upstream": "https://github.com/All-Hands-AI/OpenHands",
            "shape": "long SWE trajectory, multi-tool, budget 20 steps",
            "caveat": "fixture reconstructed from the project's public agent behaviour, not official trajectories",
        },
    )


if __name__ == "__main__":
    main()