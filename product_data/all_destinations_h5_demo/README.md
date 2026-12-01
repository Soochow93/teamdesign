# 多景区团建组合 H5

这是一个基于本地数据文件运行的景区团建组合 H5，当前登记的产品包括安吉、千岛湖、桐庐、溧阳和莫干山，也支持跨目的地通用组件。

首页提供以下内容：

- 目的地切换和目的地产品信息
- 维护路由中的产品库 PDF 打开
- 按景区筛选的项目组件
- 组件分类、搜索和来源关系
- 随机组合
- 自定义组合，支持清空选择并生成成品项目
- 已有成品项目浏览和当前会话生成的成品预览
- 维护路由中的产品、项目组件和成品项目管理

## 启动

在项目根目录运行本地服务。默认端口是 `18007`。

```bash
python3 product_data/all_destinations_h5_demo/maintenance_server.py --port 18007
```

启动后访问首页：

```text
http://127.0.0.1:18007/index.html
```

维护功能已经合并到同一个 `index.html`。主 Demo 的产品库来源区域当前隐藏，产品 PDF 通过维护路由打开。访问维护路由：

```text
http://127.0.0.1:18007/index.html#maintenance
```

`maintenance_server.py` 同时提供静态 H5 页面和维护接口。`--host` 可用于修改监听地址。

## 维护功能

### 产品维护

维护页面支持以下操作：

- 新增产品
- 编辑产品 key、名称、描述和地区
- 上传或替换产品文件
- 打开当前产品文件
- 根据指定产品生成组件
- 删除产品

新增产品时，产品 key、产品名称和产品文件为必填项。产品文件支持 PDF、DOC 和 DOCX。DOC 或 DOCX 文件会先通过本机的 `soffice` 转换为 PDF，转换成功后保存为产品库 PDF。

删除产品会同步处理该目的地关联的产品登记、目的地数据、产品库来源组件、项目来源组件、成品项目、关系索引和 H5 内嵌数据。执行删除前应确认产品和关联项目均不再需要。

### 项目组件维护

维护页面的项目组件模式用于编辑首页组件池中的项目组件。支持：

- 按产品和项目类型筛选组件
- 新增项目组件
- 编辑项目名称和项目描述
- 上传或替换项目图片，一次最多 6 张
- 删除项目组件

项目图片支持 JPG、JPEG、PNG 和 WebP。保存新图片会替换整组，第一张作为封面，成品导出使用整组图片。仅修改文字时保留现有图片。项目组件保存后会同步更新组件 JSON、H5 内嵌数据、目的地项目数和关系索引。

### 成品项目维护

维护页面的成品模式用于编辑首页“成品”区域展示的成品项目。支持：

- 选择成品项目
- 编辑成品名称和描述
- 上传或替换成品封面图
- 新增成品项目
- 删除成品项目

## 导出成品方案

在首页「成品」卡片点击「导出 PDF」或「导出 Word」。导出包括报价表、按时间排列的团建行程和关联的项目图片。缺少的报价和时间以待确认显示。

请在运行维护服务的 Python 环境中安装导出依赖。

```bash
python3 -m pip install -r product_data/all_destinations_h5_demo/requirements-export.txt
```

导出 PDF 还需要 LibreOffice。可将 `soffice` 加入 PATH，或通过 `SOFFICE_PATH` 指定可执行文件。

## 按产品生成组件

组件生成脚本根据产品库 PDF 生成候选组件草稿。产品 key 当前来自产品登记表，支持：

```text
anji
liyang
moganshan
qiandaohu
tonglu
```

只生成草稿，不写入产品组件目录：

```bash
python3 product_data/generate_components.py --product moganshan
```

生成草稿并应用到对应产品的数据和 H5 页面：

```bash
python3 product_data/generate_components.py --product moganshan --apply
```

指定其他产品库 PDF：

```bash
python3 product_data/generate_components.py \
  --product moganshan \
  --source-pdf /path/to/产品介绍.pdf \
  --apply
```

草稿默认写入：

```text
product_data/component_drafts/<product>.json
```

应用生成结果时会更新对应的目的地组件目录、目的地索引、组件来源页、图片候选、默认封面和 H5 页面内嵌数据。生成前应确认产品库 PDF 的项目标题、来源页和图片分组已经核对。

维护页面中的“生成组件”按钮会针对当前选中的产品执行单产品生成流程，不会重新生成其他产品的组件。

有文字层的页面直接提取文字。纯图片 PDF 和混合 PDF 中缺少文字层的页面会在本机识别，首次识别结果按文件内容缓存，重复使用同一份文件时直接读缓存。当前版本已人工核对的 PDF 可直接使用对应的页码映射。

OCR 需要 Poppler 的 `pdftoppm`。macOS 优先调用系统 Vision，需有可用的 Swift 命令。Windows 和 Linux 使用 PATH 中的 Tesseract，须安装简体中文 `chi_sim` 或繁体中文 `chi_tra` 语言包。

通过 OCR 生成的组件使用来源页整页图作默认封面。同名组件会保留现有记录，识别出的新项目会追加到当前产品。可在「编辑项目组件」复核名称、描述和封面。

## 文件结构

```text
product_data/
├── all_destinations_h5_demo/
│   ├── index.html                 H5 首页和维护路由
│   ├── maintenance_server.py     本地静态服务和维护 API
│   └── assets/
│       ├── components/            组件图片和项目封面
│       ├── pdf/                   PDF 页面预览图
│       └── hero-camping.jpg       首页背景图
├── components/
│   ├── dest_anji/                 安吉产品组件
│   ├── dest_liyang/               溧阳产品组件
│   ├── dest_moganshan/            莫干山产品组件
│   ├── dest_qiandaohu/            千岛湖产品组件
│   ├── dest_tonglu/               桐庐产品组件
│   ├── project_only/              只在成品方案中发现的项目组件
│   └── shared/                    跨目的地通用组件
├── destinations/                  目的地和组件索引
├── projects/                      成品项目数据
├── component_drafts/              单产品生成的候选组件草稿
├── catalog.json                   字段、分类和组合规则
├── component_image_overrides.json 图片来源覆盖配置
├── product_registry.json          产品登记信息
├── relations.json                 目的地、组件和项目关系索引
├── generate_components.py         产品库 PDF 组件生成脚本
└── product_registry.py            产品登记和 H5 数据同步逻辑
productlibrary/                    产品库原始文件
```

## 组件数据关系

```text
目的地 destination
  ├── 产品组件 component
  │     ├── 景区
  │     ├── 活动
  │     ├── 门票
  │     ├── 团建活动
  │     ├── 营地 / 烧烤
  │     ├── 住宿
  │     ├── 餐饮
  │     ├── 交通
  │     ├── 导游
  │     ├── 温泉
  │     └── 保险
  └── 成品项目 project
        └── items[].component_id
```

组件常用字段包括：

- `id`：组件稳定主键
- `destination_id`：组件所属目的地
- `destination_ids`：组件关联的一个或多个目的地
- `category`：组件类型
- `source_scope`：`product_library` 表示来自产品库，`project_only` 表示只来自成品项目
- `source_pdf`、`source_pages`：产品库来源文件和页码
- `source_pdfs`：来自多份成品项目文件时的来源列表
- `image_candidates`：组件对应的图片候选
- `used_in_projects`：组件关联的成品项目

## H5 组合规则

主 Demo 当前使用以下页面分段。

```text
01 · scenic area
02 · component library
03 · random composer
04 · diy composer
05 · finished projects
```

顶部导航将随机组合和自定义组合合并为“组合”。组件库页面按景点、营地 / 烧烤、活动、住宿、餐饮、交通、导游、保险的顺序展示。景区组件在页面中显示为“景点”，“活动”筛选同时包含普通活动和团建活动。没有门票组件的目的地会隐藏门票筛选项。搜索框文案为“搜索”。

随机组合和自定义组合使用同一套成品排序逻辑。生成顺序如下。

```text
交通 / 导游 / 保险
门票
景点
普通团建活动
餐饮
活动
营地 / 烧烤
篝火晚会
住宿
```

自定义组合中，时间组件显示在交通组件后面，支持同时设置起始和截止时间，默认时间范围为 `08:00 - 09:00`。打开时间选择器时会定位到这两个默认时间，点击“确定”后更新当前选择。生成自定义成品时第一行固定为“集合出发”，选择交通组件时复用交通组件，没有选择交通组件时使用临时的集合出发记录。时间范围显示在集合出发第一行。

名称包含“篝火”的活动是排序例外，会放在营地 / 烧烤之后、住宿之前。住宿始终放在最后。

点击“确认生成”会在当前页面的成品列表中加入一条成品记录。当前主 Demo 使用浏览器内存保存这类组合结果，刷新页面后不会自动写回 `projects/`。维护页面中的成品项目新增和保存会通过 API 写入项目 JSON。

## 图片和来源页关联

组件封面优先从组件自己的 `image_candidates` 中随机选择。组件没有候选图时，使用当前目的地的图片候选，最后回退到默认营地图片。目的地卡片也从自己的图片候选中随机选择。组件的 `source_pdf`、`source_pages`、`source_pdfs` 字段用于记录来源文件和页码，图片关联需要与组件名称和来源页保持一致。

## 维护 API

维护服务提供以下接口：

| 方法 | 路径 | 作用 |
| --- | --- | --- |
| GET | `/api/products` | 获取产品登记列表 |
| POST | `/api/products` | 新增产品 |
| PUT | `/api/products/{key}` | 编辑产品 |
| DELETE | `/api/products/{key}` | 删除产品 |
| GET | `/api/product-pdf/{filename}` | 打开产品库 PDF |
| GET | `/api/components` | 获取项目组件列表 |
| POST | `/api/components` | 新增项目组件 |
| PUT | `/api/components/{id}` | 编辑项目组件 |
| DELETE | `/api/components/{id}` | 删除项目组件 |
| GET | `/api/projects` | 获取成品项目列表 |
| POST | `/api/projects` | 新增成品项目 |
| PUT | `/api/projects/{id}` | 编辑成品项目 |
| DELETE | `/api/projects/{id}` | 删除成品项目 |
| POST | `/api/generate-components` | 为指定产品生成组件 |

## 产品库文件位置

产品库原始文件放在仓库根目录的 `productlibrary/`。产品登记表中的 `pdf` 字段保存文件名，维护服务会根据这个文件名读取产品库文件。

H5 页面打开产品 PDF 时使用 `/api/product-pdf/{filename}` 接口。接口会校验文件是否登记在产品列表中，并限制文件只能来自 `productlibrary/`。

## 常见问题

### 页面访问地址

维护服务端口默认是 `18007`。如果使用其他端口，需要在启动命令和访问地址中使用同一个端口。

### 删除了 `__pycache__`

`__pycache__` 和 `.pyc` 是 Python 运行缓存，不属于项目业务数据。删除后不会影响 H5 或维护服务，运行 Python 时会按需重新生成。

### Word 文件无法转换

Word 上传需要本机安装 LibreOffice，并确保 `soffice` 可以在命令行中直接执行。PDF 上传不依赖 Word 转换工具。
