"""Trace loaders for the formats teams actually export.

Nothing here is lossy on purpose: unknown fields are kept in ``metadata`` and a
failed parse is recorded as a tool error (which is itself a signal), not dropped.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from agenttrace.schema import Annotation, FailureMode, RetrievalChunk, ToolCall, Trace, Turn


def _parse_arguments(raw: Any) -> dict[str, Any]:
    if raw is None or raw == "":
        return {}
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {"_value": parsed}
        except json.JSONDecodeError:
            return {"_raw": raw}
    return {"_value": raw}


def from_openai(obj: dict[str, Any]) -> Trace:
    """OpenAI Chat Completions / Agents SDK style: messages with tool_calls."""
    messages: list[Turn] = []
    calls: list[ToolCall] = []
    chunks: list[RetrievalChunk] = []
    pending: dict[str, ToolCall] = {}
    final_answer: str | None = None
    step = 0

    for msg in obj.get("messages", []):
        role = msg.get("role", "assistant")
        content = msg.get("content")
        if isinstance(content, list):
            content = " ".join(
                part.get("text", "") for part in content if isinstance(part, dict)
            )
        messages.append(Turn(role=role, content=content or "", step=step))
        if role == "assistant":
            if content:
                final_answer = content
            for tc in msg.get("tool_calls") or []:
                fn = tc.get("function") or {}
                step += 1
                call = ToolCall(
                    step=step,
                    tool=fn.get("name", "unknown"),
                    arguments=_parse_arguments(fn.get("arguments")),
                )
                if "_raw" in call.arguments:
                    call.status = "error"
                    call.error = "工具参数不是合法 JSON"
                calls.append(call)
                pending[tc.get("id", f"call_{step}")] = call
        elif role == "tool":
            call = pending.pop(msg.get("tool_call_id", ""), None)
            if call is not None:
                call.result = msg.get("content")
                if call.status != "error":
                    call.status = "ok" if msg.get("content") else "empty"
    return Trace(
        trace_id=str(obj.get("id") or obj.get("trace_id") or "openai-unknown"),
        task=str(obj.get("task") or _first_user(messages)),
        messages=messages,
        tool_calls=calls,
        final_answer=obj.get("final_answer") or final_answer,
        constraints=obj.get("constraints") or [],
        allowed_tools=obj.get("allowed_tools") or [],
        forbidden_tools=obj.get("forbidden_tools") or [],
        budget_steps=int(obj.get("budget_steps") or max(12, len(calls))),
        metadata={"raw_keys": sorted(obj.keys())},
        source_format="openai",
    )


def _first_user(messages: list[Turn]) -> str:
    for turn in messages:
        if turn.role == "user":
            return turn.content
    return ""


def _looks_like_chunks(value: Any) -> bool:
    return (
        isinstance(value, list)
        and bool(value)
        and isinstance(value[0], dict)
        and any(k in value[0] for k in ("text", "content", "page_content"))
    )


def from_langfuse(obj: dict[str, Any]) -> Trace:
    """Langfuse ``GET /api/public/traces/{id}`` shape (observations flattened)."""
    calls: list[ToolCall] = []
    chunks: list[RetrievalChunk] = []
    step = 0
    for obs in obj.get("observations") or []:
        name = str(obs.get("name") or obs.get("type") or "observation")
        output = obs.get("output")
        level = str(obs.get("level") or "")
        lowered = name.lower()
        if _looks_like_chunks(output) or any(k in lowered for k in ("retriev", "search", "recall")):
            if _looks_like_chunks(output):
                for item in output:
                    chunks.append(
                        RetrievalChunk(
                            doc_id=str(item.get("id") or item.get("doc_id") or ""),
                            score=float(item.get("score") or item.get("similarity") or 0.0),
                            text=str(
                                item.get("text") or item.get("content") or item.get("page_content") or ""
                            ),
                        )
                    )
                continue
        if obs.get("type") in ("GENERATION", "SPAN", "EVENT", "TOOL"):
            step += 1
            status = "error" if level.upper() == "ERROR" else "ok"
            if output in (None, "", [], {}):
                status = "empty" if status == "ok" else status
            calls.append(
                ToolCall(
                    step=step,
                    tool=name,
                    arguments=_parse_arguments(obs.get("input")),
                    result=output,
                    status=status,  # type: ignore[arg-type]
                    error=obs.get("statusMessage"),
                )
            )
    meta = obj.get("metadata") or {}
    if not isinstance(meta, dict):
        meta = {"value": meta}
    return Trace(
        trace_id=str(obj.get("id") or "langfuse-unknown"),
        task=str(obj.get("name") or meta.get("task") or obj.get("input") or ""),
        messages=[],
        tool_calls=calls,
        retrieval=chunks,
        final_answer=obj.get("output") if isinstance(obj.get("output"), str) else None,
        constraints=meta.get("constraints") or [],
        allowed_tools=meta.get("allowed_tools") or [],
        forbidden_tools=meta.get("forbidden_tools") or [],
        budget_steps=int(meta.get("budget_steps") or max(12, len(calls))),
        metadata=meta,
        source_format="langfuse",
    )


def from_generic(obj: dict[str, Any]) -> Trace:
    data = dict(obj)
    data.setdefault("source_format", "generic")
    return Trace.model_validate(data)


def _chunks_from_tool_result(content: str) -> list[RetrievalChunk]:
    """工具结果若是检索 JSON，转成 RetrievalChunk —— 否则返回空。"""
    text = content.strip()
    if not text.startswith("{"):
        return []
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return []
    results = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(results, list):
        return []
    chunks: list[RetrievalChunk] = []
    for item in results[:10]:
        if not isinstance(item, dict):
            continue
        try:
            score = float(item.get("score", 0.0))
        except (TypeError, ValueError):
            score = 0.0
        chunks.append(RetrievalChunk(
            doc_id=str(item.get("doc_id") or item.get("id") or "unknown"),
            score=max(0.0, min(1.0, score)),
            text=str(item.get("text") or item.get("content") or "")[:2000],
        ))
    return chunks


def from_langgraph(obj: dict[str, Any]) -> Trace:
    """LangGraph / LangChain 消息流：Human → AIMessage(tool_calls) → ToolMessage → AIMessage。

    与 OpenAI 格式的区别：工具调用的结果在独立的 ToolMessage 上（用 tool_call_id 配对），
    且框架不提供检索分数 —— 所以 retrieval 留空，检索类判断只能靠 judge。
    """
    raw_messages = obj.get("messages") or []
    task = str(obj.get("task") or "")
    calls: list[ToolCall] = []
    chunks: list[RetrievalChunk] = []
    pending: dict[str, ToolCall] = {}
    final = ""
    turns: list[Turn] = []

    for m in raw_messages:
        if not isinstance(m, dict):
            continue
        kind = str(m.get("type") or m.get("role") or "")
        content = m.get("content") or ""
        if not isinstance(content, str):
            content = str(content)
        if kind in ("HumanMessage", "human", "user"):
            task = task or content
            turns.append(Turn(role="user", content=content))
        elif kind in ("AIMessage", "ai", "assistant"):
            tool_calls = m.get("tool_calls") or []
            if tool_calls:
                for c in tool_calls:
                    call = ToolCall(
                        step=len(calls) + 1,
                        tool=str(c.get("name") or ""),
                        arguments=_parse_arguments(c.get("args")),
                    )
                    calls.append(call)
                    if c.get("id"):
                        pending[str(c["id"])] = call
                turns.append(Turn(role="assistant", content=content, step=len(calls)))
            elif content:
                final = content
                turns.append(Turn(role="assistant", content=content))
        elif kind in ("ToolMessage", "tool"):
            call = pending.pop(str(m.get("tool_call_id") or ""), None)
            if call is None and calls:
                call = calls[-1]
            if call is None:
                continue
            call.result = content
            # 检索工具的返回值里可能带分数（如 {"results":[{"doc_id","score","text"}]}）
            chunks.extend(_chunks_from_tool_result(content))
            lowered = content.lower()
            if any(k in lowered for k in ("不存在", "失败", "错误", "not found", "invalid")):
                call.status = "error"
                call.error = content[:200]
            elif not content.strip():
                call.status = "empty"

    if not final:
        final = next((t.content for t in reversed(turns) if t.role == "assistant"), "")

    allowed = obj.get("allowed_tools") or []
    forbidden = obj.get("forbidden_tools") or []
    return Trace(
        trace_id=str(obj.get("task_id") or obj.get("trace_id") or "langgraph-trace"),
        task=task,
        messages=turns,
        tool_calls=calls,
        retrieval=chunks,
        final_answer=final,
        allowed_tools=[str(x) for x in allowed],
        forbidden_tools=[str(x) for x in forbidden],
        metadata={"loader": "langgraph", "retrieval_scores": "unavailable"},
        source_format="langgraph",
    )


def detect_format(obj: dict[str, Any]) -> str:
    if "observations" in obj:
        return "langfuse"
    messages = obj.get("messages")
    if isinstance(messages, list) and messages and isinstance(messages[0], dict):
        if str(messages[0].get("type") or "").endswith("Message"):
            return "langgraph"
    if isinstance(messages, list) and any(
        isinstance(m, dict) and m.get("tool_calls") for m in messages
    ):
        return "openai"
    return "generic"


def load_trace(obj: dict[str, Any], fmt: str = "auto") -> Trace:
    fmt = detect_format(obj) if fmt in ("auto", "") else fmt
    if fmt == "openai":
        return from_openai(obj)
    if fmt == "langfuse":
        return from_langfuse(obj)
    if fmt == "langgraph":
        return from_langgraph(obj)
    if fmt == "generic":
        return from_generic(obj)
    raise ValueError(f"未知轨迹格式：{fmt}")


def load_jsonl(path: str | Path, fmt: str = "auto") -> list[Trace]:
    traces: list[Trace] = []
    for line_no, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{line_no} 不是合法 JSON：{exc}") from exc
        traces.append(load_trace(obj, fmt))
    return traces


def load_annotated(path: str | Path) -> tuple[list[Trace], dict[str, Annotation]]:
    """Read the annotated set: one JSON object per line, trace + gold label."""
    traces: list[Trace] = []
    annotations: dict[str, Annotation] = {}
    for line_no, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            payload = obj.get("trace", obj)
            trace = load_trace(payload)
            gold_raw = obj.get("gold") or obj.get("label") or payload.get("gold")
            if gold_raw is None:
                raise ValueError("缺少 gold 标签")
            annotation = Annotation(
                trace_id=trace.trace_id,
                gold=FailureMode(str(gold_raw)),
                note=str(obj.get("note") or ""),
                annotator=str(obj.get("annotator") or "human"),
                ambiguous=bool(obj.get("ambiguous") or False),
            )
        except (json.JSONDecodeError, ValueError) as exc:
            raise ValueError(f"{path}:{line_no} 标注行无法解析：{exc}") from exc
        traces.append(trace)
        annotations[trace.trace_id] = annotation
    return traces, annotations


def load_collection(path: str | Path, fmt: str = "auto") -> dict[str, list[Trace]]:
    """Load either a directory of ``<project>.jsonl`` files or one file."""
    root = Path(path)
    if root.is_file():
        stem = root.stem
        return {stem: load_jsonl(root, fmt)}
    out: dict[str, list[Trace]] = {}
    for child in sorted(root.iterdir()):
        if child.is_dir():
            collected: list[Trace] = []
            for file in sorted(child.glob("*.jsonl")):
                collected.extend(load_jsonl(file, fmt))
            if collected:
                out[child.name] = collected
        elif child.suffix == ".jsonl":
            out[child.stem] = load_jsonl(child, fmt)
    return out