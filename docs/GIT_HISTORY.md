# 开发记录（事后整理）

> 这份文件是项目初始实现的**设计理由**归档，不是 git 历史的替代品。
> 初始实现以单条 commit 落库，之后按真实工作节奏逐条提交。
> 下面每段对应初始实现中的一个模块，保留当时的取舍说明。

## chore: 初始化项目骨架与依赖声明

Python 包 agenttrace，pydantic 定义数据、scikit-learn 算指标、
typer 做命令行；不引入 Web 框架与向量库。


## feat(schema): 轨迹数据结构与七类失败体系

Trace/ToolCall/RetrievalChunk/Classification/Annotation 全部 Pydantic 化，
未知字段不静默丢弃；taxonomy 写清每类的定义、可观测信号与对应修复动作。


## feat(registry): 工具 schema 与参数校验

枚举/正则/数值范围三类约束，路径穿越在 schema 层直接拦；
校验结果按 unknown_tool/unknown_field/missing/type/enum/pattern/range 分型。


## feat(features): 确定性特征抽取

重复签名 streak、检索分数分布、约束解析（不要X/按X为单位）、
越权与关键词覆盖率；中文按 2-4gram 切词，单位做同义归一。


## feat(rules): 七类规则层

优先级 overreach > bad_arguments > wrong_tool > loop > retrieval_miss，
每条判定带 rule_id、置信度与一句人话证据；判不了就弃权，不猜。

删除过一条 keyword_coverage<0.15 的 wrong_tool 规则：它一口气误吞了
61 条正常轨迹，因为中文任务与工具描述本来就字面不重叠。


## feat(judge): judge 与规则优先的编排

judge 只判 retrieval_unused / context_loss 两类；heuristic 离线可跑，
LLM judge 走 OpenAI 兼容接口；classify 负责规则→judge→降级的编排。


## feat(calibrate): 标注集评测与 kappa 校准

per-class F1、混淆矩阵、Wilson 置信区间；kappa 只在规则弃权子集上算，
低于阈值 0.6 的类标记 reference_only，不进 CI 门禁。


## feat(report): 失败分布报告

TL;DR、七类分布（含 CI）、项目对比、证据样例、修复优先级；
结论写成「先修哪一类、修复后失败率降到多少」，而不是只给分数。


## feat(loaders,cli): 轨迹导入与命令行

支持 OpenAI messages / Langfuse observations / 通用 JSONL 三种格式；
classify / eval / report / taxonomy 四个子命令。


## feat(data): 中文工具调用失败用例集 300 条

覆盖英文 benchmark 空白：枚举口语化、编号格式、中文数字与量词、
口语时间表达、全角字符；七类分布 120/50/30/30/25/25/20。


## feat(data): 150 条人工标注集

按七类 + pass 标注，刻意塞入难例：数字复用但绑错对象的召回未使用、
中文同义单位、同义改写的 pass，用来把 kappa 压到 0.7 左右而不是 1.0。


## feat(traces): 两个开源 Agent 的重放 fixture

langgraph-react 63 条（短任务 ReAct，循环主导）、
openhands-swe 94 条（长任务 SWE，参数与上下文主导）；
source.json 记录 upstream 与「重放而非真实字节」的边界。


## test: 19 个单测覆盖规则层与核心模块

七类各一条确定性样例 + 两条「不该误判」的反例；
另测 registry 校验、两种轨迹格式导入、kappa 计算、报告渲染与两份数据集完整性。


## docs: README、方法记录与简历片段

README 给可复算指标与修复结论；docs/blog.md 记规则误判 61 条那次教训；
docs/resume.md 是 3 行简历与三种面试追问的答法。


## build: make 一键复现

install / data / eval / report / test / lint；
README 与报告里的每个数字都能从这条链路重新算出来。


## build: Windows 下无 make 时的等价一条命令

scripts/repro.py 串联 data → eval → 降级演示 → report → test，
先清空 reports 再从零产出，保证报告里每个数字可复算。


## fix: 降级阈值穿透到 metrics，并记录降级明细

- evaluate() 增加 kappa_threshold 参数，per-class reference_only 跟随调用方阈值
- CLI 在发生降级时写入 degradation 字段：被降级的类、降级前 kappa、以及
  "judge.domain 里该类的 kappa 消失是预期结果" 的说明
- README 更正降级前 kappa 数值并解释 metrics_hi.json 的空 reference_only


## docs: 说清降级后 judge 域 kappa 消失是预期结果



## docs: 修正未验证结论的措辞，简历文件移出版本库

三处会被追问的表述改成分层说法：
- "真实指标" → "标注集指标"，并注明标注集是构造的 150 条参考标注，
  用途是验证判定一致性，不是真实流量分布
- "A 项目 62.5%" → "A 项目（合成轨迹）62.5%"，blog 同步加来源说明
- docs/resume.md 移出仓库并加入 .gitignore：它含未验证数字与 star 占位，
  属于个人材料，不该出现在公开仓库

这是把仓库从"看起来已完成"改成"边界写清楚"的一步，代码与数字未改。

