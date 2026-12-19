# 如何解读评测报告 · Reading the reports

[简体中文](#中文) · [English](#english)

## 中文

[返回项目首页](README.md) · [报告目录](pages/index.html)

### 从版本差异开始

1. 确认报告日期和代码版本。缺少某次记录时，将其标记为缺失，避免按零分处理。
2. 比较相同题集和评分规则下的结果。周报使用固定问题，适合逐题查看哪些结果改善、哪些退步。
3. 如果总分持平，仍要检查是否有问题从命中变成未命中。新增命中可能恰好抵消了退步。
4. 对照回归检查与运行表现，分别判断功能、速度和质量。

### 召回与回答

召回关注相关证据能否进入候选列表。答案评测还要判断模型是否正确使用证据。共享记忆池和逐题隔离模式下的候选范围不同，分数应分开报告。

## English

[Project overview](README.md) · [Report index](pages/index.html)

### Compare revisions

1. Check dates and revisions. Treat an absent run as missing data.
2. Match the question set and scoring rules. Fixed weekly questions make individual gains and losses easier to see.
3. Inspect changes per question even when the average stays flat. A new hit can offset a regression elsewhere.
4. Read regression checks and runtime observations alongside quality scores.

### Retrieval and answer quality

Retrieval measures whether relevant evidence reaches the candidate list. Answer evaluation asks whether the model used that evidence correctly. Shared pools and isolated questions expose different candidates, so report their scores separately.
