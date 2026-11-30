# 团建产品结构化数据

这套数据把两个 PDF 文件夹整理成三层结构。

- `destinations/` 保存目的地产品库摘要，以及该目的地的原子组件列表。
- `components/` 保存可单独组合的产品组件，每个组件一个 JSON 文件。组件通过 `destination_id` 关联景区，通过 `used_in_projects` 反向关联现有成品项目。
- `projects/` 保存现有团建成品的拆解结果，每个时间段或服务项通过 `component_id` 关联组件。
- `relations.json` 保存目的地、组件、成品项目之间的关系图。
- `catalog.json` 保存字段、分类和随机组合规则。
- `product_registry.json` 保存维护页可新增、编辑、删除和替换 PDF 的产品登记信息。
- `productlibrary/` 保存产品库 PDF 原始文件，便于人工回溯。原始项目方案文件夹 `product/` 未改动。

## 数据层级

```text
目的地 destination
  ├── 产品组件 component
  │     ├── 景区体验 scenic_experience
  │     ├── 活动 activity
  │     ├── 门票 ticket
  │     ├── 团建活动 team_building_activity
  │     ├── 烧烤/营地 bbq_camp
  │     ├── 住宿 lodging
  │     ├── 餐饮 meal
  │     ├── 交通 transport
  │     ├── 导游 guide
  │     └── 保险 insurance
  └── 成品项目 project
        └── items[].component_id
```

## 重点字段

- `id`：稳定主键，建议后续程序直接使用。
- `destination_id`：组件所属目的地。跨目的地通用项使用 `shared`。
- `category`：组件分类。
- `source_scope`：`product_library` 表示来自产品库，`project_only` 表示只在现有成品项目中发现。
- `source_pdf`、`source_pages`：产品库 PDF 的原始来源。
- `source_pdfs`：组件来自一份或多份成品项目 PDF 时，记录全部原始来源。
- `combination`：随机组合时需要检查的条件。
- `used_in_projects`：反向引用到现有成品项目。
- 项目里的 `inclusion_status`：`included` 表示文案明确写明包含，`unknown` 表示出现但是否包含未说明。
- 项目里的 `coverage`：对交通、导游、门票、烧烤、活动、住宿、保险七类要求做覆盖检查。

## 已识别的数据问题

- `product/11.21:22 永康25人团建（千岛湖）(1).pdf` 与主文件内容一致，未单独保留为成品项目。
- 麓禾村出现在安吉和莫干山的成品方案里，但没有出现在 5 份产品库 PDF 中，相关组件标记为项目来源。
- 多数成品项目没有明确写出导游、保险、门票、交通车型或价格，因此这些字段保留为 `not_mentioned` 或 `未提供`，没有从文本外推。

## 后续随机组合建议

程序生成一个新项目时，先选目的地，再按人数、日期、天数和预算从对应组件池选取。

1. 选择交通组件并写入出发地、车型、座位数。
2. 选择一个或多个景区体验组件。
3. 选择团建活动、烧烤/营地或其他活动组件。
4. 选择住宿和餐饮组件，并根据房量、床位和餐桌容量校验。
5. 补齐门票、导游和保险配置。
6. 根据季节、天气、项目时长和时间段做冲突校验。
7. 输出新的 `projects/<project_id>.json`，每个行程项只保存 `component_id` 和当天的安排参数。
