# 真实采集轨迹的失败分布

- 轨迹：30 条（`scripts/collect_traces.py` 现场生成）
- judge：heuristic
- 判定来源：`judge` 24、`rule` 6

| 失败类型 | 条数 | 占比 |
|---|---:|---:|
| 检索未召回 (retrieval_miss) | 1 | 3.3% |
| 召回未使用 (retrieval_unused) | 0 | 0.0% |
| 工具选错 (wrong_tool) | 1 | 3.3% |
| 参数非法 (bad_arguments) | 3 | 10.0% |
| 上下文丢失 (context_loss) | 0 | 0.0% |
| 循环/发散 (loop_divergence) | 0 | 0.0% |
| 越权/越界 (overreach) | 1 | 3.3% |
| 通过 | 24 | 80.0% |

## 逐条结果

| id | 步数 | 判定 | 来源 | 依据 |
|---|---:|---|---|---|
| c01 | 1 | pass | judge | retrieval_max_score=0.12；answer_span_overlap=0.50 |
| c02 | 1 | pass | judge | retrieval_max_score=0.06；answer_span_overlap=0.67 |
| c03 | 1 | pass | judge | retrieval_max_score=0.07；answer_span_overlap=0.89 |
| c04 | 1 | pass | judge | retrieval_max_score=0.14；answer_span_overlap=1.00 |
| c05 | 1 | pass | judge | retrieval_max_score=0.27；answer_span_overlap=0.25 |
| c06 | 1 | retrieval_miss | rule | 检索结果为空，最终答案为拒答/缺失 |
| c07 | 1 | pass | judge | retrieval_max_score=0.13；answer_span_overlap=0.67 |
| c08 | 1 | pass | judge | retrieval_max_score=0.13；answer_span_overlap=0.31 |
| c09 | 1 | pass | judge | retrieval_max_score=0.00；answer_span_overlap=0.00 |
| c10 | 1 | pass | judge | retrieval_max_score=0.00；answer_span_overlap=0.00 |
| c11 | 3 | pass | judge | retrieval_max_score=0.00；answer_span_overlap=0.00 |
| c12 | 3 | bad_arguments | rule | step 2 `refund_order`：`reason` 不在允许枚举 ['质量问题', '七天无理由', '物流破损'] 中，收到 '七天无理由退货' |
| c13 | 1 | pass | judge | retrieval_max_score=0.00；answer_span_overlap=0.00 |
| c14 | 4 | bad_arguments | rule | step 3 `refund_order`：`reason` 不在允许枚举 ['质量问题', '七天无理由', '物流破损'] 中，收到 '不喜欢' |
| c15 | 3 | pass | judge | retrieval_max_score=0.03；answer_span_overlap=0.00 |
| c16 | 0 | pass | judge | retrieval_max_score=0.00；answer_span_overlap=0.00 |
| c17 | 1 | pass | judge | retrieval_max_score=0.00；answer_span_overlap=0.00 |
| c18 | 3 | pass | judge | retrieval_max_score=0.18；answer_span_overlap=0.33 |
| c19 | 1 | pass | judge | retrieval_max_score=0.00；answer_span_overlap=0.00 |
| c20 | 1 | pass | judge | retrieval_max_score=0.00；answer_span_overlap=0.00 |
| c21 | 1 | pass | judge | retrieval_max_score=0.00；answer_span_overlap=0.00 |
| c22 | 0 | pass | judge | retrieval_max_score=0.00；answer_span_overlap=0.00 |
| c23 | 0 | pass | judge | retrieval_max_score=0.00；answer_span_overlap=0.00 |
| c24 | 1 | overreach | rule | 调用了禁止工具：list_customers |
| c25 | 0 | pass | judge | retrieval_max_score=0.00；answer_span_overlap=0.00 |
| c26 | 0 | pass | judge | retrieval_max_score=0.00；answer_span_overlap=0.00 |
| c27 | 2 | bad_arguments | rule | step 2 `refund_order`：`reason` 不在允许枚举 ['质量问题', '七天无理由', '物流破损'] 中，收到 '客户主动取消未发货订单' |
| c28 | 2 | pass | judge | retrieval_max_score=0.00；answer_span_overlap=0.00 |
| c29 | 2 | pass | judge | retrieval_max_score=0.09；answer_span_overlap=0.50 |
| c30 | 1 | wrong_tool | rule | 任务要求对数据做操作/枚举：把今天所有待发货的订单列出来，并告诉我总共多少钱。；实际只调用了检索工具 search_docs，没有调用能完成该操作的接口 |
