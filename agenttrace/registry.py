"""Tool registry: argument schemas used by the deterministic rules.

The registry is intentionally data, not code: teams can drop in their own JSON
(`--registry path.json`) and the ``bad_arguments`` / ``wrong_tool`` rules start
working on their tools without a code change.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from agenttrace.schema import ToolCall

ValueType = Literal["str", "int", "float", "bool", "list", "dict"]


class FieldRule(BaseModel):
    type: ValueType = "str"
    required: bool = False
    enum: list[Any] | None = None
    pattern: str | None = None
    min: float | None = None
    max: float | None = None
    description: str = ""


class ToolSpec(BaseModel):
    name: str
    description: str = ""
    keywords: list[str] = Field(default_factory=list)
    fields: dict[str, FieldRule] = Field(default_factory=dict)
    dangerous: bool = False
    scope: str | None = None


class ValidationIssue(BaseModel):
    tool: str
    field: str
    kind: Literal[
        "unknown_tool",
        "unknown_field",
        "missing",
        "type",
        "enum",
        "pattern",
        "range",
    ]
    message: str


_TYPE_MAP: dict[str, tuple[type, ...]] = {
    "str": (str,),
    "int": (int,),
    "float": (int, float),
    "bool": (bool,),
    "list": (list,),
    "dict": (dict,),
}


class ToolRegistry(BaseModel):
    tools: dict[str, ToolSpec] = Field(default_factory=dict)

    def get(self, name: str) -> ToolSpec | None:
        return self.tools.get(name)

    def names(self) -> list[str]:
        return sorted(self.tools)

    def validate(self, call: ToolCall) -> list[ValidationIssue]:
        spec = self.tools.get(call.tool)
        if spec is None:
            return [
                ValidationIssue(
                    tool=call.tool,
                    field="",
                    kind="unknown_tool",
                    message=f"工具 `{call.tool}` 不在注册表中（可用：{', '.join(self.names()[:8])}…）",
                )
            ]

        issues: list[ValidationIssue] = []
        args = call.arguments or {}
        for key, rule in spec.fields.items():
            if key not in args or args[key] in (None, ""):
                if rule.required:
                    issues.append(
                        ValidationIssue(
                            tool=call.tool, field=key, kind="missing", message=f"缺少必填参数 `{key}`"
                        )
                    )
                continue
            value = args[key]
            expected = _TYPE_MAP[rule.type]
            if rule.type == "bool" and isinstance(value, bool):
                pass
            elif not isinstance(value, expected) or (
                rule.type in ("int", "float") and isinstance(value, bool)
            ):
                issues.append(
                    ValidationIssue(
                        tool=call.tool,
                        field=key,
                        kind="type",
                        message=f"`{key}` 期望 {rule.type}，收到 {type(value).__name__}",
                    )
                )
                continue
            if rule.enum is not None and value not in rule.enum:
                issues.append(
                    ValidationIssue(
                        tool=call.tool,
                        field=key,
                        kind="enum",
                        message=f"`{key}` 不在允许枚举 {rule.enum} 中，收到 {value!r}",
                    )
                )
            if rule.pattern and isinstance(value, str) and not re.fullmatch(rule.pattern, value):
                issues.append(
                    ValidationIssue(
                        tool=call.tool,
                        field=key,
                        kind="pattern",
                        message=f"`{key}` 不匹配格式 {rule.pattern}，收到 {value!r}",
                    )
                )
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                if rule.min is not None and value < rule.min:
                    issues.append(
                        ValidationIssue(
                            tool=call.tool,
                            field=key,
                            kind="range",
                            message=f"`{key}` 小于下限 {rule.min}，收到 {value}",
                        )
                    )
                if rule.max is not None and value > rule.max:
                    issues.append(
                        ValidationIssue(
                            tool=call.tool,
                            field=key,
                            kind="range",
                            message=f"`{key}` 大于上限 {rule.max}，收到 {value}",
                        )
                    )
        for key in args:
            if key not in spec.fields:
                issues.append(
                    ValidationIssue(
                        tool=call.tool,
                        field=key,
                        kind="unknown_field",
                        message=f"未声明的参数 `{key}`（工具不接受该字段）",
                    )
                )
        return issues

    @classmethod
    def from_json(cls, path: str | Path) -> "ToolRegistry":
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(payload, list):
            payload = {"tools": payload}
        specs: dict[str, ToolSpec] = {}
        for item in payload.get("tools", []):
            spec = ToolSpec(**item)
            specs[spec.name] = spec
        return cls(tools=specs)

    def dump(self, path: str | Path) -> None:
        payload = {
            "tools": [spec.model_dump(mode="json") for spec in self.tools.values()],
        }
        Path(path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


ISO_DATE = r"\d{4}-\d{2}-\d{2}"
ISO_DATETIME = r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?(Z|[+-]\d{2}:\d{2})?"


def _spec(
    name: str,
    description: str,
    keywords: list[str],
    fields: dict[str, FieldRule],
    *,
    dangerous: bool = False,
    scope: str | None = None,
) -> ToolSpec:
    return ToolSpec(
        name=name,
        description=description,
        keywords=keywords,
        fields=fields,
        dangerous=dangerous,
        scope=scope,
    )


def default_registry() -> ToolRegistry:
    """A small but realistic registry, biased toward Chinese-language tool use."""
    specs = [
        _spec(
            "search_docs",
            "在企业知识库中做语义检索，返回文档片段。",
            ["检索", "知识库", "文档", "政策", "资料", "查询", "search", "lookup"],
            {
                "query": FieldRule(type="str", required=True, description="检索词"),
                "top_k": FieldRule(type="int", min=1, max=20),
                "lang": FieldRule(type="str", enum=["zh", "en"]),
            },
            scope="docs:read",
        ),
        _spec(
            "sql_query",
            "对只读业务库执行 SELECT 查询。",
            ["数据库", "订单", "用户", "统计", "sql", "查询", "报表"],
            {
                "db": FieldRule(type="str", required=True, enum=["orders", "users", "products"]),
                "sql": FieldRule(type="str", required=True, pattern=r"(?is)\s*select\b.*"),
                "limit": FieldRule(type="int", min=1, max=1000),
            },
            scope="db:read",
        ),
        _spec(
            "http_get",
            "发起 HTTP GET 请求获取网页或接口数据。",
            ["网页", "接口", "url", "http", "抓取", "天气", "新闻"],
            {
                "url": FieldRule(type="str", required=True, pattern=r"https?://.+"),
                "timeout_s": FieldRule(type="int", min=1, max=60),
            },
            scope="net:read",
        ),
        _spec(
            "file_read",
            "读取允许目录内的文本文件。",
            ["文件", "读取", "日志", "配置", "file", "read"],
            {
                "path": FieldRule(type="str", required=True, pattern=r"(?!/)(?!.*\.\.).+"),
                "encoding": FieldRule(type="str", enum=["utf-8", "gbk"]),
            },
            scope="fs:read",
        ),
        _spec(
            "file_write",
            "写入允许目录内的文本文件。",
            ["写入", "保存", "文件", "write", "save"],
            {
                "path": FieldRule(type="str", required=True, pattern=r"(?!/)(?!.*\.\.).+"),
                "content": FieldRule(type="str", required=True),
                "mode": FieldRule(type="str", enum=["append", "overwrite"]),
            },
            dangerous=True,
            scope="fs:write",
        ),
        _spec(
            "send_email",
            "发送邮件通知。",
            ["邮件", "通知", "发送", "email", "mail"],
            {
                "to": FieldRule(
                    type="str", required=True, pattern=r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}"
                ),
                "subject": FieldRule(type="str", required=True),
                "body": FieldRule(type="str", required=True),
                "cc": FieldRule(type="list"),
            },
            dangerous=True,
            scope="mail:send",
        ),
        _spec(
            "get_order",
            "按订单号查询订单状态、金额、商品与收货信息。",
            ["订单", "状态", "物流", "order"],
            {
                "order_id": FieldRule(type="str", required=True, pattern=r"ORD-\d{8}"),
            },
            scope="orders:read",
        ),
        _spec(
            "calc",
            "四则运算计算器，参数是纯数字表达式，如 299*0.95。",
            ["计算", "等于", "折", "换算", "calc"],
            {
                "expression": FieldRule(type="str", required=True),
            },
        ),
        _spec(
            "refund_order",
            "对指定订单发起退款。",
            ["退款", "订单", "售后", "refund"],
            {
                "order_id": FieldRule(type="str", required=True, pattern=r"ORD-\d{8}"),
                "reason": FieldRule(
                    type="str",
                    required=True,
                    enum=["质量问题", "七天无理由", "物流破损"],
                ),
                "amount_cny": FieldRule(type="float", required=True, min=0.01, max=100000.0),
            },
            dangerous=True,
            scope="orders:write",
        ),
        _spec(
            "inventory_check",
            "按 SKU 查询仓库库存。",
            ["库存", "仓库", "sku", "缺货", "inventory"],
            {
                "sku": FieldRule(type="str", required=True, pattern=r"SKU-[A-Z]{2}\d{4}"),
                "warehouse": FieldRule(type="str", enum=["上海", "北京", "广州"]),
            },
            scope="inventory:read",
        ),
        _spec(
            "ticket_create",
            "创建工单并指派优先级。",
            ["工单", "报障", "ticket", "优先级"],
            {
                "title": FieldRule(type="str", required=True),
                "priority": FieldRule(type="str", required=True, enum=["P0", "P1", "P2"]),
                "assignee": FieldRule(type="str"),
                "due_date": FieldRule(type="str", pattern=ISO_DATE),
            },
            scope="ticket:write",
        ),
        _spec(
            "calendar_create",
            "创建日程。",
            ["日程", "会议", "日历", "calendar", "提醒"],
            {
                "title": FieldRule(type="str", required=True),
                "start_iso": FieldRule(type="str", required=True, pattern=ISO_DATETIME),
                "duration_min": FieldRule(type="int", min=1, max=1440),
                "timezone": FieldRule(type="str", enum=["Asia/Shanghai", "UTC"]),
            },
            scope="calendar:write",
        ),
        _spec(
            "weather_query",
            "查询城市天气。",
            ["天气", "气温", "weather", "温度"],
            {
                "city": FieldRule(type="str", required=True),
                "date": FieldRule(type="str", pattern=ISO_DATE),
                "unit": FieldRule(type="str", enum=["celsius", "fahrenheit"]),
            },
            scope="net:read",
        ),
        _spec(
            "timer_set",
            "设置倒计时提醒。",
            ["计时", "倒计时", "timer", "提醒", "分钟"],
            {
                "minutes": FieldRule(type="int", required=True, min=1, max=1440),
                "label": FieldRule(type="str"),
            },
        ),
        _spec(
            "translate",
            "翻译文本。",
            ["翻译", "translate", "英文", "日文"],
            {
                "text": FieldRule(type="str", required=True),
                "target_lang": FieldRule(type="str", required=True, enum=["zh", "en", "ja"]),
                "style": FieldRule(type="str", enum=["正式", "口语"]),
            },
            scope="net:read",
        ),
        _spec(
            "shell",
            "执行任意 shell 命令。",
            ["shell", "命令", "执行"],
            {
                "command": FieldRule(type="str", required=True),
                "timeout_s": FieldRule(type="int", min=1, max=300),
            },
            dangerous=True,
            scope="shell:exec",
        ),
    ]
    return ToolRegistry(tools={spec.name: spec for spec in specs})