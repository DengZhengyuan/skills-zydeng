# print-reading-v1 参考卡片样例

仅用于 `LIBVAULT-PROFILE.json` 的 `profile` 等于 `print-reading-v1` 的库。以下是新建空卡的字段示例。更新卡片时保留已有阅读安排、文献集、项目、首次创建日期与人工内容。填写规则和正文结构见 [RC 契约](rc-contract.md)。

## Paper

```yaml
---
type: reference_card
doc_type: paper
title: ""
first_author: []
corresponding_authors: []
other_authors: []
year:
venue: ""
ai_topics: []
reading_plan: "未筛选"
labels: []
index: []
created:
---
```

## Thesis

```yaml
---
type: reference_card
doc_type: thesis
title: ""
author: []
supervisor: []
year:
institution: ""
ai_topics: []
reading_plan: "未筛选"
labels: []
index: []
created:
---
```

## Manual

```yaml
---
type: reference_card
doc_type: manual
title: ""
target_type:
target_name: ""
vendor: ""
version: ""
year:
reading_plan: "未筛选"
labels: []
index: []
created:
---
```

## Book

```yaml
---
type: reference_card
doc_type: book
title: ""
creators: []
year:
publisher: ""
edition: ""
reading_plan: "未筛选"
labels: []
index: []
created:
---
```

## Proposal

```yaml
---
type: reference_card
doc_type: proposal
title: ""
author: ""
year:
reading_plan: "未筛选"
labels: []
index: []
created:
---
```

## Other

```yaml
---
type: reference_card
doc_type: other
title: ""
topics: []
reading_plan: "未筛选"
labels: []
index: []
created:
updated:
---
```
