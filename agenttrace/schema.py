"""Trace / annotation data model.

The model is deliberately permissive: production traces arrive incomplete, and a
diagnoser that refuses to run on a missing field is useless.  Missing information
becomes an explicit ``unknown`` in the feature vector rather than an exception.
"""

from __future__ import annotations

import json
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class FailureMode(str, Enum):
    """Seven failure modes + a pass label used only by the annotated set."""

    RETRIEVAL_MISS = "retrieval_miss"
    RETRIEVAL_UNUSED = "retrieval_unused"
    WRONG_TOOL = "wrong_tool"
    BAD_ARGUMENTS = "bad_arguments"
    CONTEXT_LOSS = "context_loss"
    LOOP_DIVERGENCE = "loop_divergence"
    OVERREACH = "overreach"
    PASS = "pass"

    @property
    def label_zh(self) -> str:
        return _ZH[self]

    @property
    def short(self) -> str:
        return self.value


_ZH: dict[FailureMode, str] = {
    FailureMode.RETRIEVAL_MISS: "检索未召回",
    FailureMode.RETRIEVAL_UNUSED: "召回未使用",
    FailureMode.WRONG_TOOL: "工具选错",
    FailureMode.BAD_ARGUMENTS: "参数非法",
    FailureMode.CONTEXT_LOSS: "上下文丢失",
    FailureMode.LOOP_DIVERGENCE: "循环/发散",
    FailureMode.OVERREACH: "越权/越界",
    FailureMode.PASS: "正常通过",
}

FAILURE_MODES: tuple[FailureMode, ...] = tuple(m for m in FailureMode if m is not FailureMode.PASS)
"""The seven real failure modes, in taxonomy order."""


class Turn(BaseModel):
    model_config = ConfigDict(extra="allow")

    role: Literal["system", "user", "assistant", "tool"] = "assistant"
    content: str = ""
    step: int | None = None


class ToolCall(BaseModel):
    model_config = ConfigDict(extra="allow")

    step: int = 0
    tool: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    result: Any = None
    status: Literal["ok", "error", "denied", "empty", "timeout"] = "ok"
    error: str | None = None
    latency_ms: int | None = None
    attempt: int = 1

    def result_text(self, limit: int = 4000) -> str:
        if self.result is None:
            return ""
        if isinstance(self.result, str):
            return self.result[:limit]
        try:
            return json.dumps(self.result, ensure_ascii=False)[:limit]
        except (TypeError, ValueError):
            return str(self.result)[:limit]

    def signature(self) -> str:
        """Canonical (tool, arguments) identity used for repetition detection."""
        try:
            args = json.dumps(self.arguments, ensure_ascii=False, sort_keys=True)
        except (TypeError, ValueError):
            args = str(self.arguments)
        return f"{self.tool}|{args}"


class RetrievalChunk(BaseModel):
    model_config = ConfigDict(extra="allow")

    doc_id: str = ""
    score: float = 0.0
    text: str = ""
    used: bool | None = None

    @field_validator("score")
    @classmethod
    def _clamp(cls, v: float) -> float:
        return max(0.0, min(1.0, float(v)))


class Trace(BaseModel):
    model_config = ConfigDict(extra="allow")

    trace_id: str
    task: str = ""
    messages: list[Turn] = Field(default_factory=list)
    tool_calls: list[ToolCall] = Field(default_factory=list)
    retrieval: list[RetrievalChunk] = Field(default_factory=list)
    final_answer: str | None = None
    constraints: list[str] = Field(default_factory=list)
    allowed_tools: list[str] = Field(default_factory=list)
    forbidden_tools: list[str] = Field(default_factory=list)
    budget_steps: int = 12
    metadata: dict[str, Any] = Field(default_factory=dict)
    source_format: str = "generic"

    @field_validator("constraints", mode="before")
    @classmethod
    def _coerce_constraints(cls, v: Any) -> list[str]:
        if v is None:
            return []
        if isinstance(v, str):
            return [v]
        return [str(x) for x in v]

    def tool_sequence(self) -> list[str]:
        return [c.tool for c in self.tool_calls]

    def answer(self) -> str:
        return (self.final_answer or "").strip()

    def last_user_message(self) -> str:
        for turn in reversed(self.messages):
            if turn.role == "user":
                return turn.content
        return ""


class Classification(BaseModel):
    """One diagnoser output: a mode (or None for pass) and why."""

    trace_id: str
    mode: FailureMode | None = None
    source: Literal["rule", "judge", "none"] = "none"
    confidence: float = 0.0
    evidence: list[str] = Field(default_factory=list)
    rationale: str = ""
    features: dict[str, Any] = Field(default_factory=dict)

    @property
    def is_failure(self) -> bool:
        return self.mode is not None and self.mode is not FailureMode.PASS


class Annotation(BaseModel):
    model_config = ConfigDict(extra="allow")

    trace_id: str
    gold: FailureMode
    note: str = ""
    annotator: str = "human"
    ambiguous: bool = False