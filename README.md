# VibeMemory · 数据与评测 / Data and Evaluation

[简体中文](#中文) · [English](#english)

## 中文

**一次版本更新后，哪些问题的检索结果变了？** 这个项目把数据质量、召回评测、回归测试与运行表现放在一起，帮助读者判断分数变化的原因。

[浏览静态报告](pages/index.html) · [如何解读结果](README-中台.md) · [Vibe Memory 主项目](https://github.com/sv8vkwmfr7-create/vibe-memory)

下载仓库后，在浏览器中打开 `pages/index.html` 即可离线查看。报告反映生成时的状态，比较前请确认两次运行的日期、版本和评测口径。

| 页面 | 可以回答的问题 |
| --- | --- |
| [数据](pages/data-platform.html) | 两次比较使用的数据是否一致？ |
| [评测](pages/eval-platform.html) | 哪些问题找回了相关证据？ |
| [测试](pages/test-platform.html) | 功能回归检查发现了什么变化？ |
| [监控](pages/ops-platform.html) | 运行表现是否随版本变化？ |

## English

**Which retrieval results changed between revisions?** This companion to [Vibe Memory](https://github.com/sv8vkwmfr7-create/vibe-memory) brings data quality, retrieval evaluation, regression tests and runtime observations into one report.

[Report index](pages/index.html) · [Reading guide](README-中台.md)

Download the repository and open `pages/index.html` locally. Each page shows a snapshot. Check dates, revisions and scoring rules before comparing runs.

| View | Question |
| --- | --- |
| [Data](pages/data-platform.html) | Are the inputs comparable? |
| [Evaluation](pages/eval-platform.html) | Which queries retrieved relevant evidence? |
| [Tests](pages/test-platform.html) | Did any regression checks change? |
| [Monitoring](pages/ops-platform.html) | How did runtime behavior change? |
