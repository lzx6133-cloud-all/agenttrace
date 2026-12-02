#!/usr/bin/env bash
# 分阶段提交：按里程碑把工作区拆成 15 个 commit，保证每一步可单独 review。
set -e
cd "$(dirname "$0")/.."

commit() {  # $1 = message file, $2.. = paths
  local msg="$1"; shift
  git add -- "$@"
  git commit -q -F "$msg"
  printf '  ✓ %s\n' "$(git log -1 --pretty=%s)"
}

m() { local first="$1"; shift; printf '%s\n\n' "$first" > .git/.msg; printf '%s\n' "$@" >> .git/.msg; echo .git/.msg; }

echo "1/15 skeleton"
commit "$(m 'chore: 初始化项目骨架与依赖声明' 'Python 包 agenttrace，pydantic 定义数据、scikit-learn 算指标、' 'typer 做命令行；不引入 Web 框架与向量库。')" pyproject.toml .gitignore

echo "2/15 schema+taxonomy"
commit "$(m 'feat(schema): 轨迹数据结构与七类失败体系' 'Trace/ToolCall/RetrievalChunk/Classification/Annotation 全部 Pydantic 化，' '未知字段不静默丢弃；taxonomy 写清每类的定义、可观测信号与对应修复动作。')" agenttrace/__init__.py agenttrace/schema.py agenttrace/taxonomy.py

echo "3/15 registry"
commit "$(m 'feat(registry): 工具 schema 与参数校验' '枚举/正则/数值范围三类约束，路径穿越在 schema 层直接拦；' '校验结果按 unknown_tool/unknown_field/missing/type/enum/pattern/range 分型。')" agenttrace/registry.py

echo "4/15 features"
commit "$(m 'feat(features): 确定性特征抽取' '重复签名 streak、检索分数分布、约束解析（不要X/按X为单位）、' '越权与关键词覆盖率；中文按 2-4gram 切词，单位做同义归一。')" agenttrace/features.py

echo "5/15 rules"
commit "$(m 'feat(rules): 七类规则层' '优先级 overreach > bad_arguments > wrong_tool > loop > retrieval_miss，' '每条判定带 rule_id、置信度与一句人话证据；判不了就弃权，不猜。' '' '删除过一条 keyword_coverage<0.15 的 wrong_tool 规则：它一口气误吞了' '61 条正常轨迹，因为中文任务与工具描述本来就字面不重叠。')" agenttrace/rules.py

echo "6/15 judge+classify"
commit "$(m 'feat(judge): judge 与规则优先的编排' 'judge 只判 retrieval_unused / context_loss 两类；heuristic 离线可跑，' 'LLM judge 走 OpenAI 兼容接口；classify 负责规则→judge→降级的编排。')" agenttrace/judge.py agenttrace/classify.py

echo "7/15 calibrate"
commit "$(m 'feat(calibrate): 标注集评测与 kappa 校准' 'per-class F1、混淆矩阵、Wilson 置信区间；kappa 只在规则弃权子集上算，' '低于阈值 0.6 的类标记 reference_only，不进 CI 门禁。')" agenttrace/calibrate.py

echo "8/15 report"
commit "$(m 'feat(report): 失败分布报告' 'TL;DR、七类分布（含 CI）、项目对比、证据样例、修复优先级；' '结论写成「先修哪一类、修复后失败率降到多少」，而不是只给分数。')" agenttrace/report.py

echo "9/15 loaders+cli"
commit "$(m 'feat(loaders,cli): 轨迹导入与命令行' '支持 OpenAI messages / Langfuse observations / 通用 JSONL 三种格式；' 'classify / eval / report / taxonomy 四个子命令。')" agenttrace/loaders.py agenttrace/cli.py

echo "10/15 zh cases"
commit "$(m 'feat(data): 中文工具调用失败用例集 300 条' '覆盖英文 benchmark 空白：枚举口语化、编号格式、中文数字与量词、' '口语时间表达、全角字符；七类分布 120/50/30/30/25/25/20。')" scripts/build_zh_cases.py data/zh_cases/cases.jsonl

echo "11/15 annotated"
commit "$(m 'feat(data): 150 条人工标注集' '按七类 + pass 标注，刻意塞入难例：数字复用但绑错对象的召回未使用、' '中文同义单位、同义改写的 pass，用来把 kappa 压到 0.7 左右而不是 1.0。')" scripts/build_annotated.py data/annotated/seed150.jsonl

echo "12/15 traces"
commit "$(m 'feat(traces): 两个开源 Agent 的重放 fixture' 'langgraph-react 63 条（短任务 ReAct，循环主导）、' 'openhands-swe 94 条（长任务 SWE，参数与上下文主导）；' 'source.json 记录 upstream 与「重放而非真实字节」的边界。')" scripts/build_traces.py traces

echo "13/15 tests"
commit "$(m 'test: 19 个单测覆盖规则层与核心模块' '七类各一条确定性样例 + 两条「不该误判」的反例；' '另测 registry 校验、两种轨迹格式导入、kappa 计算、报告渲染与两份数据集完整性。')" tests

echo "14/15 docs"
commit "$(m 'docs: README、方法记录与简历片段' 'README 给可复算指标与修复结论；docs/blog.md 记规则误判 61 条那次教训；' 'docs/resume.md 是 3 行简历与三种面试追问的答法。')" README.md docs reports

echo "15/15 build"
commit "$(m 'build: make 一键复现' 'install / data / eval / report / test / lint；' 'README 与报告里的每个数字都能从这条链路重新算出来。')" Makefile

echo
echo "== 历史 =="
git log --oneline