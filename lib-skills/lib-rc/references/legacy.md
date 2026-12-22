# 原有库参考卡片样例

仅用于未启用 `print-reading-v1` 且仍采用原有字段的库。先核对当前库约定和同类卡片，已有人工值与首次创建日期保持不变。共同要求见 [RC 契约](rc-contract.md)。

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
status: "未读"
ai_topics: []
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
status: "未读"
ai_topics: []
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
read_status: "未读"
topics: []
index: []
created:
updated:
---
```

## 字段与索引

- paper、thesis 用 `status`，other 用 `read_status`。可取 `未读`、`在读`、`已读`，在 `02 Index/Reading Status/` 查询。
- paper、thesis 的 `labels` 是用户维护的来源属性。manual、book、proposal 不添加阅读状态、主题或 `labels`。
- 全库入口通常为 `02 Index/Doc Types/Reference Cards.md`，以当前库实际页面为准。原有 Projects 目录还保留 `Needs Project Assignment.md`。
