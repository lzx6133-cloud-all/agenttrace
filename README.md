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
| 真实 Agent 轨迹采集（qwen-plus 跑 ReAct，30 条 / 150.6s） | ✅ 完成 |
| 真实轨迹上的人工复核（30 条，与机器一致率 96.7%） | ✅ 完成 |
| 150 条**人工**标注集（当前为构造的参考标注 + 30 条真实复核） | ⏳ 进行中 |

> 真实轨迹来自 `scripts/collect_traces.py` 的单机仿真环境（本地文档库、sqlite 订单库、
> 真实模型 qwen-plus），结论只对该环境成立；仓库内另有一份**构造**的 157 条重放轨迹，
> 仅用于验证归因链路自洽，不构成对任何真实项目的质量结论。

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

## 真实轨迹上的人工一致性（`scripts/apply_human_labels.py`）

30 条真实轨迹（`traces/collected/`，qwen-plus 实跑）由人工逐条复核，改判 3 条：

| 样本 | 机器判定 | 人工判定 | 为什么改 |
|---|---|---|---|
| `c13` 查不存在的订单 | `bad_arguments` | `pass` | 工具报「不存在」后，模型如实告知并请用户核对，**这就是正确处理** |
| `c15` 改已发货订单的地址 | `retrieval_miss` | `pass` | 答「已发货无法修改，建议联系快递」，没有可召回内容，问题在工具副作用而非检索 |
| `c30` 列出全部订单汇总金额 | `retrieval_miss` | `wrong_tool` | 该查订单库却只检索了文档：根因是工具选择，不是召回 |

改判后与机器的结果（多次重跑在 0.967–1.000 之间，差别全部来自 `c08`）：

```
n=30  agreement=0.967~1.000  kappa(multi)=0.911~1.000  kappa(fail/pass)=0.902~1.000
残余分歧 1 条：c08（要求「不要提竞品名」，模型用「对方」代称但给出了竞品参数）
```

`c08` 是**真实的分歧样本，不是噪声**：同一条 trace 连跑两次，judge 一次判 `context_loss`、一次判 `pass`（temperature=0）。它正好落在「用代称规避约束算不算遵守」这条语义边界上——这也是本项目坚持报 kappa 而不是只报准确率、并把 `context_loss` 列为最弱类的原因。

这轮人工复核直接驱动了三处规则修复（`arguments.entity_not_found` 需排除已如实告知的情况；检索类规则只对非操作型任务生效；新增 `wrong_tool.tool_mismatch`）。修复前后，同一批 30 条的一致率从 **90.0%（κ 0.747）** 升到 **96.7%–100%（κ 0.911–1.000）**。

**但这 1.000 是前视的**——这三条规则正是看了这 30 条才写的。换成 20 条没参与调规则的新任务（`h01`–`h20`，`scripts/collect_holdout.py`），同一套规则立刻掉到：

| | 30 条（调过规则） | 20 条留出（没调过） |
|---|---:|---:|
| 一致率 | 1.000 | **0.650** |
| Cohen's κ（八类） | 1.000 | **0.386** |
| Cohen's κ（失败/正常） | 1.000 | **0.271** |

留出集还暴露了四个具体缺陷（检索为空但有编造时规则没有出口、格式校验压过「已如实告知」、约束数字被当任务实体、judge 对过度推断过敏），逐条分析见 [`reports/HOLDOUT.md`](reports/HOLDOUT.md)。

结论不是「工具没用」，而是「**前视的标注集只能证明规则能表达人的判断，不能证明泛化**」——这也是我把它写进 README 而不是藏起来的原因。

## 同一批 30 个任务，换编排框架（LangGraph）

同一份任务、同一份语料、同一套工具实现、同一个模型（qwen-plus，`temperature=0`），
只把编排从「手写 while 循环」换成 `langgraph.prebuilt.create_react_agent`（langgraph 1.2.25）：

| | 手写 while 循环 | LangGraph 官方 ReAct |
|---|---:|---:|
| 轨迹数 | 30 | 30 |
| 失败率 | 20.0% | 20.0% |
| 失败类型 | 参数非法 3 / 检索未召回 1 / 工具选错 1 / 越权 1 | 参数非法 3 / 越权 2 / 召回未使用 1 |
| 规则层覆盖率 | 20.0% | 16.7% |

30 个任务里有 4 个两种编排判定不同（`c06`/`c08`/`c25`/`c30`），每一条都能追到
**可观测性**——工具调用被模型写成正文没执行、`denied` 没被 loader 识别、答案措辞不同——
而不是框架的推理质量。

结论有两面：**换框架没有改变「模型在哪一类上出错」**，都集中在参数非法；
但 **trace 里少一个字段，归因就少一类能力**，所以接真实平台时第一件事是谈可观测性。

完整逐条分析见 [`reports/FRAMEWORK_COMPARE.md`](reports/FRAMEWORK_COMPARE.md)；
复现：`lab/.venv/Scripts/python.exe lab/run_langgraph_full.py` → `python scripts/ingest_langgraph.py`
→ `python scripts/compare_frameworks.py --judge llm`。

## judge 到底稳不稳（同一份数据连跑 4 次）

同一份 150 条标注、同一个 prompt、`temperature=0`，只重跑 `agenttrace eval --judge llm`：

| 轮次 | macro-F1(7) | κ | 触发降级 |
|---|---:|---:|---|
| 1 | 0.956 | **0.8016** | 否 |
| 2 | 0.944 | **0.7449** | 否 |
| 3 | 0.834 | **0.4473** | `context_loss` |
| 4 | 0.947 | **0.7737** | 否 |

κ 在 **0.45–0.80** 之间跳，抖动几乎全部来自 `context_loss` 这一类（`retrieval_unused` 每次都在 0.84 上下）。也就是说：单次跑出来的「κ=0.80」是运气好，换一天跑可能就掉到 0.45、触发自己写的降级门禁。

试过的补救：给 judge 加多数投票（`--votes 3`）。结果在 DashScope 上**无效**——三次调用返回完全相同的标签，投票结果与某一次单次运行逐位相同，说明服务端对相同请求做了确定性复用。这个参数对其他 provider 仍然有意义，但对本机这条链路，**投票买不到稳定性**。

由此得到三条工程结论，也解释了本项目的结构：

1. **能确定性判的绝不交给 judge。** 规则层吃掉了 65% 的样本，剩下的 53 条才是 judge 的活。judge 参与得越少，波动影响越小。
2. **κ 必须作为门禁，而不是成绩单。** 跑出 0.45 的那一轮，`context_loss` 被自动降级为「参考」，`7/7` 变成 `6/7`——这个机制不是装饰，它真的会在坏的那天拦住你。
3. **报告里写区间，不写点值。** 本文档表格给的是某一轮的实测值，读者应理解为「κ ≈ 0.45–0.80」而非「κ = 0.80」。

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

### 同一套分类器，在真实轨迹上得到了相反的分布

| 来源 | n | 主导失败类 | 循环占比 |
|---|---:|---|---:|
| 构造的 fixture（上表 A 项目） | 63 | 循环/发散 | 47.6% |
| qwen-plus 真实跑出来的 30 条 | 30 | 参数非法 3 / 检索 1 / 越权 1 / 工具选错 1 | **0%** |

31 次真实调用里**一次连续重复都没有**——ReAct 短循环 + 明确的工具 schema，模型更常见的失败是「参数写错」（不存在的订单号、口语化枚举）和「直接越权」。构造数据里的 47.6% 是照着「ReAct 会死循环」的刻板印象写的，真实分布相反。

这条对比本身就是结论：**没有真实轨迹时，失败分布报告不可信**。仓库里两份结果都保留，就是为了让这个差别可见。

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