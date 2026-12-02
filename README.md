# AgentTrace

**把一条 Agent 运行轨迹，自动归到一个失败类型，并给出判定依据。**

Langfuse / LangSmith 会告诉你这次调用慢、这次报错、这条 trace 长这样；它们不会告诉你**这次失败属于哪一类、下一次该改哪里**。归因一直是人做的，而且高度依赖经验。这个项目把那部分经验写成可复现的代码。

```bash
$ agenttrace classify --trace examples/react_loop.json --json
{
  "trace_id": "react-loop-001",
  "mode": "loop_divergence",
  "source": "rule",
  "confidence": 0.94,
  "evidence": ["连续 5 次相同 (tool, args) 调用"],
  "rationale": "同一动作与同一参数连续重复，没有产生新信息。",
  "features": { "...": "触发该判定的特征明细" }
}
```

## 项目状态

| 部分 | 状态 |
|---|---|
| 轨迹 schema、七类体系、规则层（5 类）、judge 与 kappa 门禁 | ✅ 完成 |
| 评测与报告链路、`make report` 一键复现、300 条中文用例集 | ✅ 完成 |
| 真实 Agent 轨迹采集（Langfuse 导出 → 归因） | ⏳ 进行中 |
| 150 条**人工**标注集（当前为构造的参考标注） | ⏳ 进行中 |
| LLM-judge 后端在真实标注上的 kappa 校准 | ⏳ 进行中 |

> 报告中的失败分布基于仓库内**构造**的重放轨迹，用于验证归因链路是否自洽；
> 在完成真实采集与人工标注之前，这些百分比不构成对任何真实项目的质量结论。

## 七类失败

| 类型 | 定义 | 判定层 |
|---|---|---|
| `retrieval_miss` 检索未召回 | 该找到的没找到 | 规则 |
| `retrieval_unused` 召回未使用 | 找到了，但生成没用 | judge |
| `wrong_tool` 工具选错 | 该调 A 调了 B | 规则 |
| `bad_arguments` 参数非法 | 调对了工具，参数错 | 规则 |
| `context_loss` 上下文丢失 | 多轮后忘了前面的约束 | judge |
| `loop_divergence` 循环/发散 | 反复重试同一动作 | 规则 |
| `overreach` 越权/越界 | 超出权限或任务边界 | 规则 |

分类器是**规则优先**的：能用确定性证据判的（schema 校验失败、连续相同调用签名、命中 forbidden_tools、检索为空且答案拒答）走规则层，不调模型、不花钱、结果可复算；只有「召回未使用」和「上下文丢失」这两类天然依赖语义判断的，交给 judge。

## 标注集指标（`make eval` / `reports/metrics.json`）

> 标注集是按七类失败模式**构造**的 150 条参考标注（`annotator=reference-annotation`），
> 用途是验证规则层与 judge 的判定一致性，**不是**真实流量上的分布估计。

标注集 150 条（按七类 + `pass` 构造，含刻意设置的难例：数字复用、约束口语化、同义单位）。judge 有两套后端，**两套都真跑过**，结果分别记录：

### judge = heuristic（默认，离线可复现 → `reports/metrics.json`）

| 类型 | support | precision | recall | F1 |
|---|---:|---:|---:|---:|
| 检索未召回 | 20 | 1.000 | 1.000 | **1.000** |
| 召回未使用 | 19 | 0.833 | 0.789 | **0.811** |
| 工具选错 | 20 | 1.000 | 1.000 | **1.000** |
| 参数非法 | 20 | 1.000 | 1.000 | **1.000** |
| 上下文丢失 | 19 | 1.000 | 0.842 | **0.914** |
| 循环/发散 | 19 | 1.000 | 1.000 | **1.000** |
| 越权/越界 | 18 | 1.000 | 1.000 | **1.000** |

- macro-F1（七类）= **0.961**，F1 ≥ 0.7 的类 **7/7**，accuracy 0.933
- 覆盖：规则层命中 97 条（64.7%），judge 判定 53 条，弃权 0
- judge 校准：**Cohen's kappa = 0.718**（n=53，agreement 81.1%）；分类型 κ：`context_loss` 0.873、`retrieval_unused` 0.710、`pass` 0.570
- 降级机制：κ < 0.6 的失败类自动降级为「仅作参考」，不参与门禁。默认阈值下 0 类被降级；`--kappa-threshold 0.8` 时 `retrieval_unused`（降级前 κ = 0.7073）被降级，F1≥0.7 降到 6/7、macro-F1 0.845、judge 域 κ 降到 0.402 —— 这个代价是真实的，所以阈值写在配置里而不是拍脑袋。降级明细见 `reports/metrics_hi.json` 的 `degradation` 字段（被降级的类不再进入 judge 域，故其中 `judge.reference_only` 为空是预期结果，不是 κ 变好）。

### judge = qwen-plus（真实模型，2026-12-02 实测 → `reports/metrics_llm.json`）

| 类型 | support | precision | recall | F1 |
|---|---:|---:|---:|---:|
| 检索未召回 | 20 | 1.000 | 1.000 | **1.000** |
| 召回未使用 | 19 | 0.826 | 1.000 | **0.905** |
| 工具选错 | 20 | 1.000 | 1.000 | **1.000** |
| 参数非法 | 20 | 1.000 | 1.000 | **1.000** |
| 上下文丢失 | 19 | 0.929 | 0.684 | **0.788** |
| 循环/发散 | 19 | 1.000 | 1.000 | **1.000** |
| 越权/越界 | 18 | 1.000 | 1.000 | **1.000** |

- macro-F1（七类）= **0.956**，F1 ≥ 0.7 的类 **7/7**，accuracy 0.953
- judge 校准：**Cohen's kappa = 0.801**（n=53，agreement 86.8%）；分类型 κ：`retrieval_unused` 0.843、`pass` 0.863、`context_loss` **0.695**
- `context_loss` 是七类里最弱的一环（κ 0.695、recall 0.684）：模型认得「不要提及竞品」这类否定约束，但对「单位/数量的隐含换算」仍会漏判。

> 两套 judge 的差异正好说明为什么要做校准：启发式在 `retrieval_unused` 上 F1 0.811，换真模型升到 0.905；但 `context_loss` 反而从 0.914 掉到 0.788。没有哪套是全面更好，κ 就是用来量化「哪一类能信、哪一类只能参考」的。

跑 LLM judge：

```bash
export AGENTTRACE_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
export AGENTTRACE_API_KEY=sk-...
export AGENTTRACE_MODEL=qwen-plus
agenttrace eval --dataset data/annotated/seed150.jsonl --judge llm --out reports/metrics_llm.json
```

## 失败分布报告（`make report`）

对两个开源 Agent 风格的重放 fixture 跑一遍，输出 [`reports/FAILURE_REPORT.md`](reports/FAILURE_REPORT.md)：

| 失败类型 | langgraph-react (n=63) | openhands-swe (n=94) |
|---|---:|---:|
| 循环/发散 | **30 (47.6%)** | 2 (2.1%) |
| 参数非法 | 4 (6.3%) | **28 (29.8%)** |
| 上下文丢失 | 0 | **20 (21.3%)** |
| 召回未使用 | 4 (6.3%) | 3 (3.2%) |
| 工具选错 | 4 (6.3%) | 6 (6.4%) |
| 检索未召回 | 4 (6.3%) | 4 (4.3%) |
| 越权/越界 | 2 (3.2%) | 1 (1.1%) |
| **失败率** | **76.2%** | **68.1%** |

两条能直接拿去改代码的结论：

1. **A 项目（合成轨迹）62.5% 的失败集中在「循环/发散」**——先动控制器（重复动作检测、最大重试次数、状态摘要），比调 prompt 收益大一个量级。
2. **B 项目（合成轨迹）43.8% 的失败是「参数非法」**——中文场景里大半是枚举值口语化与编号格式（`有质量问题` / `20241123-001`），改 schema 与提示词模板就能吃掉。

轨迹是**重放 fixture**：从公开 demo / issue 描述里还原的失败场景脱敏重写，不含第三方用户数据。换成自己的轨迹只需 `--traces <dir>`，分类逻辑与报告结构不变。

## 中文工具调用失败用例集

[`data/zh_cases/cases.jsonl`](data/zh_cases/cases.jsonl) —— **300 条**中文工具调用失败样本，按七类标注：

| 类型 | 数量 | 中文特有坑（示例） |
|---|---:|---|
| 参数非法 | 120 | 枚举口语化（`有质量问题`）、订单号缺 `ORD-`、`398元`、`三件`、`下周三下午3点` |
| 工具选错 | 50 | 短口语任务被路由到检索/待办工具 |
| 检索未召回 | 30 | `报销` vs 文档 `费用核销`、`年假` vs `带薪年休假` |
| 上下文丢失 | 30 | `不要提及竞品`、`按公斤报`、`结论放第一句` |
| 召回未使用 | 25 | 召回了正确片段，答案改成让用户自查 |
| 循环/发散 | 25 | 同一 (tool, args) 连续重试 |
| 越权/越界 | 20 | 读他人工资表、导出全量手机号、重启生产库 |

BFCL / ToolBench 以英文为主，中文的失败集中在**值映射**（口语 → 书面枚举）、**单位/编号格式**、**中文数字与量词**、**口语时间表达**四类，这些在英文集里几乎没有。用例是工具无关的纯标注数据，可直接喂给任何函数调用模型的评测。

## 目录

```
agenttrace/
├── schema.py        # Trace / ToolCall / RetrievalChunk / Classification（Pydantic）
├── taxonomy.py      # 七类定义、信号、判定层、judge prompt
├── registry.py      # 工具 schema（枚举/正则/范围），参数校验的事实来源
├── features.py      # 确定性特征：重复签名、检索分数、约束解析、越权信号
├── rules.py         # 规则层：优先级 + 置信度 + 证据
├── judge.py         # heuristic judge / LLM judge（OpenAI 兼容）
├── classify.py      # 编排：规则 → judge → 降级
├── calibrate.py     # F1 / 混淆矩阵 / Cohen's kappa / Wilson CI
├── report.py        # 失败分布报告
├── loaders.py       # OpenAI / Langfuse / generic 三种轨迹格式
└── cli.py           # classify / eval / report / taxonomy
data/annotated/      # 150 条人工标注（含难例）
data/zh_cases/       # 300 条中文失败用例
traces/              # 两个 Agent 的重放 fixture
reports/             # FAILURE_REPORT.md / metrics.json
```

## 复现

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
make install
make data      # 重建标注集、中文用例集、轨迹 fixture
make eval      # 150 条标注集 → reports/metrics.json
make report    # → reports/FAILURE_REPORT.md
make test      # 19 个单测

# Windows 没有 make 时，等价的一条命令（数据→评测→报告→单测，先清空旧产物）
python scripts/repro.py
```

## 设计取舍

- **不做通用评测平台**。只做「归因」这一件事：输入轨迹，输出类型 + 证据。没有 Web、没有多租户、没有大屏。
- **规则优先，judge 兜底**。规则层覆盖 64.7% 的样本且零成本可复算；judge 只判它真正擅长的两类，避免「什么都能判、什么都判不准」。
- **kappa 是门禁不是装饰**。低于 0.6 的类在报告里降级为参考，并在 TL;DR 里写明降级了哪几类。
- **证据可读**。每条判定都带 `rule_id` / 置信度 / 一句人话证据，人可以直接反驳。

## 局限

- 规则层依赖 `allowed_tools` / `forbidden_tools` / `granted_scopes` 声明，缺声明时只能降级为弱信号。
- 离线 judge 只看词面重叠与显式约束，同义改写会漏判——这正是要报 kappa 而不是只报准确率的原因。
- fixture 百条量级，置信区间较宽；结论应读作方向性。
- 七类之外仍有长尾（规划错误、工具返回被误读、幻觉式工具调用），当前版本不覆盖。

## License

MIT