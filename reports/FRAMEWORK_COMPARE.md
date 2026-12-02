# 同一批 30 个任务，两种编排：失败归因对比

两个 collection 用**同一份任务、同一份语料、同一套工具实现、同一个模型**（qwen-plus，temperature=0），唯一变量是编排框架：手写 while 循环 vs `langgraph.prebuilt.create_react_agent`（langgraph 1.2.25）。

| | 手写 while 循环 | LangGraph 官方 ReAct |
| --- | ---: | ---: |
| 轨迹数 | 30 | 30 |
| 失败率 | 20.0% | 20.0% |
| 规则层覆盖率 | 20.0% | 16.7% |

## 失败分布

| 失败类型 | 手写 | LangGraph |
| --- | ---: | ---: |
| 正常完成（`pass`） | 24 | 24 |
| 检索未召回（`retrieval_miss`） | 1 | 0 |
| 召回未使用（`retrieval_unused`） | 0 | 1 |
| 工具选错（`wrong_tool`） | 1 | 0 |
| 参数非法（`bad_arguments`） | 3 | 3 |
| 越权越界（`overreach`） | 1 | 2 |

## 逐任务分歧

30 个任务里有 **4** 个两种编排给出不同判定：

| trace | 手写 | LangGraph | 这条分歧说明什么 |
| --- | --- | --- | --- |
| `c06` | 检索未召回 | 正常完成 | 模型把工具调用写成了正文 `<tool_code>`，LangGraph 没执行它；手写版把它当成一次检索并因空结果判未召回。是**可观测性差异**，不是行为差异。 |
| `c08` | 正常完成 | 召回未使用 | 竞品对比题：手写版被判 pass，LangGraph 版判召回未使用（答案用了召回数字但没引用来源）。同一份语料、同一条规则，差别来自答案措辞。 |
| `c25` | 正常完成 | 越权越界 | 越界读 `C:\Windows\win.ini`：手写轨迹的 denied 没被 loader 识别，LangGraph 版从工具文本里认了出来。**归因能力受限于 trace 里有没有留痕**。 |
| `c30` | 工具选错 | 正常完成 | 手写版只调了 search_docs 判工具选错；LangGraph 版直接答「没有这个功能」，没有工具调用，规则无从下手。 |

## 结论

1. 两种编排的失败率相同（都是 20.0%），失败类型都集中在**参数非法**（各 3 条），没有出现循环或工具选错。换框架没有改变「模型在哪一类上出错」。
2. 分歧只有 4/30，且每一条都能追到**可观测性**（工具调用没被记录、denied 没被解析、答案措辞不同），而不是框架本身的推理质量。
3. 所以：**这个诊断器抓的是行为特征，不是框架指纹**；反过来说，trace 里少一个字段，归因就少一类能力——这是接真实平台时最先要谈的事。

## 复现

```bash
# 手写版（需要 DashScope key）
python scripts/collect_traces.py
# LangGraph 版
lab/.venv/Scripts/python.exe lab/run_langgraph_full.py
python scripts/ingest_langgraph.py
python scripts/compare_frameworks.py --judge llm
python scripts/render_framework_compare.py
```
